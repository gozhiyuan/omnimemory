"""Embedding profiles and side-by-side index migration (RET-01).

A profile is (provider, model, dimension). Each profile has its own Qdrant
collection, derived from the configured base name, so the query encoder always
matches the collection it searches. The original Gemini 3072-d profile keeps
the base collection name, so existing installs need no migration.

Migrating: ``build`` a new profile's collection while the active one keeps
serving, compare ``status``, then switch EMBEDDING_PROVIDER/MODEL/DIMENSION
and restart (cutover). Switching back is the rollback; the old collection is
kept. Deletions remove points from every profile's collection.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select

from .config import get_settings
from .db.models import ProcessedContext

LEGACY = ("gemini", "gemini-embedding-001", 3072)


@dataclass(frozen=True)
class EmbeddingProfile:
    provider: str
    model: str
    dimension: int

    def collection(self, base: str) -> str:
        if (self.provider, self.model, self.dimension) == LEGACY:
            return base
        slug = re.sub(r"[^a-z0-9]+", "-", self.model.lower()).strip("-")
        return f"{base}--{self.provider}-{slug}-{self.dimension}"


def active_profile(settings: Any | None = None) -> EmbeddingProfile:
    settings = settings or get_settings()
    return EmbeddingProfile(settings.embedding_provider, settings.embedding_model, settings.embedding_dimension)


def profile_collections(client, base: str) -> list[str]:
    """Every collection belonging to this deployment (all profiles)."""
    names = [c.name for c in client.get_collections().collections]
    return [name for name in names if name == base or name.startswith(f"{base}--")]


async def build_index(factory, profile: EmbeddingProfile, *, batch_size: int = 200) -> dict[str, Any]:
    """Embed every context into the profile's collection (idempotent; reruns catch up)."""
    from . import vectorstore

    settings = get_settings()
    collection = profile.collection(settings.qdrant_collection)
    indexed = 0
    last_id = None
    while True:
        async with factory() as session:
            statement = select(ProcessedContext).order_by(ProcessedContext.id).limit(batch_size)
            if last_id is not None:
                statement = statement.where(ProcessedContext.id > last_id)
            batch = list((await session.execute(statement)).scalars().all())
        if not batch:
            break
        vectorstore.upsert_context_embeddings(batch, profile=profile)
        indexed += len(batch)
        last_id = batch[-1].id
    return {"collection": collection, "indexed": indexed}


async def index_status(factory, profile: EmbeddingProfile) -> dict[str, Any]:
    from . import vectorstore

    settings = get_settings()
    collection = profile.collection(settings.qdrant_collection)
    client = vectorstore.get_qdrant_client()
    indexed = client.count(collection, exact=True).count if client.collection_exists(collection) else 0
    async with factory() as session:
        contexts = (await session.execute(select(func.count()).select_from(ProcessedContext))).scalar_one()
    return {"collection": collection, "indexed": indexed, "contexts": contexts,
            "active": profile == active_profile(settings)}
