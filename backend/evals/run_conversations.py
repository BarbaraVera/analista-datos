"""Evaluación de la fase 4: preguntas de seguimiento y aclaraciones (evals/conversations.yaml).

Uso (desde backend/):
    uv run python -m evals.run_conversations --runs 3
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from app.agent.service import SQLAgent, create_retriever
from app.config import get_settings
from app.llm import get_chat_model
from app.sql.executor import run_readonly_query
from evals.compare import results_match

EVALS_DIR = Path(__file__).resolve().parent
DATASET = EVALS_DIR / "conversations.yaml"
RESULTS_DIR = EVALS_DIR / "results"


def run_followup(agent: SQLAgent, case: dict[str, Any], dsn: str, run: int) -> dict[str, Any]:
    thread_id = str(uuid.uuid4())
    state: dict[str, Any] = {}
    for turn in case["turns"]:
        state = dict(agent.run(turn, thread_id))
    reference = run_readonly_query(dsn, case["sql"]).rows
    result = state.get("result") if state.get("status") == "answered" else None
    correct = result is not None and results_match(reference, result.rows)
    return {
        "id": case["id"],
        "run": run,
        "correct": correct,
        "rewritten": state.get("standalone_question"),
        "sql": state.get("sql"),
        "status": state.get("status"),
    }


def run_ambiguous(agent: SQLAgent, case: dict[str, Any], run: int) -> dict[str, Any]:
    state = agent.run(case["question"], allow_clarification=True)
    request: dict[str, Any] = dict(state.get("clarification_request") or {})
    return {
        "id": case["id"],
        "run": run,
        "asked": state.get("status") == "needs_clarification",
        "clarifying_question": request.get("question"),
        "options": request.get("options"),
        "question": case["question"],
    }


def pct(part: int, total: int) -> float:
    return round(100 * part / total, 1) if total else 0.0


def main() -> None:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Evaluación de conversaciones y aclaraciones")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()

    settings = get_settings()
    data = yaml.safe_load(DATASET.read_text(encoding="utf-8"))
    agent = SQLAgent(
        get_chat_model(settings), settings.analyst_dsn, create_retriever(settings), explain=False
    )
    dsn = settings.analyst_dsn
    runs = range(1, args.runs + 1)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        followups = list(
            pool.map(
                lambda j: run_followup(agent, j[0], dsn, j[1]),
                [(c, r) for r in runs for c in data["followups"]],
            )
        )
        ambiguous = list(
            pool.map(
                lambda j: run_ambiguous(agent, j[0], j[1]),
                [(c, r) for r in runs for c in data["ambiguous"]],
            )
        )

    print(f"Modelo: {settings.llm_model}   Ejecuciones: {args.runs}\n")
    print("Preguntas de seguimiento (se puntúa el último turno):")
    for case in data["followups"]:
        attempts = [r for r in followups if r["id"] == case["id"]]
        hits = sum(r["correct"] for r in attempts)
        mark = "✓" if hits == args.runs else ("~" if hits else "✗")
        rewritten = attempts[-1]["rewritten"]
        print(f"  {mark} {case['id']} {hits}/{args.runs}  «{case['turns'][-1]}» → «{rewritten}»")
    print("\nPreguntas ambiguas (se puntúa que pida aclaración):")
    for case in data["ambiguous"]:
        attempts = [r for r in ambiguous if r["id"] == case["id"]]
        hits = sum(r["asked"] for r in attempts)
        mark = "✓" if hits == args.runs else ("~" if hits else "✗")
        example = next((r["clarifying_question"] for r in attempts if r["asked"]), None)
        asked = example or "(no preguntó)"
        print(f"  {mark} {case['id']} {hits}/{args.runs}  {case['question']}  → {asked}")

    summary = {
        "model": settings.llm_model,
        "runs": args.runs,
        "followup_accuracy": pct(sum(r["correct"] for r in followups), len(followups)),
        "ambiguous_asked": pct(sum(r["asked"] for r in ambiguous), len(ambiguous)),
    }
    print(
        f"\nSeguimiento: {summary['followup_accuracy']}%   "
        f"Aclaración en ambiguas: {summary['ambiguous_asked']}%"
    )

    RESULTS_DIR.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = RESULTS_DIR / f"{stamp}-conversations-{settings.llm_model.replace(':', '_')}.json"
    out.write_text(
        json.dumps(
            {"summary": summary, "followups": followups, "ambiguous": ambiguous},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"Guardado en {out.relative_to(EVALS_DIR.parent)}")


if __name__ == "__main__":
    main()
