"""Verifica contra la base real que el rol de solo lectura no puede modificar nada.

Necesita `docker compose up -d` y un .env. Si la base no responde, los tests se omiten.
"""

from collections.abc import Iterator

import psycopg
import pytest
from psycopg import errors

from app.config import Settings, get_settings

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def settings() -> Settings:
    try:
        settings = get_settings()
        with psycopg.connect(settings.admin_dsn, connect_timeout=3):
            pass
    except Exception as exc:
        pytest.skip(f"Base de datos no disponible: {exc.__class__.__name__}")
    return settings


@pytest.fixture
def analyst(settings: Settings) -> Iterator[psycopg.Connection]:
    with psycopg.connect(settings.analyst_dsn) as conn:
        yield conn


def olist_loaded(settings: Settings) -> bool:
    with psycopg.connect(settings.admin_dsn) as conn:
        row = conn.execute("SELECT to_regclass('olist.orders') IS NOT NULL").fetchone()
    return bool(row and row[0])


def test_analyst_sessions_are_read_only(analyst: psycopg.Connection) -> None:
    row = analyst.execute("SHOW default_transaction_read_only").fetchone()
    assert row == ("on",)


def test_analyst_search_path_is_olist(analyst: psycopg.Connection) -> None:
    row = analyst.execute("SHOW search_path").fetchone()
    assert row == ("olist",)


def test_analyst_cannot_create_tables_even_in_read_write_transaction(
    analyst: psycopg.Connection,
) -> None:
    analyst.execute("SET TRANSACTION READ WRITE")
    with pytest.raises(errors.InsufficientPrivilege):
        analyst.execute("CREATE TABLE olist.hack (id int)")


def test_analyst_cannot_touch_app_schemas(analyst: psycopg.Connection) -> None:
    analyst.execute("SET TRANSACTION READ WRITE")
    with pytest.raises(errors.InsufficientPrivilege):
        analyst.execute("CREATE TABLE app.hack (id int)")


def test_analyst_can_read_but_not_delete_olist(
    settings: Settings, analyst: psycopg.Connection
) -> None:
    if not olist_loaded(settings):
        pytest.skip("Datos de Olist no cargados (ejecuta scripts/load_olist.py)")

    row = analyst.execute("SELECT count(*) FROM orders").fetchone()
    assert row is not None and row[0] > 0

    analyst.rollback()
    analyst.execute("SET TRANSACTION READ WRITE")
    with pytest.raises(errors.InsufficientPrivilege):
        analyst.execute("DELETE FROM orders")


def test_app_role_can_write_its_schema(settings: Settings) -> None:
    with psycopg.connect(settings.app_dsn) as conn:
        conn.execute("CREATE TABLE app._smoke_test (id int)")
        conn.execute("INSERT INTO app._smoke_test VALUES (1)")
        conn.rollback()
