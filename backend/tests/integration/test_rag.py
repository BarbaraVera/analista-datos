"""RAG contra la base real, con embeddings simulados y una tabla de índice aparte."""

from collections.abc import Iterator

import psycopg
import pytest

from app.agent.service import SQLAgent
from app.config import Settings, get_settings
from app.rag.indexer import build_index
from app.rag.knowledge import load_catalog
from app.rag.retriever import KnowledgeRetriever
from app.rag.store import VectorStore
from tests.fakes import FakeLLM, HashEmbeddings

pytestmark = pytest.mark.integration

TEST_TABLE = "documents_test"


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


@pytest.fixture(scope="module")
def store(settings: Settings) -> Iterator[VectorStore]:
    store = VectorStore(settings.app_dsn, table=TEST_TABLE)
    build_index(settings.analyst_dsn, store, HashEmbeddings(), "fake")
    yield store
    store.drop()


def make_retriever(store: VectorStore, **options: object) -> KnowledgeRetriever:
    catalog = load_catalog()
    return KnowledgeRetriever(
        store,
        HashEmbeddings(),
        context=catalog.context,
        relations=catalog.relations,
        **options,  # type: ignore[arg-type]
    )


def test_index_contains_every_kind(store: VectorStore) -> None:
    counts = store.counts()
    assert counts["table"] == 9
    assert counts["glossary"] >= 15
    assert counts["example"] >= 20


def test_table_documents_include_real_column_values(store: VectorStore) -> None:
    orders = next(d for d in store.all("table") if d.name == "orders")
    assert "'canceled'" in orders.content and "'delivered'" in orders.content
    assert "customer_unique_id" in orders.content  # descripción del catálogo


def test_text_search_finds_glossary_terms(store: VectorStore) -> None:
    ids = store.text_search("glossary", "¿Cuál es la tasa de recompra?", k=3)
    assert ids[0] == "glossary:tasa de recompra"


def test_full_mode_returns_every_table(store: VectorStore) -> None:
    context = make_retriever(store).retrieve("¿Cuántos pedidos hay?")
    assert len(context.tables) == 9


def test_retrieved_mode_adds_join_tables(store: VectorStore) -> None:
    context = make_retriever(store, schema_mode="retrieved", k_tables=2).retrieve(
        "ventas por categoría y estado del cliente"
    )
    names = {t.name for t in context.tables}
    # Para unir categorías y clientes hacen falta los puentes.
    if {"product_category_translation", "customers"} <= names:
        assert {"products", "order_items", "orders"} <= names


def test_graph_prompt_includes_retrieved_knowledge(settings: Settings, store: VectorStore) -> None:
    llm = FakeLLM(
        {
            "Intent": [{"intent": "data"}],
            "SQLGeneration": [{"sql": "SELECT count(*) FROM olist.orders"}],
        }
    )
    agent = SQLAgent(llm, settings.analyst_dsn, make_retriever(store), explain=False)

    state = agent.run("¿Cuál es la tasa de recompra?")

    assert state["status"] == "answered"
    prompt = str(llm.calls["SQLGeneration"][0])
    assert "DEFINICIONES DE NEGOCIO" in prompt
    assert "tasa de recompra" in prompt
    assert "Valores:" in prompt
    assert state["retrieved"]["tables"]


def test_schema_endpoint_lists_tables_with_descriptions(settings: Settings) -> None:
    from fastapi.testclient import TestClient

    from app.main import app

    body = TestClient(app).get("/api/v1/schema").json()
    orders = next(t for t in body["tables"] if t["name"] == "orders")
    assert orders["description"] and orders["approx_rows"] > 90_000
    status = next(c for c in orders["columns"] if c["name"] == "order_status")
    assert "canceled" in status["description"]
    assert len(body["suggestions"]) >= 5
