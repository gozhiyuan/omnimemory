"""Redacted inventory of an instance before upgrades or restores (REL-01).

Records what exists, never what it says: schema versions, row counts per
table, object totals, vector collection sizes, and configuration switches.
Secrets are reported only as "set" or "unset"; no memory content, names, or
emails are included. Keep the output with the backup taken alongside it.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Callable

from sqlalchemy import text

SWITCHES = ("auth_enabled", "allow_insecure_dev_auth", "storage_provider", "embedding_provider", "embedding_model",
            "embedding_dimension", "qdrant_collection", "text_capture_enabled", "mcp_enabled", "api_version")
SECRETS = ("postgres_password", "gemini_api_key", "openai_api_key", "s3_secret_access_key", "device_token_secret",
           "google_photos_client_secret", "supabase_service_role_key")


async def collect(factory, settings: Any, *, objects: Callable[[], dict[str, int]],
                  collections: Callable[[], dict[str, int]]) -> dict[str, Any]:
    async with factory() as session:
        versions = [row[0] for row in await session.execute(text("SELECT version FROM schema_migrations ORDER BY version"))]
        names = [row[0] for row in await session.execute(text(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema() "
            "AND table_type = 'BASE TABLE' ORDER BY table_name"))]
        tables = {}
        for name in names:
            tables[name] = (await session.execute(text(f'SELECT count(*) FROM "{name}"'))).scalar_one()
    configuration = {key: getattr(settings, key, None) for key in SWITCHES}
    configuration.update({key: ("set" if getattr(settings, key, None) else "unset") for key in SECRETS})
    return {
        "taken_at": datetime.now(UTC).isoformat(),
        "schema_versions": versions,
        "tables": tables,
        "objects": objects(),
        "vector_collections": collections(),
        "configuration": configuration,
    }
