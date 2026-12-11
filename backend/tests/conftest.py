import pytest
from pydantic import SecretStr

from app.config import Settings


@pytest.fixture
def fake_settings() -> Settings:
    """Settings que no leen el .env, para tests unitarios."""
    return Settings(
        _env_file=None,
        postgres_password=SecretStr("x"),
        analyst_ro_password=SecretStr("x"),
        app_rw_password=SecretStr("x"),
        openai_api_key=SecretStr("test-key"),
    )
