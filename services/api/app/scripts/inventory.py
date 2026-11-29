"""Print a redacted inventory of this instance as JSON (REL-01).

    docker compose -f compose.home.yml run --rm --entrypoint /app/.venv/bin/python api -m app.scripts.inventory
"""

from __future__ import annotations

import asyncio
import json

from sqlalchemy.ext.asyncio import async_sessionmaker

from ..config import get_settings
from ..db.session import build_async_engine
from ..inventory import collect
from ..storage import get_storage_provider
from ..vectorstore import get_qdrant_client


def _objects() -> dict[str, int]:
    store = get_storage_provider()
    if not hasattr(store, "client"):
        return {"count": -1, "bytes": -1}
    count = size = 0
    for page in store.client.get_paginator("list_objects_v2").paginate(Bucket=store.settings.bucket_originals):
        for entry in page.get("Contents", []):
            count += 1
            size += int(entry.get("Size", 0))
    return {"count": count, "bytes": size}


def _collections() -> dict[str, int]:
    base = get_settings().qdrant_collection
    client = get_qdrant_client()
    names = [c.name for c in client.get_collections().collections if c.name == base or c.name.startswith(f"{base}--")]
    return {name: client.count(name, exact=True).count for name in names}


async def _run() -> dict:
    engine = build_async_engine()
    try:
        return await collect(async_sessionmaker(engine), get_settings(), objects=_objects, collections=_collections)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    print(json.dumps(asyncio.run(_run()), indent=2))
