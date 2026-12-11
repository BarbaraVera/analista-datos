"""Evalúa el agente contra evals/dataset.yaml.

Uso (desde backend/):
    uv run python -m evals.run_eval --check-references   # solo valida el SQL de referencia
    uv run python -m evals.run_eval                      # evaluación completa
    uv run python -m evals.run_eval --ids e01 h03         # preguntas concretas
    uv run python -m evals.run_eval --difficulty hard --limit 5
    uv run python -m evals.run_eval --runs 3              # promedia 3 ejecuciones
    uv run python -m evals.run_eval --agent baseline      # la línea base de la fase 1
    uv run python -m evals.run_eval --agent graph         # el grafo de la fase 2, sin RAG
    uv run python -m evals.run_eval --schema retrieved    # RAG recuperando también las tablas
    uv run python -m evals.run_eval --no-examples         # RAG solo con catálogo y glosario
    uv run python -m evals.run_eval --clarify             # mide aclaraciones innecesarias
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from app.agent.service import SQLAgent, create_retriever
from app.baseline.chain import BaselineAgent, TokenUsage
from app.config import get_settings
from app.llm import get_chat_model
from app.sql.executor import QueryError, QueryResult, run_readonly_query
from app.sql.schema import load_schema, render_schema
from evals.compare import results_match

EVALS_DIR = Path(__file__).resolve().parent
DATASET = EVALS_DIR / "dataset.yaml"
RESULTS_DIR = EVALS_DIR / "results"
DIFFICULTIES = ("easy", "medium", "hard")
FATAL_PROVIDER_ERRORS = ("AuthenticationError", "PermissionDeniedError", "NotFoundError")

# USD por millón de tokens (entrada, salida). Verifica los precios vigentes del proveedor.
PRICES: dict[str, tuple[float, float]] = {
    "openai:gpt-5.4-nano": (0.20, 1.25),
    "openai:gpt-5-nano": (0.05, 0.40),
    "openai:gpt-5.5-nano": (0.25, 1.50),
}


@dataclass
class Case:
    id: str
    difficulty: str
    question: str
    sql: str
    order_matters: bool = False


@dataclass
class CaseResult:
    id: str
    difficulty: str
    question: str
    correct: bool
    valid_sql: bool
    generated_sql: str | None
    error: str | None
    latency_ms: int
    input_tokens: int
    output_tokens: int
    run: int = 1
    attempts: int = 1
    asked: bool = False


@dataclass
class Attempt:
    """Lo que produce un agente para una pregunta."""

    sql: str | None
    result: QueryResult | None
    error: str | None
    input_tokens: int = 0
    output_tokens: int = 0
    attempts: int = 1
    asked: bool = False


Solver = Callable[[str], Attempt]


def baseline_solver(agent: BaselineAgent, dsn: str) -> Solver:
    def solve(question: str) -> Attempt:
        usage = TokenUsage()
        sql: str | None = None
        try:
            sql = agent.generate_sql(question, usage).sql
            result = run_readonly_query(dsn, sql)
        except (QueryError, ValueError) as exc:
            return Attempt(sql, None, str(exc), usage.input_tokens, usage.output_tokens)
        return Attempt(sql, result, None, usage.input_tokens, usage.output_tokens)

    return solve


def graph_solver(agent: SQLAgent, *, allow_clarification: bool = False) -> Solver:
    def solve(question: str) -> Attempt:
        state = agent.run(question, allow_clarification=allow_clarification)
        status = state.get("status")
        error = None
        if status == "needs_clarification":
            request: dict[str, Any] = dict(state.get("clarification_request") or {})
            error = f"pidió aclaración: {request.get('question')}"
        elif status == "rejected":
            error = (
                f"rechazada por el guardrail ({state.get('intent')}): {state.get('intent_reason')}"
            )
        elif status == "failed":
            error = state.get("last_error") or "fallo sin detalle"
        return Attempt(
            sql=state.get("sql"),
            result=state.get("result") if status == "answered" else None,
            error=error,
            input_tokens=state.get("input_tokens", 0),
            output_tokens=state.get("output_tokens", 0),
            attempts=state.get("attempts", 0),
            asked=status == "needs_clarification",
        )

    return solve


def load_cases() -> list[Case]:
    data = yaml.safe_load(DATASET.read_text(encoding="utf-8"))
    return [Case(**item) for item in data["questions"]]


def check_references(cases: list[Case], dsn: str) -> bool:
    ok = True
    for case in cases:
        try:
            result = run_readonly_query(dsn, case.sql)
        except QueryError as exc:
            ok = False
            print(f"✗ {case.id}: {exc}")
            continue
        preview = ", ".join(str(v) for v in result.rows[0]) if result.rows else "(vacío)"
        warn = "  ⚠ TRUNCADO" if result.truncated else ""
        print(f"✓ {case.id:<4} {result.row_count:>4} filas  │ {preview[:70]}{warn}")
        if result.truncated or not result.rows:
            ok = False
    return ok


def evaluate_case(case: Case, solve: Solver, dsn: str, run: int = 1) -> CaseResult:
    reference = run_readonly_query(dsn, case.sql)
    started = time.perf_counter()
    try:
        attempt = solve(case.question)
    except Exception as exc:  # errores del proveedor (red, cuota…): se registran y se sigue
        if any(name in exc.__class__.__name__ for name in FATAL_PROVIDER_ERRORS):
            raise  # clave inválida o modelo inexistente: no tiene sentido seguir
        attempt = Attempt(None, None, f"{exc.__class__.__name__}: {exc}")

    predicted = attempt.result
    correct = predicted is not None and results_match(
        reference.rows, predicted.rows, order_matters=case.order_matters
    )
    return CaseResult(
        id=case.id,
        difficulty=case.difficulty,
        question=case.question,
        correct=correct,
        valid_sql=predicted is not None,
        generated_sql=attempt.sql,
        error=attempt.error,
        latency_ms=int((time.perf_counter() - started) * 1000),
        input_tokens=attempt.input_tokens,
        output_tokens=attempt.output_tokens,
        run=run,
        attempts=attempt.attempts,
        asked=attempt.asked,
    )


def summarize(results: list[CaseResult], model: str, agent: str) -> dict[str, Any]:
    def pct(part: int, total: int) -> float:
        return round(100 * part / total, 1) if total else 0.0

    n_runs = max(len({r.run for r in results}), 1)
    by_difficulty = {}
    for level in DIFFICULTIES:
        subset = [r for r in results if r.difficulty == level]
        if subset:
            by_difficulty[level] = {
                "n": len(subset) // n_runs,
                "accuracy": pct(sum(r.correct for r in subset), len(subset)),
            }

    input_tokens = sum(r.input_tokens for r in results)
    output_tokens = sum(r.output_tokens for r in results)
    price_in, price_out = PRICES.get(model, (0.0, 0.0))
    latencies = sorted(r.latency_ms for r in results)
    runs = sorted({r.run for r in results})
    by_run = [[r for r in results if r.run == run] for run in runs]
    return {
        "agent": agent,
        "model": model,
        "runs": len(runs),
        "n": len(results) // max(len(runs), 1),
        "accuracy": pct(sum(r.correct for r in results), len(results)),
        "accuracy_by_run": [pct(sum(r.correct for r in rs), len(rs)) for rs in by_run],
        "valid_sql": pct(sum(r.valid_sql for r in results), len(results)),
        "avg_attempts": round(sum(r.attempts for r in results) / len(results), 2) if results else 0,
        "rescued": sum(r.correct and r.attempts > 1 for r in results),
        "clarification_rate": pct(sum(r.asked for r in results), len(results)),
        "by_difficulty": by_difficulty,
        "latency_ms_p50": latencies[len(latencies) // 2] if latencies else 0,
        "latency_ms_max": latencies[-1] if latencies else 0,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cost_usd": round((input_tokens * price_in + output_tokens * price_out) / 1e6, 4)
        if model in PRICES
        else None,
    }


def print_report(results: list[CaseResult], summary: dict[str, Any]) -> None:
    print()
    runs = summary["runs"]
    for case_id in dict.fromkeys(r.id for r in results):
        attempts = [r for r in results if r.id == case_id]
        hits = sum(r.correct for r in attempts)
        mark = "✓" if hits == runs else ("~" if hits else "✗")
        last_error = next((r.error for r in attempts if r.error), None)
        detail = "" if hits == runs else f"  ← {last_error or 'resultado distinto'}"[:100]
        score = f"{hits}/{runs}" if runs > 1 else ""
        print(f"{mark} {case_id:<4} {score:>4}  {attempts[0].question[:58]}{detail}")
    print()
    print(f"Agente: {summary['agent']}   Modelo: {summary['model']}")
    runs_info = f", media de {runs} ejecuciones: {summary['accuracy_by_run']}" if runs > 1 else ""
    print(f"Execution accuracy: {summary['accuracy']}%  ({summary['n']} preguntas{runs_info})")
    for level, stats in summary["by_difficulty"].items():
        print(f"  {level:<7} {stats['accuracy']:>5}%  (n={stats['n']})")
    print(f"SQL ejecutable: {summary['valid_sql']}%")
    print(
        f"Intentos medios: {summary['avg_attempts']}   "
        f"Aciertos tras corregirse: {summary['rescued']}"
    )
    if summary["clarification_rate"]:
        print(f"Aclaraciones pedidas: {summary['clarification_rate']}% (cuentan como fallo)")
    print(f"Latencia p50: {summary['latency_ms_p50'] / 1000:.1f}s")
    cost = summary["cost_usd"]
    print(
        f"Tokens: {summary['input_tokens']:,} entrada / {summary['output_tokens']:,} salida"
        + (f"  ≈ ${cost}" if cost is not None else "")
    )


def main() -> None:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="Evaluación text-to-SQL")
    parser.add_argument("--check-references", action="store_true")
    parser.add_argument("--ids", nargs="+")
    parser.add_argument("--difficulty", choices=DIFFICULTIES)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--runs", type=int, default=1, help="Repeticiones para promediar")
    parser.add_argument("--agent", choices=("rag", "graph", "baseline"), default="rag")
    parser.add_argument("--schema", choices=("full", "retrieved"), default="full")
    parser.add_argument("--no-examples", action="store_true", help="RAG sin ejemplos few-shot")
    parser.add_argument(
        "--clarify", action="store_true", help="Permite pedir aclaraciones (mide las innecesarias)"
    )
    parser.add_argument(
        "--no-guardrail", action="store_true", help="Grafo sin el clasificador de intención"
    )
    parser.add_argument("--no-save", action="store_true")
    args = parser.parse_args()

    settings = get_settings()
    cases = load_cases()
    if args.ids:
        cases = [c for c in cases if c.id in set(args.ids)]
    if args.difficulty:
        cases = [c for c in cases if c.difficulty == args.difficulty]
    if args.limit:
        cases = cases[: args.limit]

    if args.check_references:
        sys.exit(0 if check_references(cases, settings.analyst_dsn) else 1)

    solve: Solver
    if args.agent == "baseline":
        schema_text = render_schema(load_schema(settings.analyst_dsn))
        baseline = BaselineAgent(get_chat_model(settings), schema_text, settings.analyst_dsn)
        solve = baseline_solver(baseline, settings.analyst_dsn)
    else:
        retriever = None
        if args.agent == "rag":
            retriever = create_retriever(
                settings, schema_mode=args.schema, use_examples=not args.no_examples
            )
        graph = SQLAgent(
            get_chat_model(settings),
            settings.analyst_dsn,
            retriever,
            explain=False,
            use_guardrail=not args.no_guardrail,
        )
        solve = graph_solver(graph, allow_clarification=args.clarify)
    variant = args.agent
    if args.agent == "rag":
        variant += f"-{args.schema}" + ("-noexamples" if args.no_examples else "")
    if args.clarify:
        variant += "-clarify"

    print(f"Evaluando {len(cases)} preguntas, {args.runs} ejecución(es), con {settings.llm_model}…")
    jobs = [(case, run) for run in range(1, args.runs + 1) for case in cases]
    try:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            results = list(
                pool.map(
                    lambda job: evaluate_case(job[0], solve, settings.analyst_dsn, job[1]), jobs
                )
            )
    except Exception as exc:
        if any(name in exc.__class__.__name__ for name in FATAL_PROVIDER_ERRORS):
            sys.exit(f"\nEvaluación detenida: {exc.__class__.__name__}: {exc}")
        raise

    summary = summarize(results, settings.llm_model, variant)
    print_report(results, summary)

    if not args.no_save:
        RESULTS_DIR.mkdir(exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        out = RESULTS_DIR / f"{stamp}-{variant}-{settings.llm_model.replace(':', '_')}.json"
        payload = {"summary": summary, "results": [asdict(r) for r in results]}
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nGuardado en {out.relative_to(EVALS_DIR.parent)}")


if __name__ == "__main__":
    main()
