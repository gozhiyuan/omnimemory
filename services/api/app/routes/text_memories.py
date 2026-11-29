"""Private, sourced text memories for users and independently authorized tools."""

from __future__ import annotations

import base64
import binascii
import json
from datetime import UTC, datetime
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import func, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from ..access import readable
from ..auth import AuthUser, get_current_user, require_scope
from ..config import get_settings
from ..db.change_models import MemoryChange
from ..db.session import get_session
from ..db.text_memory_models import TextMemory, TextMemoryRevision
from ..text_memories import capture_text, correct_text, delete_text, get_owned_memory

router = APIRouter()
UserDependency = Annotated[AuthUser, Depends(get_current_user)]
SessionDependency = Annotated[AsyncSession, Depends(get_session)]


def _aware_utc(value: datetime | None) -> datetime | None:
    if value is not None:
        if value.utcoffset() is None:
            raise ValueError("Timestamp must include an explicit timezone offset")
        return value.astimezone(UTC)
    return value


class StrictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class IngestTextMemoryRequest(StrictRequest):
    idempotency_key: str = Field(
        min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$"
    )
    content: str = Field(min_length=1, max_length=20_000)
    source_kind: Literal["user_text", "chat_excerpt"] = "user_text"
    content_form: Literal[
        "user_quote", "user_paraphrase", "assistant_generated", "tool_output"
    ] = "user_quote"
    author_kind: Literal["user", "assistant", "tool"] = "user"
    source_app: str | None = Field(default=None, max_length=120)
    conversation_ref: str | None = Field(default=None, max_length=1024)
    message_ref: str | None = Field(default=None, max_length=1024)
    source_url: str | None = Field(default=None, max_length=2048)
    on_behalf_of: str | None = Field(default=None, max_length=255)
    derived_from: list[UUID] = Field(default_factory=list, max_length=20)
    occurred_at: datetime | None = None
    occurred_timezone: str | None = Field(default=None, max_length=100)
    time_precision: Literal["unknown", "day", "minute", "second"] = "unknown"
    visibility: Literal["private"] = "private"

    @field_validator("content")
    @classmethod
    def nonempty_content(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Content must include non-whitespace text")
        return value

    @field_validator("occurred_at")
    @classmethod
    def aware_occurred_at(cls, value: datetime | None) -> datetime | None:
        return _aware_utc(value)

    @field_validator("occurred_timezone")
    @classmethod
    def valid_timezone(cls, value: str | None) -> str | None:
        if value is not None:
            try:
                ZoneInfo(value)
            except (ZoneInfoNotFoundError, ValueError) as exc:
                raise ValueError("Use a valid IANA timezone") from exc
        return value

    @field_validator("source_url")
    @classmethod
    def http_source_url(cls, value: str | None) -> str | None:
        if value is not None:
            try:
                parsed = urlsplit(value)
                if (
                    parsed.scheme not in {"http", "https"}
                    or not parsed.hostname
                    or parsed.username
                    or parsed.password
                ):
                    raise ValueError(
                        "Source URL must be HTTP(S), without embedded credentials"
                    )
            except ValueError as exc:
                raise ValueError(
                    "Source URL must be HTTP(S), without embedded credentials"
                ) from exc
        return value

    @model_validator(mode="after")
    def consistent_provenance(self):
        expected_author = {
            "user_quote": "user",
            "user_paraphrase": "user",
            "assistant_generated": "assistant",
            "tool_output": "tool",
        }[self.content_form]
        if self.author_kind != expected_author:
            raise ValueError(
                "Content form must accurately identify the original author"
            )
        if self.author_kind != "user" and self.source_kind != "chat_excerpt":
            raise ValueError(
                "Assistant and tool text must be labeled as a chat excerpt"
            )
        if (self.occurred_at is None) != (self.time_precision == "unknown"):
            raise ValueError(
                "Unknown event time requires unknown precision; known event time requires explicit precision"
            )
        if len(self.derived_from) != len(set(self.derived_from)):
            raise ValueError("Source memory IDs must be unique")
        return self


class TextMemoryCorrectionRequest(StrictRequest):
    expected_revision: int = Field(ge=1)
    content: str = Field(min_length=1, max_length=20_000)
    reason: str | None = Field(default=None, max_length=2000)

    @field_validator("content")
    @classmethod
    def nonempty_content(cls, value: str) -> str:
        return IngestTextMemoryRequest.nonempty_content(value)


class TextMemorySearchRequest(StrictRequest):
    query: str = Field(default="", max_length=1000)
    limit: int = Field(default=20, ge=1, le=50)
    cursor: str | None = Field(default=None, max_length=512)
    occurred_after: datetime | None = None
    occurred_before: datetime | None = None

    @field_validator("occurred_after", "occurred_before")
    @classmethod
    def aware_range(cls, value: datetime | None) -> datetime | None:
        return _aware_utc(value)

    @model_validator(mode="after")
    def ordered_range(self):
        if (
            self.occurred_after
            and self.occurred_before
            and self.occurred_after > self.occurred_before
        ):
            raise ValueError("Event time range must be ordered")
        return self


class TextMemoryDetail(BaseModel):
    memory_id: UUID
    original_content: str
    content: str
    provenance: dict
    occurred_at: datetime | None
    captured_at: datetime
    updated_at: datetime
    visibility: Literal["private"] = "private"
    revision: int
    status: Literal["ready"] = "ready"
    replayed: bool = False


class TextMemorySearchResponse(BaseModel):
    memories: list[TextMemoryDetail]
    next_cursor: str | None


class TextMemoryChange(BaseModel):
    """One entry of the unified media/text change log (identifiers only)."""

    change_id: int
    resource_type: Literal["text_memory", "source_item", "processed_context"]
    resource_id: UUID
    # Deprecated alias kept for text clients: set only for text memories.
    memory_id: UUID | None = None
    revision: int | None = None
    kind: Literal["created", "corrected", "processed", "deleted"]
    changed_at: datetime


class TextMemoryChangesResponse(BaseModel):
    changes: list[TextMemoryChange]
    next_cursor: int
    has_more: bool


class TextMemoryRevisionDetail(BaseModel):
    revision: int
    kind: Literal["created", "corrected", "deleted"]
    changed_at: datetime
    snapshot: dict


class TextMemoryRevisionsResponse(BaseModel):
    memory_id: UUID
    revisions: list[TextMemoryRevisionDetail]
    next_after_revision: int | None = None


class TextMemoryDeletionResponse(BaseModel):
    memory_id: UUID
    revision: int
    status: Literal["deleted"] = "deleted"


def _detail(memory: TextMemory, *, replayed: bool = False) -> TextMemoryDetail:
    return TextMemoryDetail(
        memory_id=memory.id,
        original_content=memory.original_content,
        content=memory.content,
        provenance=memory.provenance,
        occurred_at=memory.occurred_at,
        captured_at=memory.captured_at,
        updated_at=memory.updated_at,
        revision=memory.revision,
        replayed=replayed,
    )


def _check_write(user: AuthUser, content: str | None = None, *, capability: str = "memory:write") -> None:
    require_scope(user, capability)
    settings = get_settings()
    if not settings.text_capture_enabled:
        raise HTTPException(
            status_code=403,
            detail="Text capture is disabled; existing memories remain readable",
        )
    if content is not None and len(content) > settings.text_capture_max_chars:
        raise HTTPException(
            status_code=413, detail="Text exceeds the configured capture limit"
        )


def _encode_cursor(memory: TextMemory) -> str:
    raw = json.dumps(
        [memory.captured_at.isoformat(), str(memory.id)], separators=(",", ":")
    ).encode()
    return base64.urlsafe_b64encode(raw).decode()


def _decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        raw = base64.b64decode(cursor.encode("ascii"), altchars=b"-_", validate=True)
        value = json.loads(raw)
        if not isinstance(value, list) or len(value) != 2:
            raise ValueError
        timestamp = _aware_utc(datetime.fromisoformat(value[0]))
        return timestamp, UUID(value[1])
    except (
        UnicodeError,
        binascii.Error,
        json.JSONDecodeError,
        ValueError,
        TypeError,
    ) as exc:
        raise HTTPException(status_code=422, detail="Invalid memory cursor") from exc


@router.post("/ingest", response_model=TextMemoryDetail)
async def ingest_text_memory(
    request: IngestTextMemoryRequest,
    user: UserDependency,
    session: SessionDependency,
) -> TextMemoryDetail:
    _check_write(user, request.content)
    memory, created = await capture_text(
        session, user.id, request.model_dump(mode="json")
    )
    return _detail(memory, replayed=not created)


@router.post("/items/search", response_model=TextMemorySearchResponse)
async def search_text_memories(
    request: TextMemorySearchRequest,
    user: UserDependency,
    session: SessionDependency,
) -> TextMemorySearchResponse:
    require_scope(user, "memory:read")
    statement = select(TextMemory).where(
        readable(TextMemory, user.id), TextMemory.deleted_at.is_(None)
    )
    query = request.query.strip()
    if query:
        # Simple FTS handles exact names; escaped substring matching also finds CJK.
        matches = func.to_tsvector("simple", TextMemory.content).op("@@")(
            func.plainto_tsquery("simple", query)
        )
        statement = statement.where(
            or_(matches, TextMemory.content.icontains(query, autoescape=True))
        )
    if request.occurred_after:
        statement = statement.where(TextMemory.occurred_at >= request.occurred_after)
    if request.occurred_before:
        statement = statement.where(TextMemory.occurred_at <= request.occurred_before)
    if request.cursor:
        timestamp, memory_id = _decode_cursor(request.cursor)
        statement = statement.where(
            tuple_(TextMemory.captured_at, TextMemory.id) < tuple_(timestamp, memory_id)
        )
    result = await session.execute(
        statement.order_by(TextMemory.captured_at.desc(), TextMemory.id.desc()).limit(
            request.limit + 1
        )
    )
    rows = list(result.scalars().all())
    page = rows[: request.limit]
    return TextMemorySearchResponse(
        memories=[_detail(row) for row in page],
        next_cursor=_encode_cursor(page[-1]) if len(rows) > request.limit else None,
    )


@router.get("/changes", response_model=TextMemoryChangesResponse)
async def get_text_memory_changes(
    user: UserDependency,
    session: SessionDependency,
    after: int = Query(default=0, ge=0, le=9_223_372_036_854_775_807),
    limit: int = Query(default=50, ge=1, le=100),
) -> TextMemoryChangesResponse:
    require_scope(user, "memory:read")
    result = await session.execute(
        select(MemoryChange)
        .where(MemoryChange.user_id == user.id, MemoryChange.change_id > after)
        .order_by(MemoryChange.change_id)
        .limit(limit + 1)
    )
    rows = list(result.scalars().all())
    changes = [
        TextMemoryChange(
            change_id=row.change_id,
            resource_type=row.resource_type,
            resource_id=row.resource_id,
            memory_id=row.resource_id if row.resource_type == "text_memory" else None,
            revision=row.revision,
            kind=row.kind,
            changed_at=row.changed_at,
        )
        for row in rows[:limit]
    ]
    return TextMemoryChangesResponse(
        changes=changes,
        next_cursor=changes[-1].change_id if changes else after,
        has_more=len(rows) > limit,
    )


@router.get("/items/{memory_id}", response_model=TextMemoryDetail)
async def get_text_memory(
    memory_id: UUID,
    user: UserDependency,
    session: SessionDependency,
) -> TextMemoryDetail:
    require_scope(user, "memory:read")
    return _detail(await get_owned_memory(session, user.id, memory_id))


@router.get("/items/{memory_id}/revisions", response_model=TextMemoryRevisionsResponse)
async def get_text_memory_revisions(
    memory_id: UUID,
    user: UserDependency,
    session: SessionDependency,
    after_revision: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
) -> TextMemoryRevisionsResponse:
    require_scope(user, "memory:read")
    await get_owned_memory(session, user.id, memory_id)
    result = await session.execute(
        select(TextMemoryRevision)
        .where(
            TextMemoryRevision.memory_id == memory_id,
            TextMemoryRevision.user_id == user.id,
            TextMemoryRevision.revision > after_revision,
        )
        .order_by(TextMemoryRevision.revision)
        .limit(limit + 1)
    )
    rows = list(result.scalars().all())
    revisions = [
        TextMemoryRevisionDetail(
            revision=row.revision,
            kind=row.kind,
            changed_at=row.changed_at,
            snapshot=row.snapshot,
        )
        for row in rows[:limit]
    ]
    return TextMemoryRevisionsResponse(
        memory_id=memory_id,
        revisions=revisions,
        next_after_revision=revisions[-1].revision if len(rows) > limit else None,
    )


@router.patch("/items/{memory_id}", response_model=TextMemoryDetail)
async def correct_text_memory(
    memory_id: UUID,
    request: TextMemoryCorrectionRequest,
    user: UserDependency,
    session: SessionDependency,
) -> TextMemoryDetail:
    _check_write(user, request.content, capability="memory:correct")
    memory = await correct_text(
        session,
        user.id,
        memory_id,
        expected_revision=request.expected_revision,
        content=request.content,
        reason=request.reason,
    )
    return _detail(memory)


@router.delete("/items/{memory_id}", response_model=TextMemoryDeletionResponse)
async def delete_text_memory(
    memory_id: UUID,
    user: UserDependency,
    session: SessionDependency,
    expected_revision: int = Query(ge=1),
) -> TextMemoryDeletionResponse:
    # Forgetting is never gated on the capture switch: owners can always delete.
    require_scope(user, "memory:delete")
    memory = await delete_text(
        session, user.id, memory_id, expected_revision=expected_revision
    )
    return TextMemoryDeletionResponse(memory_id=memory.id, revision=memory.revision)
