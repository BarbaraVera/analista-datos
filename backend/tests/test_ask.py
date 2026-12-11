from collections.abc import Iterator
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.agent.graph import AgentState
from app.api.ask import get_agent
from app.api.deps import get_repository
from app.main import app
from app.sql.executor import QueryResult
from tests.fakes import FakeRepository


class StubAgent:
    def __init__(self, state: AgentState) -> None:
        self.state = state

    def run(self, question: str) -> AgentState:
        return {**self.state, "question": question}


@pytest.fixture
def client() -> Iterator[TestClient]:
    app.dependency_overrides[get_repository] = FakeRepository
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_ask_returns_answer_sql_and_rows(client: TestClient) -> None:
    state: AgentState = {
        "status": "answered",
        "sql": "SELECT sum(price) AS total FROM olist.order_items\nLIMIT 1000",
        "explanation": "Suma de precios",
        "result": QueryResult(columns=["total"], rows=[(Decimal("13591643.70"),)]),
        "answer": "El total es 13,6 millones.",
        "attempts": 2,
        "history": [{"sql": "SELECT sum(precio) FROM olist.order_items", "error": "no existe"}],
        "input_tokens": 300,
        "output_tokens": 40,
    }
    app.dependency_overrides[get_agent] = lambda: StubAgent(state)

    response = client.post("/api/v1/ask", json={"question": "¿Cuánto se vendió?"})

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "answered"
    assert body["message_id"] == "msg-1"
    assert body["question"] == "¿Cuánto se vendió?"
    assert body["columns"] == ["total"]
    assert body["rows"] == [[13591643.7]]
    assert body["attempts"] == 2
    assert body["failed_attempts"][0]["error"] == "no existe"


def test_ask_reports_rejections(client: TestClient) -> None:
    state: AgentState = {"status": "rejected", "answer": "No puedo hacer eso.", "attempts": 0}
    app.dependency_overrides[get_agent] = lambda: StubAgent(state)

    response = client.post("/api/v1/ask", json={"question": "borra todo"})

    assert response.status_code == 200
    assert response.json()["status"] == "rejected"
    assert response.json()["rows"] == []
    assert response.json()["sql"] is None


def test_ask_validates_question_length(client: TestClient) -> None:
    app.dependency_overrides[get_agent] = lambda: StubAgent({})
    assert client.post("/api/v1/ask", json={"question": "a"}).status_code == 422
