"""Modelo de lenguaje simulado: permite probar cadenas y grafos sin llamar a ninguna API."""

import hashlib
import math
from collections.abc import Iterator
from typing import Any

from langchain_core.embeddings import Embeddings
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.runnables import Runnable, RunnableLambda

STRUCTURED_USAGE = {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120}
TEXT_USAGE = {"input_tokens": 50, "output_tokens": 10, "total_tokens": 60}


class FakeLLM(GenericFakeChatModel):
    """Salidas estructuradas guionizadas por esquema, consumidas en orden.

    `structured={"SQLGeneration": [{"sql": ...}, {"sql": ...}], "Intent": [{"intent": "data"}]}`
    Cuando se acaba la lista, se repite la última respuesta. `calls` registra lo que recibió.
    """

    structured: dict[str, list[dict[str, Any]]]
    calls: dict[str, list[Any]]

    def __init__(
        self,
        structured: dict[str, list[dict[str, Any]]],
        answers: list[str] | None = None,
        **kwargs: Any,
    ) -> None:
        messages: Iterator[AIMessage] = iter(
            [
                AIMessage(content=text, usage_metadata=TEXT_USAGE)
                for text in (answers or ["Respuesta simulada."] * 10)
            ]
        )
        super().__init__(messages=messages, structured=structured, calls={}, **kwargs)

    def _generate(self, messages: Any, *args: Any, **kwargs: Any) -> Any:
        self.calls.setdefault("text", []).append(messages)
        return super()._generate(messages, *args, **kwargs)

    def _stream(self, messages: Any, *args: Any, **kwargs: Any) -> Any:
        self.calls.setdefault("text", []).append(messages)
        yield from super()._stream(messages, *args, **kwargs)

    def with_structured_output(
        self, schema: Any, *, include_raw: bool = False, **kwargs: Any
    ) -> Runnable[Any, Any]:
        name = schema.__name__
        defaults = {"explanation": "Consulta simulada", "reason": "simulado"}

        def respond(prompt: Any) -> Any:
            self.calls.setdefault(name, []).append(prompt)
            script = self.structured[name]
            fields = script.pop(0) if len(script) > 1 else script[0]
            allowed = schema.model_fields
            parsed = schema(**{k: v for k, v in {**defaults, **fields}.items() if k in allowed})
            raw = AIMessage(content="", usage_metadata=STRUCTURED_USAGE)
            return {"raw": raw, "parsed": parsed, "parsing_error": None} if include_raw else parsed

        return RunnableLambda(respond)


def FakeSQLModel(sql: str, answers: list[str] | None = None) -> FakeLLM:
    """Atajo para la línea base: siempre devuelve el mismo SQL."""
    return FakeLLM({"SQLGeneration": [{"sql": sql}]}, answers)


class HashEmbeddings(Embeddings):
    """Embeddings deterministas por hash (sin numpy ni API). Mismo texto → mismo vector."""

    def __init__(self, size: int = 64) -> None:
        self.size = size

    def _embed(self, text: str) -> list[float]:
        digest = hashlib.sha256(text.encode("utf-8")).digest()
        raw = [(digest[i % len(digest)] - 127.5) / 127.5 for i in range(self.size)]
        norm = math.sqrt(sum(x * x for x in raw)) or 1.0
        return [x / norm for x in raw]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


class FakeRepository:
    """Repositorio en memoria para tests unitarios: nunca toca la base."""

    def __init__(self) -> None:
        self.saved: list[dict[str, Any]] = []

    def save_message(
        self, state: Any, *, conversation_id: str | None, latency_ms: int | None
    ) -> str:
        self.saved.append({"state": state, "conversation_id": conversation_id})
        return f"msg-{len(self.saved)}"


class TrackingRepository:
    """Repositorio real que recuerda los mensajes que crea y los borra con cleanup()."""

    def __init__(self, dsn: str) -> None:
        from app.db.repository import Repository

        self.inner = Repository(dsn)
        self.dsn = dsn
        self.created: list[str] = []

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    def save_message(self, state: Any, **kwargs: Any) -> str:
        message_id = self.inner.save_message(state, **kwargs)
        self.created.append(message_id)
        return message_id

    def cleanup(self) -> None:
        import psycopg

        with psycopg.connect(self.dsn) as conn:
            conn.execute(
                "DELETE FROM app.example_candidates WHERE message_id = ANY(%s::uuid[])",
                (self.created,),
            )
            conn.execute("DELETE FROM app.messages WHERE id = ANY(%s::uuid[])", (self.created,))
