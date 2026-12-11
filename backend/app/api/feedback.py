"""Feedback de los usuarios sobre las respuestas (👍 / 👎)."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.api.deps import get_repository
from app.db.repository import NotFoundError, Repository

router = APIRouter(tags=["feedback"])


class FeedbackIn(BaseModel):
    rating: Literal[-1, 1]
    comment: str | None = Field(default=None, max_length=1000)


class FeedbackOut(BaseModel):
    message_id: str
    rating: int
    candidate_id: str | None  # el ejemplo que queda pendiente de revisión, si se creó


@router.post("/messages/{message_id}/feedback")
def send_feedback(
    message_id: str,
    body: FeedbackIn,
    repository: Annotated[Repository, Depends(get_repository)],
) -> FeedbackOut:
    try:
        candidate = repository.save_feedback(message_id, body.rating, body.comment)
    except NotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    return FeedbackOut(
        message_id=message_id,
        rating=body.rating,
        candidate_id=candidate.id if candidate else None,
    )
