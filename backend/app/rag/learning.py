"""Aprender del feedback: un ejemplo candidato aprobado se añade al índice del RAG.

Antes de añadirlo, el SQL pasa por el mismo validador que el del agente y se ejecuta en modo
solo lectura: nunca entra en el índice un ejemplo que no funcione.
"""

from dataclasses import dataclass

from langchain_core.embeddings import Embeddings

from app.db.repository import Candidate, Repository
from app.rag.documents import approved_example_document
from app.rag.store import VectorStore
from app.sql.executor import DEFAULT_MAX_COST, QueryError, run_readonly_query
from app.sql.schema import load_schema
from app.sql.validator import SQLValidationError, validate_sql


class InvalidExampleError(ValueError):
    """El SQL del ejemplo no es válido o no se puede ejecutar."""


@dataclass(frozen=True)
class ApprovalResult:
    candidate: Candidate
    row_count: int


def check_example_sql(analyst_dsn: str, sql_text: str) -> int:
    """Valida y ejecuta el SQL. Devuelve el número de filas o lanza InvalidExampleError."""
    allowed = frozenset(t.name for t in load_schema(analyst_dsn))
    try:
        validated = validate_sql(sql_text, allowed)
        result = run_readonly_query(analyst_dsn, validated.sql, max_cost=DEFAULT_MAX_COST)
    except (SQLValidationError, QueryError) as exc:
        raise InvalidExampleError(str(exc)) from exc
    return result.row_count


def approve_candidate(
    candidate_id: str,
    *,
    repository: Repository,
    store: VectorStore,
    embeddings: Embeddings,
    model_name: str,
    analyst_dsn: str,
    question: str | None = None,
    sql_text: str | None = None,
) -> ApprovalResult:
    candidate = repository.get_candidate(candidate_id)
    final_question = (question or candidate.question).strip()
    final_sql = (sql_text or candidate.sql or "").strip().rstrip(";").strip()
    if not final_sql:
        raise InvalidExampleError("El ejemplo no tiene SQL: escribe la consulta correcta.")
    row_count = check_example_sql(analyst_dsn, final_sql)

    document = approved_example_document(candidate.id, final_question, final_sql)
    store.upsert(document, embeddings.embed_query(final_question), model_name)
    reviewed = repository.review_candidate(
        candidate.id, "approved", question=final_question, sql=final_sql
    )
    return ApprovalResult(candidate=reviewed, row_count=row_count)
