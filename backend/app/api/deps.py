"""Dependencias compartidas por los endpoints: un único agente y un único checkpointer."""

import logging
from functools import lru_cache

import psycopg
from fastapi import HTTPException, status

from app.agent.checkpointer import PostgresCheckpointer
from app.agent.graph import AgentState
from app.agent.service import SQLAgent, create_agent
from app.config import get_settings
from app.db.repository import Repository
from app.llm import LLMNotConfiguredError

logger = logging.getLogger(__name__)


@lru_cache
def _checkpointer() -> PostgresCheckpointer:
    return PostgresCheckpointer(get_settings().app_dsn)


@lru_cache
def _build_agent() -> SQLAgent:
    return create_agent(get_settings(), checkpointer=_checkpointer().saver)


def reset_agent() -> None:
    """Reconstruye el agente (p. ej. tras reindexar). Las conversaciones se conservan."""
    _build_agent.cache_clear()


def get_agent() -> SQLAgent:
    try:
        return _build_agent()
    except LLMNotConfiguredError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc


def close_resources() -> None:
    if _checkpointer.cache_info().currsize:
        _checkpointer().close()


def get_repository() -> Repository:
    return Repository(get_settings().app_dsn)


def record_turn(
    repository: Repository,
    state: AgentState,
    *,
    conversation_id: str | None,
    latency_ms: int | None,
) -> str | None:
    """Guarda el turno para el feedback. Si falla (p. ej. sin migraciones), la respuesta sigue."""
    if state.get("status") in (None, "needs_clarification"):
        return None
    try:
        return repository.save_message(
            state, conversation_id=conversation_id, latency_ms=latency_ms
        )
    except psycopg.Error as exc:
        logger.warning("No se pudo guardar el mensaje (¿migraciones aplicadas?): %s", exc)
        return None
