"""Acceso al esquema `app`: mensajes respondidos, feedback y ejemplos candidatos."""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

import psycopg
from psycopg.rows import dict_row

from app.agent.graph import AgentState

Rating = Literal[-1, 1]
CandidateStatus = Literal["pending", "approved", "rejected"]


@dataclass(frozen=True)
class Candidate:
    id: str
    message_id: str | None
    question: str
    sql: str | None
    source: str
    comment: str | None
    status: CandidateStatus
    created_at: datetime
    reviewed_at: datetime | None
    answer: str | None = None


class NotFoundError(LookupError):
    pass


class Repository:
    def __init__(self, dsn: str) -> None:
        self._dsn = dsn

    def _connect(self) -> psycopg.Connection[dict[str, Any]]:
        return psycopg.connect(self._dsn, connect_timeout=5, row_factory=dict_row)

    # ------------------------------------------------------------ mensajes
    def save_message(
        self, state: AgentState, *, conversation_id: str | None, latency_ms: int | None
    ) -> str:
        """Guarda un turno terminado y devuelve su id (el que usa el feedback)."""
        result = state.get("result")
        with self._connect() as conn:
            row = conn.execute(
                """
                INSERT INTO app.messages
                    (conversation_id, question, standalone_question, sql, answer, status,
                     row_count, attempts, input_tokens, output_tokens, latency_ms)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    conversation_id,
                    state.get("question", ""),
                    state.get("standalone_question"),
                    state.get("sql"),
                    state.get("answer"),
                    state.get("status", "failed"),
                    result.row_count if result else None,
                    state.get("attempts", 0),
                    state.get("input_tokens", 0),
                    state.get("output_tokens", 0),
                    latency_ms,
                ),
            ).fetchone()
        assert row is not None  # noqa: S101 - RETURNING siempre devuelve la fila
        return str(row["id"])

    # ------------------------------------------------------------ feedback
    def save_feedback(
        self, message_id: str, rating: Rating, comment: str | None
    ) -> Candidate | None:
        """Registra 👍/👎 y crea (o actualiza) el ejemplo candidato para revisión.

        👍 propone el SQL del agente como ejemplo; 👎 lo propone para que alguien lo corrija.
        Un candidato ya revisado no se modifica.
        """
        _check_uuid(message_id)
        with self._connect() as conn:
            message = conn.execute(
                "SELECT id, question, standalone_question, sql, status "
                "FROM app.messages WHERE id = %s",
                (message_id,),
            ).fetchone()
            if message is None:
                raise NotFoundError("Mensaje no encontrado.")
            conn.execute(
                """
                INSERT INTO app.feedback (message_id, rating, comment) VALUES (%s, %s, %s)
                ON CONFLICT (message_id) DO UPDATE
                SET rating = EXCLUDED.rating, comment = EXCLUDED.comment, updated_at = now()
                """,
                (message_id, rating, comment),
            )
            if message["status"] not in ("answered", "failed"):
                return None  # rechazos y aclaraciones: no hay SQL que enseñar
            row = conn.execute(
                """
                INSERT INTO app.example_candidates (message_id, question, sql, source, comment)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (message_id) DO UPDATE
                SET source = EXCLUDED.source, comment = EXCLUDED.comment
                WHERE app.example_candidates.status = 'pending'
                RETURNING *
                """,
                (
                    message_id,
                    message["standalone_question"] or message["question"],
                    message["sql"],
                    "thumbs_up" if rating == 1 else "thumbs_down",
                    comment,
                ),
            ).fetchone()
        return _candidate(row) if row else None

    # ---------------------------------------------------------- candidatos
    def list_candidates(self, status: CandidateStatus = "pending") -> list[Candidate]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT c.*, m.answer
                FROM app.example_candidates c
                LEFT JOIN app.messages m ON m.id = c.message_id
                WHERE c.status = %s
                ORDER BY c.created_at
                """,
                (status,),
            ).fetchall()
        return [_candidate(r) for r in rows]

    def get_candidate(self, candidate_id: str) -> Candidate:
        _check_uuid(candidate_id)
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT c.*, m.answer FROM app.example_candidates c
                LEFT JOIN app.messages m ON m.id = c.message_id WHERE c.id = %s
                """,
                (candidate_id,),
            ).fetchone()
        if row is None:
            raise NotFoundError("Ejemplo candidato no encontrado.")
        return _candidate(row)

    def review_candidate(
        self,
        candidate_id: str,
        status: Literal["approved", "rejected"],
        *,
        question: str | None = None,
        sql: str | None = None,
    ) -> Candidate:
        _check_uuid(candidate_id)
        with self._connect() as conn:
            row = conn.execute(
                """
                UPDATE app.example_candidates
                SET status = %s, reviewed_at = now(),
                    question = coalesce(%s, question), sql = coalesce(%s, sql)
                WHERE id = %s
                RETURNING *
                """,
                (status, question, sql, candidate_id),
            ).fetchone()
        if row is None:
            raise NotFoundError("Ejemplo candidato no encontrado.")
        return _candidate(row)

    def approved_examples(self) -> list[Candidate]:
        """Ejemplos aprobados; si las tablas aún no existen, ninguno."""
        try:
            return self.list_candidates("approved")
        except psycopg.errors.UndefinedTable:
            return []


def _candidate(row: dict[str, Any]) -> Candidate:
    return Candidate(
        id=str(row["id"]),
        message_id=str(row["message_id"]) if row.get("message_id") else None,
        question=row["question"],
        sql=row.get("sql"),
        source=row["source"],
        comment=row.get("comment"),
        status=row["status"],
        created_at=row["created_at"],
        reviewed_at=row.get("reviewed_at"),
        answer=row.get("answer"),
    )


def _check_uuid(value: str) -> None:
    try:
        uuid.UUID(value)
    except ValueError as exc:
        raise NotFoundError("Identificador inválido.") from exc
