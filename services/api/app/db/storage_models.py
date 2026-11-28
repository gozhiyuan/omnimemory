"""Ownership reservations for browser uploads, including profile images."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from .models import Base


class UploadObject(Base):
    """A key reserved by the server for one user's authorized upload."""

    __tablename__ = "upload_objects"
    __table_args__ = (
        CheckConstraint("purpose IN ('uploads', 'avatars')", name="upload_objects_purpose_check"),
        CheckConstraint("device_seq IS NULL OR device_seq >= 0", name="upload_objects_device_seq_check"),
        CheckConstraint("device_id IS NOT NULL OR device_seq IS NULL", name="upload_objects_device_binding_check"),
        Index("upload_objects_user_created_idx", "user_id", "created_at"),
        Index("upload_objects_device_idx", "device_id"),
    )

    storage_key: Mapped[str] = mapped_column(Text, primary_key=True)
    user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    device_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("devices.id", ondelete="CASCADE"), nullable=True
    )
    device_seq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    purpose: Mapped[str] = mapped_column(String(32), nullable=False)
    content_type: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("NOW()"), nullable=False
    )
