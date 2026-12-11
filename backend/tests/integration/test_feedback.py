"""Fase 7: feedback, ejemplos candidatos, revisión y aprendizaje en el índice del RAG."""

from collections.abc import Iterator
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.agent.graph import AgentState
from app.api import admin
from app.api.deps import get_repository
from app.config import Settings, get_settings
from app.db.repository import NotFoundError, Repository
from app.main import app
from app.rag.indexer import build_index
from app.rag.learning import InvalidExampleError, approve_candidate
from app.rag.store import VectorStore
from app.sql.executor import QueryResult
from tests.fakes import HashEmbeddings, TrackingRepository

pytestmark = pytest.mark.integration

TEST_INDEX = "documents_feedback_test"


@pytest.fixture(scope="module")
def settings() -> Settings:
    try:
        settings = get_settings()
        with psycopg.connect(settings.app_dsn, connect_timeout=3) as conn:
            row = conn.execute("SELECT to_regclass('app.messages') IS NOT NULL").fetchone()
    except Exception as exc:
        pytest.skip(f"Base de datos no disponible: {exc.__class__.__name__}")
    if not (row and row[0]):
        pytest.skip("Migraciones no aplicadas")
    return settings


def olist_loaded(settings: Settings) -> bool:
    with psycopg.connect(settings.analyst_dsn) as conn:
        row = conn.execute("SELECT to_regclass('olist.orders') IS NOT NULL").fetchone()
    return bool(row and row[0])


@pytest.fixture
def repository(settings: Settings) -> Iterator[Repository]:
    """Repositorio real; al terminar borra los mensajes que crearon los tests."""
    tracking = TrackingRepository(settings.app_dsn)
    yield tracking  # type: ignore[misc]
    tracking.cleanup()


def answered(question: str = "¿Clientes nuevos en 2018?", **extra: Any) -> AgentState:
    state: AgentState = {
        "question": "¿y en 2018?",
        "standalone_question": question,
        "sql": "SELECT count(*) AS n FROM olist.orders",
        "answer": "Hubo 99.441.",
        "status": "answered",
        "result": QueryResult(["n"], [(99441,)]),
        "attempts": 1,
        "input_tokens": 100,
        "output_tokens": 20,
    }
    return {**state, **extra}  # type: ignore[typeddict-item]


# ---------------------------------------------------------------- repositorio


def test_thumbs_up_proposes_the_agent_sql(repository: Repository) -> None:
    message_id = repository.save_message(answered(), conversation_id="conv", latency_ms=900)

    candidate = repository.save_feedback(message_id, 1, None)

    assert candidate is not None
    assert candidate.status == "pending" and candidate.source == "thumbs_up"
    assert candidate.question == "¿Clientes nuevos en 2018?"  # la pregunta reescrita, autónoma
    assert candidate.sql == "SELECT count(*) AS n FROM olist.orders"
    assert candidate.id in [c.id for c in repository.list_candidates("pending")]


def test_thumbs_down_keeps_the_comment_and_can_change_its_mind(repository: Repository) -> None:
    message_id = repository.save_message(answered(), conversation_id=None, latency_ms=None)

    first = repository.save_feedback(message_id, -1, "Cuenta pedidos, no clientes nuevos")
    second = repository.save_feedback(message_id, 1, None)

    assert first is not None and first.source == "thumbs_down"
    assert first.comment == "Cuenta pedidos, no clientes nuevos"
    assert second is not None and second.id == first.id and second.source == "thumbs_up"


def test_reviewed_candidates_are_not_changed_by_new_feedback(repository: Repository) -> None:
    message_id = repository.save_message(answered(), conversation_id=None, latency_ms=None)
    candidate = repository.save_feedback(message_id, 1, None)
    assert candidate is not None
    repository.review_candidate(candidate.id, "rejected")

    assert repository.save_feedback(message_id, -1, "otra opinión") is None
    assert repository.get_candidate(candidate.id).status == "rejected"


def test_rejected_questions_do_not_become_candidates(repository: Repository) -> None:
    state = answered(status="rejected", sql=None, result=None)
    message_id = repository.save_message(state, conversation_id=None, latency_ms=None)
    assert repository.save_feedback(message_id, 1, None) is None


def test_unknown_messages(repository: Repository) -> None:
    with pytest.raises(NotFoundError):
        repository.save_feedback("00000000-0000-0000-0000-000000000000", 1, None)
    with pytest.raises(NotFoundError):
        repository.save_feedback("no-es-un-uuid", 1, None)


# ------------------------------------------------------------- aprendizaje


@pytest.fixture
def store(settings: Settings) -> Iterator[VectorStore]:
    test_store = VectorStore(settings.app_dsn, table=TEST_INDEX)
    yield test_store
    test_store.drop()


