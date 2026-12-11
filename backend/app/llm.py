"""Creación del modelo de lenguaje, independiente del proveedor."""

from langchain.chat_models import init_chat_model
from langchain.embeddings import init_embeddings
from langchain_core.embeddings import Embeddings
from langchain_core.language_models import BaseChatModel

from app.config import Settings


class LLMNotConfiguredError(RuntimeError):
    """No hay API key para el proveedor configurado en LLM_MODEL."""


def get_chat_model(settings: Settings) -> BaseChatModel:
    api_key = settings.llm_api_key
    if api_key is None:
        raise LLMNotConfiguredError(
            f"Falta la API key de '{settings.llm_provider}' para LLM_MODEL={settings.llm_model}. "
            f"Añádela al .env ({settings.llm_provider.upper()}_API_KEY)."
        )
    return init_chat_model(
        settings.llm_model,
        api_key=api_key.get_secret_value(),
        timeout=60,
        max_retries=2,
    )


def get_embeddings(settings: Settings) -> Embeddings:
    provider = settings.embedding_model.partition(":")[0]
    api_key = settings.api_key_for(provider)
    if api_key is None:
        raise LLMNotConfiguredError(
            f"Falta la API key de '{provider}' para EMBEDDING_MODEL={settings.embedding_model}."
        )
    return init_embeddings(settings.embedding_model, api_key=api_key.get_secret_value())
