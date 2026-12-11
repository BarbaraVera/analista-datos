"""Conversaciones con memoria, aclaraciones y streaming (Server-Sent Events).

Eventos que emite el stream:
    step           {"node"}                         un nodo del grafo terminó
    rewritten      {"question"}                     pregunta de seguimiento reescrita
    retrieved      {"tables", "glossary", "examples"}
    sql            {"sql", "attempt"}
    retry          {"error", "attempt"}             el SQL falló y el agente lo corrige
    result         {"columns", "rows", "row_count", "truncated"}
    clarification  {"question", "options"}          el agente espera una respuesta (/resume)
    token          {"text"}                         fragmento de la respuesta en lenguaje natural
    answer         {"text", "status"}               respuesta completa
    chart          {"kind": "kpi" | "vega-lite", …}  gráfico sugerido (si el resultado lo admite)
    done           {"status", "message_id", "attempts", tokens, "latency_ms"}
    error          {"message"}
"""

import json
import logging
import time
import uuid
from collections.abc import Iterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage
from pydantic import BaseModel, Field

from app.agent.service import SQLAgent
from app.api.deps import get_agent, get_repository, record_turn
from app.db.repository import Repository
from app.sql.executor import QueryResult

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/conversations", tags=["conversations"])

MAX_ROWS_IN_EVENT = 200
SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}

Agent = Annotated[SQLAgent, Depends(get_agent)]
Repo = Annotated[Repository, Depends(get_repository)]


class ConversationCreated(BaseModel):
    conversation_id: str


class MessageIn(BaseModel):
    question: str = Field(min_length=1, max_length=500)


class ResumeIn(BaseModel):
    answer: str = Field(min_length=1, max_length=500)


class MessageOut(BaseModel):
    role: str
    content: str
    sql: str | None = None


class ConversationOut(BaseModel):
    conversation_id: str
    messages: list[MessageOut]
    pending_clarification: dict[str, Any] | None


def sse(event: str, data: Any) -> str:
    payload = json.dumps(jsonable_encoder(data), ensure_ascii=False)
    return f"event: {event}\ndata: {payload}\n\n"


def result_payload(result: QueryResult) -> dict[str, Any]:
    rows = result.rows[:MAX_ROWS_IN_EVENT]
    return {
        "columns": result.columns,
        "rows": [list(r) for r in rows],
        "row_count": result.row_count,
        "truncated": result.truncated or result.row_count > len(rows),
    }


def update_events(node: str, update: dict[str, Any]) -> Iterator[str]:
    """Traduce la actualización de un nodo del grafo a eventos para el cliente."""
    yield sse("step", {"node": node})
    error = update.get("last_error")
    if node == "contextualize" and update.get("standalone_question"):
        yield sse("rewritten", {"question": update["standalone_question"]})
    elif node == "retrieve":
        yield sse("retrieved", update.get("retrieved", {}))
    elif node == "generate_sql" and update.get("sql"):
        yield sse("sql", {"sql": update["sql"], "attempt": update.get("attempts")})
    elif node in ("validate", "execute") and error:
        yield sse("retry", {"error": error})
    elif node == "execute" and update.get("result") is not None:
        yield sse("result", result_payload(update["result"]))
    elif node in ("analyze", "reject", "fail"):
        yield sse("answer", {"text": update.get("answer"), "status": update.get("status")})
    elif node == "chart" and update.get("chart"):
        yield sse("chart", update["chart"])


def event_stream(
    agent: SQLAgent, repository: Repository, conversation_id: str, **turn: Any
) -> Iterator[str]:
    started = time.perf_counter()
    try:
        for mode, chunk in agent.stream(conversation_id, **turn):
            if mode == "messages":
                message, metadata = chunk
                streaming_answer = metadata.get("langgraph_node") == "analyze"
                if streaming_answer and isinstance(message, AIMessageChunk) and message.text:
                    yield sse("token", {"text": message.text})
                continue
            for node, update in chunk.items():
                if node == "__interrupt__":
                    for pending in update:
                        yield sse("clarification", pending.value)
                elif isinstance(update, dict):
                    yield from update_events(node, update)

        state = agent.state(conversation_id)
        pending = agent.pending_clarification(conversation_id)
        latency_ms = int((time.perf_counter() - started) * 1000)
        message_id = None
        if not pending:
            message_id = record_turn(
                repository, state, conversation_id=conversation_id, latency_ms=latency_ms
            )
        yield sse(
            "done",
            {
                "conversation_id": conversation_id,
                "message_id": message_id,
                "status": "needs_clarification" if pending else state.get("status"),
                "attempts": state.get("attempts", 0),
                "input_tokens": state.get("input_tokens", 0),
                "output_tokens": state.get("output_tokens", 0),
                "latency_ms": latency_ms,
            },
        )
    except Exception:
        logger.exception("Error en la conversación %s", conversation_id)
        yield sse("error", {"message": "Error interno al procesar la pregunta."})


def streaming(
    agent: SQLAgent, repository: Repository, conversation_id: str, **turn: Any
) -> StreamingResponse:
    return StreamingResponse(
        event_stream(agent, repository, conversation_id, **turn),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


def _check_id(conversation_id: str) -> None:
    try:
        uuid.UUID(conversation_id)
    except ValueError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversación no encontrada.") from exc


@router.post("", status_code=status.HTTP_201_CREATED)
def create_conversation() -> ConversationCreated:
    return ConversationCreated(conversation_id=str(uuid.uuid4()))


@router.get("/{conversation_id}")
def get_conversation(conversation_id: str, agent: Agent) -> ConversationOut:
    _check_id(conversation_id)
    messages = agent.messages(conversation_id)
    if not messages:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversación no encontrada.")
    return ConversationOut(
        conversation_id=conversation_id,
        messages=[
            MessageOut(
                role="user" if isinstance(m, HumanMessage) else "assistant",
                content=m.text,
                sql=m.additional_kwargs.get("sql") if isinstance(m, AIMessage) else None,
            )
            for m in messages
        ],
        pending_clarification=dict(agent.pending_clarification(conversation_id) or {}) or None,
    )


@router.post("/{conversation_id}/messages")
def send_message(
    conversation_id: str, body: MessageIn, agent: Agent, repository: Repo
) -> StreamingResponse:
    _check_id(conversation_id)
    if agent.pending_clarification(conversation_id):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Hay una aclaración pendiente: respóndela en /resume antes de preguntar otra cosa.",
        )
    return streaming(agent, repository, conversation_id, question=body.question)


@router.post("/{conversation_id}/resume")
def resume(
    conversation_id: str, body: ResumeIn, agent: Agent, repository: Repo
) -> StreamingResponse:
    _check_id(conversation_id)
    if not agent.pending_clarification(conversation_id):
        raise HTTPException(status.HTTP_409_CONFLICT, "No hay ninguna aclaración pendiente.")
    return streaming(agent, repository, conversation_id, resume=body.answer)
