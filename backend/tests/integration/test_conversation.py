"""Fase 4: memoria, preguntas de seguimiento, aclaraciones y streaming SSE.

Grafo y base reales; el modelo está simulado y guionizado (sin coste de API).
"""

import json
from collections.abc import Iterator
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.agent.service import SQLAgent
from app.api.deps import get_agent, get_repository
from app.config import Settings, get_settings
from app.main import app
from tests.fakes import FakeLLM, TrackingRepository

pytestmark = pytest.mark.integration

DATA = {"intent": "data"}
CLEAR = {"ambiguous": False}
AMBIGUOUS = {
    "ambiguous": True,
    "clarifying_question": "¿Mejor según qué criterio?",
    "options": ["Ventas", "Número de pedidos"],
}
SQL_2017 = (
    "SELECT count(*) FROM olist.orders "
    "WHERE order_purchase_timestamp >= '2017-01-01' AND order_purchase_timestamp < '2018-01-01'"
)
SQL_2018 = (
    "SELECT count(*) FROM olist.orders "
    "WHERE order_purchase_timestamp >= '2018-01-01' AND order_purchase_timestamp < '2019-01-01'"
)


@pytest.fixture(scope="module")
def settings() -> Settings:
    try:
        settings = get_settings()
        with psycopg.connect(settings.analyst_dsn, connect_timeout=3) as conn:
            row = conn.execute("SELECT to_regclass('olist.orders') IS NOT NULL").fetchone()
    except Exception as exc:
        pytest.skip(f"Base de datos no disponible: {exc.__class__.__name__}")
    if not (row and row[0]):
        pytest.skip("Datos de Olist no cargados")
    return settings


def sqls(*queries: str) -> list[dict[str, Any]]:
    return [{"sql": q} for q in queries]


# ------------------------------------------------------------------ memoria


def test_follow_up_question_is_rewritten_with_history(settings: Settings) -> None:
    llm = FakeLLM(
        {
            "Intent": [DATA],
            "StandaloneQuestion": [{"question": "¿Cuántos pedidos hubo en 2018?"}],
            "SQLGeneration": sqls(SQL_2017, SQL_2018),
        },
        answers=["En 2017 hubo 45.101 pedidos.", "En 2018 hubo 54.011 pedidos."],
    )
    agent = SQLAgent(llm, settings.analyst_dsn)

    first = agent.run("¿Cuántos pedidos hubo en 2017?", "conv-1")
    second = agent.run("¿y en 2018?", "conv-1")

    assert first["result"] is not None and first["result"].rows == [(45101,)]
    # Solo el segundo turno necesita reescribirse: el primero no tiene historial.
    assert len(llm.calls["StandaloneQuestion"]) == 1
    prompt = str(llm.calls["StandaloneQuestion"][0])
    assert "Usuario: ¿Cuántos pedidos hubo en 2017?" in prompt
    assert "SQL usado:" in prompt and "¿y en 2018?" in prompt
    assert second["standalone_question"] == "¿Cuántos pedidos hubo en 2018?"
    assert "¿Cuántos pedidos hubo en 2018?" in str(llm.calls["SQLGeneration"][1])
    assert second["result"] is not None and second["result"].rows == [(54011,)]
    assert len(agent.messages("conv-1")) == 4  # 2 preguntas + 2 respuestas


def test_each_turn_starts_clean(settings: Settings) -> None:
    llm = FakeLLM(
        {
            "Intent": [DATA],
            "StandaloneQuestion": [{"question": "¿Cuántos vendedores hay?"}],
            "SQLGeneration": sqls(
                "SELECT nada FROM olist.orders",  # turno 1: falla
                "SELECT count(*) FROM olist.orders",  # turno 1: se corrige
                "SELECT count(*) FROM olist.sellers",  # turno 2: a la primera
            ),
        }
    )
    agent = SQLAgent(llm, settings.analyst_dsn)

    first = agent.run("¿Cuántos pedidos hay?", "conv-2")
    second = agent.run("¿Y vendedores?", "conv-2")

    assert first["attempts"] == 2 and len(first["history"]) == 1
    assert second["attempts"] == 1 and second["history"] == []
    assert second["input_tokens"] < first["input_tokens"] + second["input_tokens"]


