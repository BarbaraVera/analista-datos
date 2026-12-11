"""Construcción del agente a partir de la configuración y ejecución de turnos."""

import logging
from collections.abc import Iterator
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.types import Command

from app.agent.checkpointer import memory_checkpointer
from app.agent.graph import (
    AgentState,
    ClarificationRequest,
    build_graph,
    new_thread_id,
    pending_clarification,
    run_turn,
    stream_turn,
    thread_config,
    turn_input,
)
from app.config import Settings
from app.llm import get_chat_model, get_embeddings
from app.rag.knowledge import load_catalog
from app.rag.retriever import KnowledgeRetriever, SchemaMode
from app.rag.store import VectorStore
from app.sql.schema import load_schema, render_schema

logger = logging.getLogger(__name__)


class SQLAgent:
    def __init__(
        self,
        llm: BaseChatModel,
        analyst_dsn: str,
        retriever: KnowledgeRetriever | None = None,
        checkpointer: BaseCheckpointSaver[Any] | None = None,
        **options: Any,
    ) -> None:
        tables = load_schema(analyst_dsn)
        self.schema_text = render_schema(tables)
        self.allowed_tables = frozenset(t.name for t in tables)
        self.uses_rag = retriever is not None
        self.graph = build_graph(
            llm,
            self.schema_text,
            analyst_dsn,
            self.allowed_tables,
            retriever=retriever,
            checkpointer=checkpointer or memory_checkpointer(),
            **options,
        )

    # --------------------------------------------------------------- turnos
    def run(
        self, question: str, thread_id: str | None = None, *, allow_clarification: bool = False
    ) -> AgentState:
        """Una pregunta. Sin thread_id es una conversación nueva de un solo turno."""
        config = thread_config(
            thread_id or new_thread_id(), allow_clarification=allow_clarification
        )
        return run_turn(self.graph, config, turn_input(question))

    def resume(self, thread_id: str, answer: str) -> AgentState:
        """Responde a una aclaración pendiente y termina el turno."""
        config = thread_config(thread_id, allow_clarification=True)
        return run_turn(self.graph, config, Command(resume=answer))

    def stream(
        self,
        thread_id: str,
        *,
        question: str | None = None,
        resume: str | None = None,
        allow_clarification: bool = True,
    ) -> Iterator[tuple[str, Any]]:
        config = thread_config(thread_id, allow_clarification=allow_clarification)
        graph_input: AgentState | Command[Any] = (
            turn_input(question) if question is not None else Command(resume=resume)
        )
        yield from stream_turn(self.graph, config, graph_input)

    # ------------------------------------------------------------- consultas
    def pending_clarification(self, thread_id: str) -> ClarificationRequest | None:
        return pending_clarification(self.graph, thread_config(thread_id, allow_clarification=True))

    def state(self, thread_id: str) -> AgentState:
        snapshot = self.graph.get_state(thread_config(thread_id, allow_clarification=True))
        values: AgentState = snapshot.values  # type: ignore[assignment]
        return values

    def messages(self, thread_id: str) -> list[AnyMessage]:
        return [
            m
            for m in self.state(thread_id).get("messages", [])
            if isinstance(m, HumanMessage | AIMessage)
        ]


def create_retriever(
    settings: Settings, *, schema_mode: SchemaMode = "full", use_examples: bool = True
) -> KnowledgeRetriever:
    catalog = load_catalog()
    return KnowledgeRetriever(
        VectorStore(settings.app_dsn),
        get_embeddings(settings),
        context=catalog.context,
        relations=catalog.relations,
        schema_mode=schema_mode,
        use_examples=use_examples,
    )


def create_agent(
    settings: Settings,
    *,
    use_rag: bool = True,
    checkpointer: BaseCheckpointSaver[Any] | None = None,
    **options: Any,
) -> SQLAgent:
    retriever = None
    if use_rag:
        try:
            retriever = create_retriever(settings)
        except ValueError as exc:  # índice vacío: se sigue sin RAG, pero se avisa
            logger.warning("RAG desactivado: %s", exc)
    return SQLAgent(
        get_chat_model(settings), settings.analyst_dsn, retriever, checkpointer, **options
    )
