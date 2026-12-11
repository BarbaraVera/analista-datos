"""Entorno de Alembic: se conecta con el rol app_rw, propietario del esquema `app`."""

from alembic import context
from sqlalchemy import URL, create_engine

from app.config import get_settings

APP_SCHEMA = "app"


def database_url() -> URL:
    override = context.config.attributes.get("database_url")
    if override is not None:
        return override  # type: ignore[no-any-return]
    settings = get_settings()
    return URL.create(
        "postgresql+psycopg",
        username="app_rw",
        password=settings.app_rw_password.get_secret_value(),
        host=settings.postgres_host,
        port=settings.postgres_port,
        database=settings.postgres_db,
    )


def run_migrations() -> None:
    engine = create_engine(database_url())
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            version_table_schema=APP_SCHEMA,  # alembic_version vive en `app`, no en public
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


run_migrations()
