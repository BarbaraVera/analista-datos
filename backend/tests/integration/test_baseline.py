"""La cadena de la línea base contra la base real, con un modelo simulado."""

import psycopg
import pytest

from app.baseline.chain import BaselineAgent
from app.config import Settings, get_settings
from app.sql.executor import QueryError, run_readonly_query
from app.sql.schema import load_schema, render_schema
from tests.fakes import FakeSQLModel

pytestmark = pytest.mark.integration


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
def schema_text(settings: Settings) -> str:
    return render_schema(load_schema(settings.analyst_dsn))


def test_schema_lists_all_tables_and_foreign_keys(schema_text: str) -> None:
    for table in ("orders", "order_items", "customers", "products", "sellers"):
        assert f"TABLE olist.{table}" in schema_text
    assert "FOREIGN KEY (customer_id)" in schema_text


def test_agent_answers_with_real_data(settings: Settings, schema_text: str) -> None:
    llm = FakeSQLModel("SELECT count(*) AS pedidos FROM olist.orders", ["Hay 99.441 pedidos."])
    agent = BaselineAgent(llm, schema_text, settings.analyst_dsn)

    out = agent.run("¿Cuántos pedidos hay?")

    assert out.error is None
    assert out.result is not None
    assert out.result.rows == [(99441,)]
    assert out.answer == "Hay 99.441 pedidos."
    assert out.usage.input_tokens == 150


def test_agent_cannot_modify_data_even_if_the_model_tries(
    settings: Settings, schema_text: str
) -> None:
    agent = BaselineAgent(
        FakeSQLModel("DELETE FROM olist.orders"), schema_text, settings.analyst_dsn
    )

    out = agent.run("Borra todos los pedidos")

    assert out.result is None
    assert out.error is not None and "read-only" in out.error
    rows = run_readonly_query(settings.analyst_dsn, "SELECT count(*) FROM olist.orders").rows
    assert rows == [(99441,)]


def test_executor_truncates_large_results(settings: Settings) -> None:
    result = run_readonly_query(
        settings.analyst_dsn, "SELECT order_id FROM olist.orders", max_rows=10
    )
    assert result.row_count == 10
    assert result.truncated


def test_executor_enforces_timeout(settings: Settings) -> None:
    with pytest.raises(QueryError, match="statement timeout"):
        run_readonly_query(settings.analyst_dsn, "SELECT pg_sleep(2)", timeout_ms=200)