def test_conversations_are_isolated(settings: Settings) -> None:
    llm = FakeLLM({"Intent": [DATA], "SQLGeneration": sqls("SELECT 1 AS uno")})
    agent = SQLAgent(llm, settings.analyst_dsn, explain=False)

    agent.run("pregunta A", "conv-a")
    agent.run("pregunta B", "conv-b")

    assert "StandaloneQuestion" not in llm.calls  # ninguna tenía historial
    assert agent.messages("conv-b")[0].text == "pregunta B"


# -------------------------------------------------------------- aclaraciones


def test_ambiguous_question_pauses_and_resumes(settings: Settings) -> None:
    llm = FakeLLM(
        {
            "Intent": [DATA],
            "Ambiguity": [AMBIGUOUS],
            "SQLGeneration": sqls("SELECT count(*) FROM olist.sellers"),
        }
    )
    agent = SQLAgent(llm, settings.analyst_dsn, explain=False)

    paused = agent.run("¿Cuál es el mejor vendedor?", "conv-3", allow_clarification=True)

    assert paused["status"] == "needs_clarification"
    assert paused["clarification_request"] == {
        "question": "¿Mejor según qué criterio?",
        "options": ["Ventas", "Número de pedidos"],
    }
    assert "SQLGeneration" not in llm.calls  # no se generó SQL antes de preguntar
    assert agent.pending_clarification("conv-3") is not None

    done = agent.resume("conv-3", "Ventas")

    assert done["status"] == "answered"
    assert agent.pending_clarification("conv-3") is None
    prompt = str(llm.calls["SQLGeneration"][0])
    assert "Aclaración del usuario" in prompt and "Ventas" in prompt
    assert len(llm.calls["Ambiguity"]) == 1  # al reanudar no se vuelve a evaluar


def test_clarification_is_skipped_when_not_allowed(settings: Settings) -> None:
    llm = FakeLLM(
        {"Intent": [DATA], "Ambiguity": [AMBIGUOUS], "SQLGeneration": sqls("SELECT 1 AS uno")}
    )
    agent = SQLAgent(llm, settings.analyst_dsn, explain=False)

    state = agent.run("¿Cuál es el mejor vendedor?")  # /ask y la evaluación principal

    assert state["status"] == "answered"
    assert "Ambiguity" not in llm.calls


def test_clear_question_is_not_paused(settings: Settings) -> None:
    llm = FakeLLM(
        {"Intent": [DATA], "Ambiguity": [CLEAR], "SQLGeneration": sqls("SELECT 1 AS uno")}
    )
    agent = SQLAgent(llm, settings.analyst_dsn, explain=False)

    state = agent.run("¿Cuántos pedidos hay?", allow_clarification=True)

    assert state["status"] == "answered"
    assert len(llm.calls["Ambiguity"]) == 1


# ---------------------------------------------------------------------- SSE


def parse_sse(body: str) -> list[tuple[str, Any]]:
    events = []
    for block in body.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((lines["event"], json.loads(lines["data"])))
    return events


@pytest.fixture
def client_with(settings: Settings) -> Iterator[Any]:
    repository = TrackingRepository(settings.app_dsn)

    def make(llm: FakeLLM) -> TestClient:
        agent = SQLAgent(llm, settings.analyst_dsn)
        app.dependency_overrides[get_agent] = lambda: agent
        app.dependency_overrides[get_repository] = lambda: repository
        return TestClient(app)

    yield make
    app.dependency_overrides.clear()
    repository.cleanup()


