"""Unified, body-free change log for text and media memory resources."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from .models import Base

RESOURCE_TYPES = ("text_memory", "source_item", "processed_context")
CHANGE_KINDS = ("created", "corrected", "processed", "deleted")


class MemoryChange(Base):
    __tablename__ = "memory_changes"
    __table_args__ = (
        CheckConstraint(
            "resource_type IN ('text_memory', 'source_item', 'processed_context')",
            name="memory_changes_resource_type_check",
        ),
        CheckConstraint(
            "kind IN ('created', 'corrected', 'processed', 'deleted')",
            name="memory_changes_kind_check",
        ),
        Index("memory_changes_owner_cursor_idx", "user_id", "change_id"),
    )

    change_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    resource_type: Mapped[str] = mapped_column(String(32), nullable=False)
    resource_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    revision: Mapped[int | None] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
