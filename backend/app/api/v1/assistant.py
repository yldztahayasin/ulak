"""Phase 8: hybrid search and the grounded assistant.

Answers are produced asynchronously on the AI worker (local LLM can take tens of seconds); the client polls.
Every answer sentence carries citations to retrieved snippets and a verbatim quote that was verified against the
cited text; sentences that fail verification are returned separately as `rejected`, never as part of the answer.
"""

import uuid
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import DbSession, require_permission
from app.api.v1.events import EventFilters
from app.domain.enums import VerificationStatus
from app.models import AssistantQuery, Event, User
from app.services import assistant as svc

router = APIRouter(tags=["assistant"])
Reader = Annotated[User, Depends(require_permission("events:read"))]
AssistantUser = Annotated[User, Depends(require_permission("assistant:use"))]
MAX_PENDING_PER_USER = 2


class AssistantFilters(BaseModel):
    date_from: date | None = None
    date_to: date | None = None
    category_id: list[int] | None = None
    country: list[str] | None = Field(default=None, max_length=20)
    verification_status: list[VerificationStatus] | None = None
    include_demo: bool = False

    def event_filters(self) -> EventFilters:
        return EventFilters(**self.model_dump())


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    language: Literal["tr", "en"] = "tr"
    filters: AssistantFilters = AssistantFilters()


def _out(q: AssistantQuery) -> dict:
    return {
        "id": str(q.id),
        "question": q.question,
        "language": q.language,
        "filters": q.filters,
        "status": q.status,
        "answer": q.answer,
        "retrieved": q.retrieved,
        "model_version": q.model_version,
        "prompt_version": q.prompt_version,
        "error": q.error,
        "latency_ms": q.latency_ms,
        "created_at": q.created_at.isoformat() if q.created_at else None,
        "finished_at": q.finished_at.isoformat() if q.finished_at else None,
    }


@router.get("/search")
def hybrid_search(
    db: DbSession,
    user: Reader,
    filters: Annotated[EventFilters, Depends()],
    text: Annotated[str, Query(min_length=2, max_length=300)],
    k: Annotated[int, Query(ge=1, le=30)] = 10,
) -> dict:
    """Passage search over source documents (vector + full-text, reciprocal rank fusion). No LLM involved."""
    hits, meta = svc.search(db, text, event_ids=filters.apply(select(Event.id)), include_demo=filters.include_demo, k=k)
    return {"hits": [svc.hit_dict(h) for h in hits], "retrieval": meta}


@router.post("/assistant/queries", status_code=status.HTTP_202_ACCEPTED)
def ask(body: AskIn, db: DbSession, user: AssistantUser) -> dict:
    pending = db.scalar(
        select(func.count()).where(AssistantQuery.user_id == user.id, AssistantQuery.status.in_(("queued", "running")))
    )
    if (pending or 0) >= MAX_PENDING_PER_USER:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many questions in progress")
    q = AssistantQuery(
        user_id=user.id,
        question=body.question.strip(),
        language=body.language,
        filters=body.filters.model_dump(mode="json"),
        status="queued",
    )
    db.add(q)
    db.commit()
    from app.workers.tasks import assistant_answer

    assistant_answer.delay(str(q.id))
    return _out(q)


@router.get("/assistant/queries")
def my_queries(db: DbSession, user: AssistantUser, limit: Annotated[int, Query(ge=1, le=50)] = 20) -> list[dict]:
    rows = db.scalars(
        select(AssistantQuery)
        .where(AssistantQuery.user_id == user.id)
        .order_by(AssistantQuery.created_at.desc())
        .limit(limit)
    )
    return [_out(q) for q in rows]


@router.get("/assistant/queries/{query_id}")
def get_query(query_id: uuid.UUID, db: DbSession, user: AssistantUser) -> dict:
    q = db.get(AssistantQuery, query_id)
    if q is None or q.user_id != user.id:  # questions are private to the asker
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return _out(q)
