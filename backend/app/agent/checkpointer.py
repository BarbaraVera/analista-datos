"""Persistencia de las conversaciones (checkpointer de LangGraph) en el esquema `checkpoints`."""

from typing import Any

from langchain_core.messages import BaseMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

CHECKPOINT_SCHEMA = "checkpoints"

# Clases propias que se guardan en el estado. LangGraph exige registrarlas explícitamente
# para deserializarlas (protección contra la carga de tipos arbitrarios desde la base).
ALLOWED_TYPES = [("app.sql.executor", "QueryResult")]


def serializer() -> JsonPlusSerializer:
    return JsonPlusSerializer(allowed_msgpack_modules=ALLOWED_TYPES)


def memory_checkpointer() -> BaseCheckpointSaver[Any]:
    """En memoria: para evaluaciones y tests. Se pierde al terminar el proceso."""
    return InMemorySaver(serde=serializer())


class PostgresCheckpointer:
    """PostgresSaver sobre un pool de conexiones del rol app_rw, en el esquema `checkpoints`."""

    def __init__(self, app_dsn: str, *, max_size: int = 10) -> None:
        conninfo = make_conninfo(app_dsn, options=f"-c search_path={CHECKPOINT_SCHEMA}")
        self.pool: ConnectionPool[Any] = ConnectionPool(
            conninfo,
            max_size=max_size,
            kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
            open=True,
        )
        self.saver = PostgresSaver(self.pool, serde=serializer())
        self.saver.setup()  # crea o migra las tablas; es idempotente

    def close(self) -> None:
        self.pool.close()


def message_text(message: BaseMessage) -> str:
    return message.text if isinstance(message.text, str) else str(message.content)
