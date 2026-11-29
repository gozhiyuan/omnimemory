"""Daily: resume analysis for items paused by AI budget once allowed."""

from __future__ import annotations

import asyncio

from .. import budgets
from ..celery_app import celery_app
from ..db.session import isolated_session


async def _resume() -> dict[str, int]:
    async with isolated_session() as session:
        return {"resumed": await budgets.resume_paused(session)}


@celery_app.task(name="budgets.resume_paused")
def resume_paused_items() -> dict[str, int]:
    return asyncio.run(_resume())