def test_approved_example_enters_the_index(
    settings: Settings, repository: Repository, store: VectorStore
) -> None:
    if not olist_loaded(settings):
        pytest.skip("Datos de Olist no cargados")
    message_id = repository.save_message(answered(), conversation_id=None, latency_ms=None)
    candidate = repository.save_feedback(message_id, -1, "Debe contar clientes nuevos")
    assert candidate is not None
    corrected = (
        "SELECT count(*) FROM (SELECT c.customer_unique_id FROM olist.orders o "
        "JOIN olist.customers c ON c.customer_id = o.customer_id GROUP BY 1 "
        "HAVING min(o.order_purchase_timestamp) >= '2018-01-01') s"
    )

    result = approve_candidate(
        candidate.id,
        repository=repository,
        store=store,
        embeddings=HashEmbeddings(),
        model_name="fake",
        analyst_dsn=settings.analyst_dsn,
        sql_text=corrected + ";",
    )

    assert result.candidate.status == "approved" and result.row_count == 1
    assert result.candidate.sql == corrected  # sin el «;» final
    examples = {d.id: d for d in store.all("example")}
    document = examples[f"example:approved:{candidate.id}"]
    assert document.name == "¿Clientes nuevos en 2018?"
    assert document.payload == {"sql": corrected, "source": "feedback"}


def test_invalid_sql_is_never_approved(
    settings: Settings, repository: Repository, store: VectorStore
) -> None:
    message_id = repository.save_message(answered(), conversation_id=None, latency_ms=None)
    candidate = repository.save_feedback(message_id, 1, None)
    assert candidate is not None

    with pytest.raises(InvalidExampleError, match="Solo se permiten consultas SELECT"):
        approve_candidate(
            candidate.id,
            repository=repository,
            store=store,
            embeddings=HashEmbeddings(),
            model_name="fake",
            analyst_dsn=settings.analyst_dsn,
            sql_text="DELETE FROM olist.orders",
        )
    assert repository.get_candidate(candidate.id).status == "pending"
    assert store.counts().get("example", 0) == 0


def test_reindex_keeps_approved_examples(settings: Settings, store: VectorStore) -> None:
    if not olist_loaded(settings):
        pytest.skip("Datos de Olist no cargados")
    stats = build_index(
        settings.analyst_dsn,
        store,
        HashEmbeddings(),
        "fake",
        approved=[("abc", "¿Clientes nuevos en 2018?", "SELECT 1")],
    )
    assert "example:approved:abc" in {d.id for d in store.all("example")}
    assert stats.examples >= 21


# --------------------------------------------------------------------- API


@pytest.fixture
def client(settings: Settings, repository: Repository) -> Iterator[TestClient]:
    with_token = settings.model_copy(update={"admin_token": SecretStr("secreto")})
    app.dependency_overrides[get_repository] = lambda: repository
    app.dependency_overrides[get_settings] = lambda: with_token
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_feedback_endpoint(client: TestClient, repository: Repository) -> None:
    message_id = repository.save_message(answered(), conversation_id=None, latency_ms=None)

    response = client.post(f"/api/v1/messages/{message_id}/feedback", json={"rating": 1})

    assert response.status_code == 200
    assert response.json()["candidate_id"]
    unknown = "/api/v1/messages/00000000-0000-0000-0000-000000000000/feedback"
    assert client.post(unknown, json={"rating": 1}).status_code == 404
    assert (
        client.post(f"/api/v1/messages/{message_id}/feedback", json={"rating": 5}).status_code
        == 422
    )


def test_admin_review_endpoints(
    client: TestClient,
    repository: Repository,
    store: VectorStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(admin, "VectorStore", lambda dsn: store)
    monkeypatch.setattr(admin, "get_embeddings", lambda settings: HashEmbeddings())
    monkeypatch.setattr(admin, "reset_agent", lambda: None)
    message_id = repository.save_message(answered(), conversation_id=None, latency_ms=None)
    candidate_id = client.post(
        f"/api/v1/messages/{message_id}/feedback", json={"rating": -1, "comment": "mal"}
    ).json()["candidate_id"]
    headers = {"X-Admin-Token": "secreto"}

    assert client.get("/api/v1/admin/examples").status_code == 401
    pending = client.get("/api/v1/admin/examples", headers=headers).json()
    assert candidate_id in [c["id"] for c in pending]

    invalid = client.post(
        f"/api/v1/admin/examples/{candidate_id}/approve",
        headers=headers,
        json={"sql": "SELECT * FROM app.messages"},
    )
    assert invalid.status_code == 422 and "app" in invalid.json()["detail"]

    rejected = client.post(f"/api/v1/admin/examples/{candidate_id}/reject", headers=headers)
    assert rejected.json()["status"] == "rejected"
    missing = "/api/v1/admin/examples/00000000-0000-0000-0000-000000000000/reject"
    assert client.post(missing, headers=headers).status_code == 404
