"""REL-01: a redacted inventory of a running instance (real PostgreSQL)."""

import json
import os
from types import SimpleNamespace
from uuid import uuid4

import pytest
from app import inventory
from app.db.migrator import run_migrations
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

DATABASE_URL = os.getenv("OMNIMEMORY_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="OMNIMEMORY_TEST_DATABASE_URL is not configured")


async def test_inventory_counts_without_secrets_or_content(monkeypatch):
    schema = f"test_inventory_{uuid4().hex}"
    admin = create_async_engine(DATABASE_URL, poolclass=NullPool)
    async with admin.begin() as connection:
        await connection.execute(text('CREATE EXTENSION IF NOT EXISTS "pgcrypto" WITH SCHEMA public'))
        await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool,
                                 connect_args={"server_settings": {"search_path": f"{schema},public"}})
    try:
        await run_migrations(engine)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        settings = SimpleNamespace(
            auth_enabled=True, allow_insecure_dev_auth=False, storage_provider="s3", embedding_provider="gemini",
            embedding_model="gemini-embedding-001", embedding_dimension=3072, qdrant_collection="lifelog-items-v2",
            postgres_password="super-secret", gemini_api_key="AIza-secret", text_capture_enabled=False,
            mcp_enabled=False, api_version="0.1.0",
        )
        report = await inventory.collect(factory, settings, objects=lambda: {"count": 3, "bytes": 42},
                                         collections=lambda: {"lifelog-items-v2": 7})
        dumped = json.dumps(report)
        assert "super-secret" not in dumped and "AIza-secret" not in dumped
        assert report["schema_versions"][0] == "001" and report["schema_versions"][-1] >= "020"
        assert report["tables"]["users"] >= 1 and "source_items" in report["tables"]
        assert report["objects"] == {"count": 3, "bytes": 42}
        assert report["vector_collections"] == {"lifelog-items-v2": 7}
        assert report["configuration"]["auth_enabled"] is True
        assert report["configuration"]["gemini_api_key"] == "set"
    finally:
        await engine.dispose()
        async with admin.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        await admin.dispose()