def test_stream_reports_every_step(client_with: Any) -> None:
    client = client_with(
        FakeLLM(
            {
                "Intent": [DATA],
                "Ambiguity": [CLEAR],
                "SQLGeneration": sqls("SELECT nada", "SELECT count(*) AS n FROM olist.orders"),
            },
            answers=["Hay 99.441 pedidos."],
        )
    )
    conversation_id = client.post("/api/v1/conversations").json()["conversation_id"]

    response = client.post(
        f"/api/v1/conversations/{conversation_id}/messages", json={"question": "¿Pedidos?"}
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(response.text)
    names = [name for name, _ in events]
    assert names.count("sql") == 2 and "retry" in names
    result = next(data for name, data in events if name == "result")
    assert result["rows"] == [[99441]] and result["columns"] == ["n"]
    assert "".join(data["text"] for name, data in events if name == "token") == (
        "Hay 99.441 pedidos."
    )
    assert names[-1] == "done"
    assert events[-1][1]["status"] == "answered" and events[-1][1]["attempts"] == 2
    chart = next(data for name, data in events if name == "chart")
    assert chart["kind"] == "kpi" and chart["value"] == 99441
    assert events[-1][1]["message_id"]  # el turno quedó guardado: se puede valorar

    history = client.get(f"/api/v1/conversations/{conversation_id}").json()
    assert [m["role"] for m in history["messages"]] == ["user", "assistant"]
    assert history["messages"][1]["sql"].startswith("SELECT count(*)")


def test_stream_clarification_then_resume(client_with: Any) -> None:
    client = client_with(
        FakeLLM(
            {
                "Intent": [DATA],
                "Ambiguity": [AMBIGUOUS],
                "SQLGeneration": sqls("SELECT count(*) AS vendedores FROM olist.sellers"),
            }
        )
    )
    cid = client.post("/api/v1/conversations").json()["conversation_id"]
    url = f"/api/v1/conversations/{cid}"

    events = parse_sse(client.post(f"{url}/messages", json={"question": "¿Mejor vendedor?"}).text)
    assert ("clarification", AMBIGUOUS_EVENT) in events
    assert events[-1] == ("done", {**events[-1][1], "status": "needs_clarification"})

    # Mientras espera la aclaración no acepta otra pregunta.
    assert client.post(f"{url}/messages", json={"question": "otra"}).status_code == 409
    assert client.get(url).json()["pending_clarification"]["options"] == [
        "Ventas",
        "Número de pedidos",
    ]

    events = parse_sse(client.post(f"{url}/resume", json={"answer": "Ventas"}).text)
    assert events[-1][1]["status"] == "answered"
    assert client.post(f"{url}/resume", json={"answer": "otra vez"}).status_code == 409


AMBIGUOUS_EVENT = {"question": AMBIGUOUS["clarifying_question"], "options": AMBIGUOUS["options"]}


def test_unknown_conversation_returns_404(client_with: Any) -> None:
    client = client_with(FakeLLM({"Intent": [DATA], "SQLGeneration": sqls("SELECT 1")}))
    assert client.get("/api/v1/conversations/no-es-un-uuid").status_code == 404
    unused = client.post("/api/v1/conversations").json()["conversation_id"]
    assert client.get(f"/api/v1/conversations/{unused}").status_code == 404


# ------------------------------------------------------------------ respuestas


def test_answer_prompt_gets_numbers_formatted_for_the_reader(settings: Settings) -> None:
    llm = FakeLLM(
        {
            "Intent": [DATA],
            "SQLGeneration": sqls("SELECT sum(price) AS total FROM olist.order_items"),
        }
    )
    state = SQLAgent(llm, settings.analyst_dsn).run("¿Cuánto suman los precios de los ítems?")

    prompt = str(llm.calls["text"][-1])
    assert "13.591.643,70" in prompt  # formato español, ya escrito para el lector
    assert "español" in prompt
    assert state["chart"] is not None and state["chart"]["kind"] == "kpi"


def test_english_questions_get_english_numbers(settings: Settings) -> None:
    llm = FakeLLM(
        {
            "Intent": [DATA],
            "SQLGeneration": sqls("SELECT sum(price) AS total FROM olist.order_items"),
        }
    )
    SQLAgent(llm, settings.analyst_dsn).run("What is the total item price?")

    prompt = str(llm.calls["text"][-1])
    assert "13,591,643.70" in prompt and "inglés" in prompt


def test_null_results_are_flagged_to_the_answer(settings: Settings) -> None:
    llm = FakeLLM(
        {
            "Intent": [DATA],
            "SQLGeneration": sqls(
                "SELECT avg(price) AS ticket FROM olist.order_items WHERE price < 0"
            ),
        }
    )
    state = SQLAgent(llm, settings.analyst_dsn).run("¿Ticket medio con precio negativo?")

    assert state["result"] is not None and state["result"].rows == [(None,)]
    prompt = str(llm.calls["text"][-1])
    assert "el resultado es nulo" in prompt and "(nulo)" in prompt
    assert state["chart"] is None  # no hay nada que dibujar
