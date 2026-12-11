"""Endpoints de administración. Requieren la cabecera X-Admin-Token = ADMIN_TOKEN."""

import secrets
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.api.deps import get_repository, reset_agent
from app.config import Settings, get_settings
from app.db.repository import Candidate, NotFoundError, Repository
from app.llm import LLMNotConfiguredError, get_embeddings
from app.rag.documents import CatalogError
from app.rag.indexer import build_index
from app.rag.learning import InvalidExampleError, approve_candidate
from app.rag.store import VectorStore

router = APIRouter(prefix="/admin", tags=["admin"])


def require_admin(
    settings: Annotated[Settings, Depends(get_settings)],
    x_admin_token: Annotated[str | None, Header()] = None,
) -> None:
    if settings.admin_token is None:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Endpoints de administración deshabilitados (sin ADMIN_TOKEN).",
        )
    expected = settings.admin_token.get_secret_value()
    if x_admin_token is None or not secrets.compare_digest(x_admin_token, expected):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token de administración inválido.")


class ReindexResponse(BaseModel):
    tables: int
    glossary: int
    examples: int
    columns_with_values: int


SettingsDep = Annotated[Settings, Depends(get_settings)]
RepoDep = Annotated[Repository, Depends(get_repository)]


@router.post("/reindex", dependencies=[Depends(require_admin)])
def reindex(settings: SettingsDep, repository: RepoDep) -> ReindexResponse:
    """Reconstruye el índice del RAG: base, knowledge/*.yaml y ejemplos aprobados."""
    approved = [(c.id, c.question, c.sql) for c in repository.approved_examples() if c.sql]
    try:
        stats = build_index(
            settings.analyst_dsn,
            VectorStore(settings.app_dsn),
            get_embeddings(settings),
            settings.embedding_model,
            approved=approved,
        )
    except (CatalogError, LLMNotConfiguredError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    reset_agent()  # el próximo /ask usa el conocimiento nuevo
    return ReindexResponse(**stats.__dict__)


# ------------------------------------------------------------- ejemplos candidatos


class CandidateOut(BaseModel):
    id: str
    message_id: str | None
    question: str
    sql: str | None
    source: str
    comment: str | None
    status: str
    answer: str | None
    created_at: datetime
    reviewed_at: datetime | None

    @classmethod
    def of(cls, candidate: Candidate) -> "CandidateOut":
        return cls(**candidate.__dict__)


class ApproveIn(BaseModel):
    # Opcionales: permiten corregir la pregunta o el SQL antes de aprobar (típico tras un 👎).
    question: str | None = Field(default=None, min_length=3, max_length=500)
    sql: str | None = Field(default=None, min_length=8, max_length=10_000)


class ApproveOut(BaseModel):
    candidate: CandidateOut
    row_count: int


CandidateStatus = Literal["pending", "approved", "rejected"]


@router.get("/examples", dependencies=[Depends(require_admin)])
def list_examples(
    repository: RepoDep,
    status_filter: Annotated[CandidateStatus, Query(alias="status")] = "pending",
) -> list[CandidateOut]:
    return [CandidateOut.of(c) for c in repository.list_candidates(status_filter)]


@router.post("/examples/{candidate_id}/approve", dependencies=[Depends(require_admin)])
def approve_example(
    candidate_id: str, body: ApproveIn, settings: SettingsDep, repository: RepoDep
) -> ApproveOut:
    """Valida y ejecuta el SQL, lo añade al índice del RAG y lo marca como aprobado."""
    try:
        result = approve_candidate(
            candidate_id,
            repository=repository,
            store=VectorStore(settings.app_dsn),
            embeddings=get_embeddings(settings),
            model_name=settings.embedding_model,
            analyst_dsn=settings.analyst_dsn,
            question=body.question,
            sql_text=body.sql,
        )
    except NotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except (InvalidExampleError, LLMNotConfiguredError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    reset_agent()  # el agente vuelve a cargar los ejemplos del índice
    return ApproveOut(candidate=CandidateOut.of(result.candidate), row_count=result.row_count)


@router.post("/examples/{candidate_id}/reject", dependencies=[Depends(require_admin)])
def reject_example(candidate_id: str, repository: RepoDep) -> CandidateOut:
    try:
        return CandidateOut.of(repository.review_candidate(candidate_id, "rejected"))
    except NotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
