from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from app.api import health
from app.config import Settings, get_settings
from app.main import app


@pytest.fixture
def client(fake_settings: Settings) -> Iterator[TestClient]:
    app.dependency_overrides[get_settings] = lambda: fake_settings
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_health_ok(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(health, "check_database", lambda dsn: "ok")

    response = client.get("/api/v1/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["llm_model"] == "openai:gpt-5.4-nano"
    assert body["checks"] == {
        "database_app": "ok",
        "database_analyst": "ok",
        "llm": "configured",
    }


def test_health_degraded_without_api_key(
    client: TestClient, fake_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(health, "check_database", lambda dsn: "ok")
    monkeypatch.setattr(fake_settings, "openai_api_key", None)

    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json()["status"] == "degraded"


def test_health_returns_503_when_database_is_down(
    client: TestClient, fake_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        health, "check_database", lambda dsn: "error" if dsn == fake_settings.analyst_dsn else "ok"
    )

    response = client.get("/api/v1/health")

    assert response.status_code == 503
    assert response.json()["status"] == "error"
    assert response.json()["checks"]["database_analyst"] == "error"


def test_empty_api_key_is_treated_as_missing() -> None:
    settings = Settings(
        _env_file=None,
        postgres_password=SecretStr("x"),
        analyst_ro_password=SecretStr("x"),
        app_rw_password=SecretStr("x"),
        openai_api_key="",
    )
    assert settings.openai_api_key is None
    assert settings.llm_api_key is None


def test_llm_api_key_follows_the_provider(fake_settings: Settings) -> None:
    assert fake_settings.llm_provider == "openai"
    assert fake_settings.llm_api_key == fake_settings.openai_api_key

    anthropic = fake_settings.model_copy(update={"llm_model": "anthropic:claude-opus-5-5"})
    assert anthropic.llm_provider == "anthropic"
    assert anthropic.llm_api_key is None


@pytest.mark.parametrize("value", ["gpt-5", "openia:gpt-5", "openai:"])
def test_invalid_llm_model_is_rejected(value: str) -> None:
    with pytest.raises(ValidationError, match="LLM_MODEL"):
        Settings(
            _env_file=None,
            postgres_password=SecretStr("x"),
            analyst_ro_password=SecretStr("x"),
            app_rw_password=SecretStr("x"),
            llm_model=value,
        )


def test_dsns_use_the_right_roles(fake_settings: Settings) -> None:
    assert "user=analyst_ro" in fake_settings.analyst_dsn
    assert "user=app_rw" in fake_settings.app_dsn
    assert "user=postgres" in fake_settings.admin_dsn
