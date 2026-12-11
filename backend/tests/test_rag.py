import re
from collections.abc import Iterator

import pytest
import yaml
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.api import admin
from app.config import Settings, get_settings
from app.main import app
from app.rag.documents import CatalogError, check_catalog, render_table
from app.rag.indexer import IndexStats
from app.rag.knowledge import Catalog, TableInfo, load_catalog, load_examples, load_glossary
from app.rag.retriever import RetrievedContext, join_path_tables, reciprocal_rank_fusion
from app.rag.store import StoredDocument, text_query
from app.sql.schema import Column, Table
from evals.run_eval import DATASET

# ------------------------------------------------------------------ búsqueda


def test_text_query_drops_stopwords_and_uses_prefixes() -> None:
    query = text_query("¿Cuáles fueron las ventas totales de 2017?")
    assert query == "vent:* | total:*"


def test_text_query_without_useful_words() -> None:
    assert text_query("¿Cuál es?") is None


def test_reciprocal_rank_fusion_rewards_agreement() -> None:
    fused = reciprocal_rank_fusion([["a", "b"], ["b", "c"]])
    assert fused[0] == "b"  # aparece en las dos listas
    assert set(fused) == {"a", "b", "c"}


EDGES = {
    "orders": {"customers", "order_items"},
    "customers": {"orders"},
    "order_items": {"orders", "products"},
    "products": {"order_items", "product_category_translation"},
    "product_category_translation": {"products"},
}


def test_join_path_adds_bridge_tables() -> None:
    assert join_path_tables(["customers", "order_items"], EDGES) == [
        "customers",
        "order_items",
        "orders",
    ]


def test_join_path_reaches_translation_through_products() -> None:
    tables = join_path_tables(["orders", "product_category_translation"], EDGES)
    assert {"order_items", "products"} <= set(tables)


def test_join_path_keeps_isolated_tables() -> None:
    assert join_path_tables(["orders", "geolocation"], EDGES) == ["orders", "geolocation"]


def test_context_render_has_all_sections() -> None:
    doc = StoredDocument
    context = RetrievedContext(
        tables=[doc("table:orders", "table", "orders", "TABLE olist.orders", {})],
        glossary=[doc("glossary:ventas", "glossary", "ventas", "ventas: SUM(price)", {})],
        examples=[
            doc("example:1", "example", "¿Ventas 2018?", "¿Ventas 2018?", {"sql": "SELECT 1"})
        ],
    )
    text = context.render("Datos de 2016 a 2018")
    for section in ("CONTEXTO DE LOS DATOS", "ESQUEMA", "DEFINICIONES DE NEGOCIO", "EJEMPLOS"):
        assert section in text
    assert "Pregunta: ¿Ventas 2018?\nSQL:\nSELECT 1" in text


# ---------------------------------------------------------- conocimiento


def _norm(text: str) -> str:
    return re.sub(r"\W+", " ", text.lower()).strip()


def test_knowledge_files_load() -> None:
    catalog = load_catalog()
    assert "orders" in catalog.tables and catalog.context
    assert all(t.definition for t in load_glossary())
    assert len(load_examples()) >= 20


def test_examples_never_repeat_an_eval_question() -> None:
    """Un ejemplo idéntico a una pregunta evaluada inflaría la precisión: sería hacer trampa."""
    eval_questions = {
        _norm(q["question"])
        for q in yaml.safe_load(DATASET.read_text(encoding="utf-8"))["questions"]
    }
    repeated = [e.question for e in load_examples() if _norm(e.question) in eval_questions]
    assert repeated == []


def test_glossary_covers_eval_business_terms() -> None:
    terms = " ".join(f"{t.term} {' '.join(t.synonyms)}" for t in load_glossary())
    eval_glossary = yaml.safe_load(DATASET.read_text(encoding="utf-8"))["glossary"]
    missing = [name for name in eval_glossary if name not in terms]
    assert missing == []


def _table(name: str, *columns: str) -> Table:
    return Table(name, [Column(c, "text", False) for c in columns])


def test_check_catalog_detects_typos() -> None:
    catalog = Catalog("", {"orders": TableInfo("Pedidos", {"order_statu": "typo"})})
    with pytest.raises(CatalogError, match="order_statu"):
        check_catalog(catalog, [_table("orders", "order_id", "order_status")])


def test_render_table_includes_descriptions_and_values() -> None:
    catalog = Catalog("", {"orders": TableInfo("Pedidos", {"order_status": "Estado"})})
    text = render_table(
        _table("orders", "order_status"), catalog, {"order_status": ["delivered", "canceled"]}
    )
    assert "-- Pedidos" in text
    assert "order_status text NOT NULL -- Estado Valores: 'delivered', 'canceled'." in text


# ----------------------------------------------------------------- admin


@pytest.fixture
def client(fake_settings: Settings) -> Iterator[TestClient]:
    app.dependency_overrides[get_settings] = lambda: fake_settings
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_admin_is_disabled_without_token(client: TestClient) -> None:
    assert client.post("/api/v1/admin/reindex").status_code == 403


def test_admin_rejects_wrong_token(client: TestClient, fake_settings: Settings) -> None:
    fake_settings.admin_token = SecretStr("secreto")
    response = client.post("/api/v1/admin/reindex", headers={"X-Admin-Token": "otro"})
    assert response.status_code == 401


def test_admin_reindex_with_valid_token(
    client: TestClient, fake_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_settings.admin_token = SecretStr("secreto")
    monkeypatch.setattr(admin, "get_embeddings", lambda settings: object())
    monkeypatch.setattr(admin, "build_index", lambda *args, **kwargs: IndexStats(9, 18, 20, 5))
    reset_calls: list[bool] = []
    monkeypatch.setattr(admin, "reset_agent", lambda: reset_calls.append(True))

    response = client.post("/api/v1/admin/reindex", headers={"X-Admin-Token": "secreto"})

    assert response.status_code == 200
    assert response.json() == {
        "tables": 9,
        "glossary": 18,
        "examples": 20,
        "columns_with_values": 5,
    }
    assert reset_calls == [True]
