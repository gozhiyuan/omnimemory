"""RET-01: embedding profiles, side-by-side index builds, cutover, rollback, deletion.

Needs OMNIMEMORY_TEST_DATABASE_URL and OMNIMEMORY_TEST_QDRANT_URL (a disposable
Qdrant). Collections use a random base name per test.
"""

import json
import os
from datetime import UTC, datetime
from uuid import uuid4

import httpx
import pytest
from app import embedding_profiles as profiles
from app import vectorstore
from app.config import get_settings
from app.db.models import Base, ProcessedContext, SourceItem, User
from qdrant_client import QdrantClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

DATABASE_URL = os.getenv("OMNIMEMORY_TEST_DATABASE_URL")
QDRANT_URL = os.getenv("OMNIMEMORY_TEST_QDRANT_URL")
NOON = datetime(2026, 11, 1, 20, tzinfo=UTC)


def test_existing_gemini_index_keeps_its_collection_name():
    legacy = profiles.EmbeddingProfile("gemini", "gemini-embedding-001", 3072)
    assert legacy.collection("lifelog-items-v2") == "lifelog-items-v2"
    other = profiles.EmbeddingProfile("openai", "text-embedding-3-small", 1536)
    assert other.collection("lifelog-items-v2") == "lifelog-items-v2--openai-text-embedding-3-small-1536"


def test_openai_embeddings_request_and_response(monkeypatch):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        data = [{"index": i, "embedding": [0.1 * (i + 1)] * 4} for i in range(len(seen["body"]["input"]))]
        return httpx.Response(200, json={"data": data, "usage": {"prompt_tokens": 3, "total_tokens": 3}})

    monkeypatch.setattr(vectorstore, "_openai_http_client", lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    settings = get_settings().model_copy(update={"openai_api_key": "sk-test", "embedding_batch_size": 8})
    monkeypatch.setattr(vectorstore, "get_settings", lambda: settings)
    vectors = vectorstore.embed_texts(["a", "b"], profile=profiles.EmbeddingProfile("openai", "text-embedding-3-small", 4))
    assert vectors == [[0.1] * 4, [0.2] * 4]
    assert seen["auth"] == "Bearer sk-test"
    assert seen["body"] == {"model": "text-embedding-3-small", "input": ["a", "b"], "dimensions": 4}


@pytest.mark.skipif(not (DATABASE_URL and QDRANT_URL), reason="Disposable PostgreSQL and Qdrant are required")
async def test_build_cutover_rollback_and_deletion_across_profiles(monkeypatch):
    schema = f"test_profiles_{uuid4().hex}"
    admin = create_async_engine(DATABASE_URL, poolclass=NullPool)
    async with admin.begin() as connection:
        await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool,
                                 connect_args={"server_settings": {"search_path": schema}})
    client = QdrantClient(url=QDRANT_URL)
    base = f"t{uuid4().hex[:10]}"
    old_profile = profiles.EmbeddingProfile("none", "deterministic", 16)
    new_profile = profiles.EmbeddingProfile("none", "deterministic", 8)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        owner = uuid4()
        contexts = []
        async with factory() as session:
            session.add(User(id=owner))
            await session.flush()
            for n in range(3):
                item = SourceItem(id=uuid4(), user_id=owner, storage_key=f"k/{n}", item_type="photo")
                session.add(item)
                await session.flush()
                context = ProcessedContext(id=uuid4(), user_id=owner, context_type="activity_context",
                                           title=f"Walk {n}", summary=f"walk number {n}", source_item_ids=[item.id],
                                           is_episode=False, vector_text=f"walk number {n}",
                                           processor_versions={}, event_time_utc=NOON)
                session.add(context)
                contexts.append(context)
            await session.commit()

        def use(profile):
            settings = get_settings().model_copy(update={
                "qdrant_collection": base, "embedding_provider": profile.provider,
                "embedding_model": profile.model, "embedding_dimension": profile.dimension,
            })
            monkeypatch.setattr(vectorstore, "get_settings", lambda: settings)
            monkeypatch.setattr(profiles, "get_settings", lambda: settings)

        monkeypatch.setattr(vectorstore, "get_qdrant_client", lambda: client)
        use(old_profile)
        vectorstore.upsert_context_embeddings(contexts)

        # Build the new index side by side while the old one keeps serving.
        report = await profiles.build_index(factory, new_profile, batch_size=2)
        assert report == {"collection": new_profile.collection(base), "indexed": 3}
        status = await profiles.index_status(factory, new_profile)
        assert status["indexed"] == status["contexts"] == 3
        assert len(vectorstore.search_contexts("walk number 1", limit=5, user_id=str(owner))) == 3

        use(new_profile)  # cutover: the query encoder now matches the new collection
        hits = vectorstore.search_contexts("walk number 1", limit=1, user_id=str(owner))
        assert hits[0]["context_id"] == str(contexts[1].id)

        vectorstore.delete_context_embeddings([str(contexts[0].id)])
        use(old_profile)  # rollback must not resurrect the deletion
        remaining = {h["context_id"] for h in vectorstore.search_contexts("walk", limit=5, user_id=str(owner))}
        assert str(contexts[0].id) not in remaining and len(remaining) == 2
    finally:
        for name in (old_profile.collection(base), new_profile.collection(base)):
            if client.collection_exists(name):
                client.delete_collection(name)
        await engine.dispose()
        async with admin.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        await admin.dispose()
