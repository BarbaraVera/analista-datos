"""Endpoint de una sola pregunta, sin memoria ni aclaraciones (ver /conversations)."""

import time
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from app.agent.service import SQLAgent
from app.api.deps import get_agent, get_repository, record_turn, reset_agent
from app.db.repository import Repository

__all__ = ["get_agent", "reset_agent", "router"]

router = APIRouter(tags=["ask"])

MAX_ROWS_IN_RESPONSE = 200


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=500)


class FailedAttemptOut(BaseModel):
    sql: str | None
    error: str


class AskResponse(BaseModel):
    message_id: str | None
    question: str
    status: Literal["answered", "rejected", "failed", "needs_clarification"]
    answer: str | None
    sql: str | None
    explanation: str | None
    columns: list[str]
    rows: list[list[Any]]
    row_count: int
    truncated: bool
    attempts: int
    failed_attempts: list[FailedAttemptOut]
    retrieved: dict[str, list[str]]
    chart: dict[str, Any] | None
    input_tokens: int
    output_tokens: int


@router.post("/ask")
def ask(
    body: AskRequest,
    agent: Annotated[SQLAgent, Depends(get_agent)],
    repository: Annotated[Repository, Depends(get_repository)],
) -> AskResponse:
    started = time.perf_counter()
    state = agent.run(body.question)
    message_id = record_turn(
        repository,
        state,
        conversation_id=None,
        latency_ms=int((time.perf_counter() - started) * 1000),
    )
    result = state.get("result")
    rows = result.rows[:MAX_ROWS_IN_RESPONSE] if result else []
    return AskResponse(
        message_id=message_id,
        question=body.question,
        status=state.get("status", "failed"),
        answer=state.get("answer"),
        sql=state.get("sql"),
        explanation=state.get("explanation"),
        columns=result.columns if result else [],
        rows=jsonable_encoder([list(r) for r in rows]),
        row_count=result.row_count if result else 0,
        truncated=bool(result and (result.truncated or result.row_count > len(rows))),
        attempts=state.get("attempts", 0),
        failed_attempts=[FailedAttemptOut(**a) for a in state.get("history", [])],
        retrieved=state.get("retrieved", {}),
        chart=state.get("chart"),
        input_tokens=state.get("input_tokens", 0),
        output_tokens=state.get("output_tokens", 0),
    )
