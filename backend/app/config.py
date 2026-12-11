"""Configuración de la aplicación, leída de variables de entorno y del .env de la raíz."""

from functools import lru_cache
from pathlib import Path

from psycopg.conninfo import make_conninfo
from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]
SUPPORTED_PROVIDERS = ("openai", "anthropic")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    postgres_host: str = "localhost"
    postgres_port: int = 5434
    postgres_db: str = "analista"
    postgres_user: str = "postgres"
    postgres_password: SecretStr
    analyst_ro_password: SecretStr
    app_rw_password: SecretStr

    # Formato "proveedor:modelo" (el de init_chat_model de LangChain).
    llm_model: str = "openai:gpt-5.4-nano"
    openai_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
    # Embeddings para el RAG (formato proveedor:modelo de init_embeddings).
    embedding_model: str = "openai:text-embedding-3-small"
    # Protege los endpoints /admin. Sin valor, esos endpoints quedan deshabilitados.
    admin_token: SecretStr | None = None

    @field_validator("openai_api_key", "anthropic_api_key", "admin_token", mode="before")
    @classmethod
    def _empty_key_is_none(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator("llm_model")
    @classmethod
    def _check_llm_model(cls, value: str) -> str:
        provider, sep, model = value.partition(":")
        if not sep or not model or provider not in SUPPORTED_PROVIDERS:
            raise ValueError(
                f"LLM_MODEL debe ser 'proveedor:modelo' con proveedor en {SUPPORTED_PROVIDERS}, "
                f"por ejemplo 'openai:gpt-5.4-nano'. Recibido: {value!r}"
            )
        return value

    @property
    def llm_provider(self) -> str:
        return self.llm_model.partition(":")[0]

    @property
    def llm_api_key(self) -> SecretStr | None:
        """API key del proveedor configurado en LLM_MODEL."""
        return self.api_key_for(self.llm_provider)

    def api_key_for(self, provider: str) -> SecretStr | None:
        return {"openai": self.openai_api_key, "anthropic": self.anthropic_api_key}.get(provider)

    def _dsn(self, user: str, password: SecretStr) -> str:
        return make_conninfo(
            host=self.postgres_host,
            port=self.postgres_port,
            dbname=self.postgres_db,
            user=user,
            password=password.get_secret_value(),
        )

    @property
    def admin_dsn(self) -> str:
        """Superusuario. Solo para scripts de mantenimiento, nunca para la API."""
        return self._dsn(self.postgres_user, self.postgres_password)

    @property
    def app_dsn(self) -> str:
        """Rol de la aplicación: esquemas app, rag y checkpoints."""
        return self._dsn("app_rw", self.app_rw_password)

    @property
    def analyst_dsn(self) -> str:
        """Rol de solo lectura con el que se ejecuta el SQL generado por el modelo."""
        return self._dsn("analyst_ro", self.analyst_ro_password)


@lru_cache
def get_settings() -> Settings:
    return Settings()  # los valores llegan del entorno
