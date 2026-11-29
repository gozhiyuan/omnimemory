"""Real Qdrant: a viewer's search never returns another owner's unshared points."""

import os
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from app import vectorstore
from app.config import get_settings
from qdrant_client import QdrantClient

QDRANT_URL = os.getenv("OMNIMEMORY_TEST_QDRANT_URL")
pytestmark = pytest.mark.skipif(not QDRANT_URL, reason="A disposable Qdrant is required")


def _context(owner, words):
    return SimpleNamespace(id=uuid4(), user_id=owner, vector_text=words, context_type="activity_context",
                           is_episode=False, title=words, summary=words, keywords=[], entities=[],
                           event_time_utc=datetime(2026, 11, 1, tzinfo=UTC), source_item_ids=[])


def test_shared_ids_widen_scope_only_to_those_points(monkeypatch):
    client = QdrantClient(url=QDRANT_URL)
    collection = f"scope-{uuid4().hex[:10]}"
    settings = get_settings().model_copy(update={
        "qdrant_collection": collection, "embedding_provider": "none", "embedding_dimension": 8,
    })
    monkeypatch.setattr(vectorstore, "get_settings", lambda: settings)
    monkeypatch.setattr(vectorstore, "get_qdrant_client", lambda: client)
    alice, bob = uuid4(), uuid4()
    mine, shared, private = _context(alice, "lake"), _context(bob, "lake trip"), _context(bob, "lake secret")
    try:
        vectorstore.upsert_context_embeddings([mine])
        vectorstore.upsert_context_embeddings([shared, private])
        # No date or type filter: the case that previously produced no filter at all.
        hits = vectorstore.search_contexts("lake", limit=10, user_id=str(alice), shared_context_ids=[str(shared.id)])
        assert {h["context_id"] for h in hits} == {str(mine.id), str(shared.id)}
        own_only = vectorstore.search_contexts("lake", limit=10, user_id=str(alice))
        assert {h["context_id"] for h in own_only} == {str(mine.id)}
    finally:
        if client.collection_exists(collection):
            client.delete_collection(collection)
