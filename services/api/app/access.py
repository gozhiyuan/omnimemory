"""The single access policy for shareable memory records.

Every viewer-facing query over a shareable memory model must filter through
``readable()``; every owner mutation through ``writable()``. ``readable()`` adds active
household grants (Family sharing) here, in one place. ``owned()`` is for
personal views such as dashboard counts. ``writable()`` stays owner-only:
grants never allow one person to overwrite another's originals.

Personal records (settings, API keys, chat sessions, usage, upload
reservations) are never shared and keep their direct owner filters.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import aliased
from sqlalchemy.sql.elements import ColumnElement

from .db.household_models import HouseholdMember, ResourceGrant
from .db.models import DerivedArtifact, ProcessedContext, SourceItem
from .db.text_memory_models import TextMemory

SHAREABLE_MODELS = (SourceItem, ProcessedContext, DerivedArtifact, TextMemory)


def _owner_column(model):
    if model not in SHAREABLE_MODELS:
        raise TypeError(f"{getattr(model, '__name__', model)!r} is not a shareable memory model")
    return model.user_id


def owned(model, user_id: UUID) -> ColumnElement[bool]:
    """Rows in the user's own library (personal stats, "my uploads")."""
    return _owner_column(model) == user_id


def _active_grant(resource_type: str, resource_id_column, owner_column, viewer_id: UUID):
    """An active household grant of this resource, visible to ``viewer_id``.

    Both the viewer and the owner must currently belong to the grant's
    household, so leaving (or removal) ends visibility in both directions.
    """
    viewer = aliased(HouseholdMember)
    owner = aliased(HouseholdMember)
    return (
        select(ResourceGrant.id)
        .join(viewer, and_(viewer.household_id == ResourceGrant.household_id, viewer.user_id == viewer_id))
        .join(owner, and_(owner.household_id == ResourceGrant.household_id, owner.user_id == ResourceGrant.owner_id))
        .where(
            ResourceGrant.resource_type == resource_type,
            ResourceGrant.resource_id == resource_id_column,
            ResourceGrant.owner_id == owner_column,
            ResourceGrant.revoked_at.is_(None),
        )
        .exists()
    )


def readable(model, user_id: UUID) -> ColumnElement[bool]:
    """Rows of ``model`` this user may see: owned, or shared to their household."""
    own = _owner_column(model) == user_id
    if model is SourceItem:
        return or_(own, _active_grant("source_item", SourceItem.id, SourceItem.user_id, user_id))
    if model is DerivedArtifact:
        # Thumbnails and frames follow their source item.
        return or_(own, _active_grant(
            "source_item", DerivedArtifact.source_item_id, DerivedArtifact.user_id, user_id
        ))
    if model is TextMemory:
        return or_(own, _active_grant("text_memory", TextMemory.id, TextMemory.user_id, user_id))
    # ProcessedContext: shared directly, or a single-item description of a
    # shared item. Episodes and summaries spanning several items stay private
    # unless shared themselves.
    single_item = and_(
        ProcessedContext.is_episode.is_(False),
        func.cardinality(ProcessedContext.source_item_ids) == 1,
        _active_grant(
            "source_item", ProcessedContext.source_item_ids[1], ProcessedContext.user_id, user_id
        ),
    )
    return or_(
        own,
        _active_grant("processed_context", ProcessedContext.id, ProcessedContext.user_id, user_id),
        single_item,
    )


def writable(model, user_id: UUID) -> ColumnElement[bool]:
    """Rows of ``model`` this user may change or delete (owner only)."""
    return _owner_column(model) == user_id


def vector_owner_filter(user_id: str | UUID | None) -> str:
    """Normalize the mandatory owner for vector queries; never search unscoped."""
    if user_id is None or str(user_id).strip() in {"", "None"}:
        raise ValueError("Vector search requires an authenticated owner")
    return str(UUID(str(user_id)))
