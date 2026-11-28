"""Original text memories and their user-scoped revision feed."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from .models import Base


class TextMemory(Base):
    """A bounded original text record, without a synthetic media storage key."""

    __tablename__ = "text_memories"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "idempotency_key", name="text_memories_owner_operation_key"
        ),
        CheckConstraint("visibility = 'private'", name="text_memories_private_only"),
        CheckConstraint("revision >= 1", name="text_memories_positive_revision"),
        Index("text_memories_owner_created_idx", "user_id", "captured_at", "id"),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    original_content: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    provenance: Mapped[dict] = mapped_column(JSONB, nullable=False)
    occurred_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    visibility: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'private'")
    )
    revision: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("1")
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class TextMemoryRevision(Base):
    """Ordered change metadata and original/corrected snapshots until deletion."""

    __tablename__ = "text_memory_revisions"
    __table_args__ = (
        UniqueConstraint(
            "memory_id", "revision", name="text_memory_revisions_memory_revision_key"
        ),
        CheckConstraint(
            "kind IN ('created', 'corrected', 'deleted')",
            name="text_memory_revisions_kind_check",
        ),
        Index("text_memory_revisions_owner_cursor_idx", "user_id", "change_id"),
    )

    change_id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, autoincrement=True
    )
    memory_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("text_memories.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False)
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
