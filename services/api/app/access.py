"""The single access policy for shareable memory records.

Every viewer-facing query over a shareable memory model must filter through
``readable()``; every owner mutation through ``writable()``. Today both mean
"owned by this user". Household grants (Family sharing) extend ``readable()``
here, in one place, instead of in each route. ``writable()`` stays owner-only:
grants never allow one person to overwrite another's originals.

Personal records (settings, API keys, chat sessions, usage, upload
reservations) are never shared and keep their direct owner filters.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.sql.elements import ColumnElement

from .db.models import DerivedArtifact, ProcessedContext, SourceItem
from .db.text_memory_models import TextMemory

SHAREABLE_MODELS = (SourceItem, ProcessedContext, DerivedArtifact, TextMemory)


def _owner_column(model):
    if model not in SHAREABLE_MODELS:
        raise TypeError(f"{getattr(model, '__name__', model)!r} is not a shareable memory model")
    return model.user_id


def readable(model, user_id: UUID) -> ColumnElement[bool]:
    """Rows of ``model`` this user may see."""
    return _owner_column(model) == user_id


def writable(model, user_id: UUID) -> ColumnElement[bool]:
    """Rows of ``model`` this user may change or delete (owner only)."""
    return _owner_column(model) == user_id


def vector_owner_filter(user_id: str | UUID | None) -> str:
    """Normalize the mandatory owner for vector queries; never search unscoped."""
    if user_id is None or str(user_id).strip() in {"", "None"}:
        raise ValueError("Vector search requires an authenticated owner")
    return str(UUID(str(user_id)))
