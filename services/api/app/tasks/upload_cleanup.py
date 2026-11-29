"""Abort expired resumable uploads so partial parts do not accumulate."""

from __future__ import annotations

import asyncio

from .. import upload_sessions
from ..celery_app import celery_app
from ..db.session import isolated_session


async def _cleanup() -> dict[str, int]:
    async with isolated_session() as session:
        return {"expired": await upload_sessions.abort_expired(session)}


@celery_app.task(name="uploads.cleanup_sessions")
def cleanup_upload_sessions() -> dict[str, int]:
    return asyncio.run(_cleanup())
