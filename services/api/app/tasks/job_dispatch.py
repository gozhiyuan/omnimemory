"""Beat-driven outbox dispatcher and stale-job recovery."""

from __future__ import annotations

import asyncio
from typing import Any

from .. import jobs
from ..celery_app import celery_app
from ..db.session import isolated_session


async def _dispatch() -> dict[str, Any]:
    async with isolated_session() as session:
        recovered = await jobs.recover_stale(session)
        sent = await jobs.dispatch_pending(session)
    return {"recovered": recovered, "dispatched": sent}


@celery_app.task(name="jobs.dispatch")
def dispatch_jobs() -> dict[str, Any]:
    return asyncio.run(_dispatch())
