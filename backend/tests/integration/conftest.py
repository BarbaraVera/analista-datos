import psycopg
import pytest

from app.config import get_settings
from app.db.migrations import upgrade_database


@pytest.fixture(scope="session", autouse=True)
def migrated_database() -> None:
    """Aplica las migraciones de Alembic si la base está disponible (idempotente)."""
    try:
        with psycopg.connect(get_settings().app_dsn, connect_timeout=3):
            pass
    except Exception:
        return  # los tests de integración se omiten por su cuenta
    upgrade_database()
