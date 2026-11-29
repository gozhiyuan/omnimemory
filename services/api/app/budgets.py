"""Monthly AI budgets (AI-02, ING-05).

Each person may set ``settings.ai.monthly_budget_usd``; ``AI_MONTHLY_BUDGET_USD``
is the default (unset means unlimited). Spend is the sum of recorded
``ai_usage_events.cost_usd`` in the current UTC month. Over budget, the
pipeline still archives the original and runs cheap steps (metadata, previews,
hashing) but skips paid analysis and marks the item ``paused``. A daily task
re-queues paused items once the person is back under budget. Providers are
never switched silently and originals are never deleted.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .access import writable
from .config import get_settings
from .db.models import AiUsageEvent, SourceItem
from .user_settings import fetch_user_settings


@dataclass(frozen=True)
class BudgetStatus:
    budget_usd: float | None
    spent_usd: float
    month_start: datetime

    @property
    def exceeded(self) -> bool:
        return self.budget_usd is not None and self.spent_usd >= self.budget_usd


def _month_start(now: datetime | None = None) -> datetime:
    now = now or datetime.now(UTC)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


async def budget_status(session: AsyncSession, user_id: UUID) -> BudgetStatus:
    preferences = await fetch_user_settings(session, user_id)
    configured = ((preferences or {}).get("ai") or {}).get("monthly_budget_usd")
    if configured is None:
        configured = getattr(get_settings(), "ai_monthly_budget_usd", None)
    start = _month_start()
    spent = (await session.execute(
        select(func.coalesce(func.sum(AiUsageEvent.cost_usd), 0.0))
        .where(AiUsageEvent.user_id == user_id, AiUsageEvent.created_at >= start)
    )).scalar_one()
    return BudgetStatus(budget_usd=float(configured) if configured is not None else None,
                        spent_usd=float(spent or 0.0), month_start=start)


async def month_breakdown(session: AsyncSession, user_id: UUID, start: datetime) -> list[dict]:
    """This month's recorded AI spend per step and model, most expensive first."""
    rows = (await session.execute(
        select(AiUsageEvent.step_name, AiUsageEvent.model, func.count(),
               func.coalesce(func.sum(AiUsageEvent.cost_usd), 0.0))
        .where(AiUsageEvent.user_id == user_id, AiUsageEvent.created_at >= start)
        .group_by(AiUsageEvent.step_name, AiUsageEvent.model)
    )).all()
    breakdown = [{"step": step, "model": model, "events": int(count), "cost_usd": round(float(cost or 0.0), 6)}
                 for step, model, count, cost in rows]
    return sorted(breakdown, key=lambda row: (-row["cost_usd"], row["step"], row["model"]))


async def set_monthly_budget(session: AsyncSession, user_id: UUID, budget_usd: float | None) -> None:
    """Change only settings.ai.monthly_budget_usd, keeping every other setting."""
    from sqlalchemy.dialects.postgresql import insert

    from .db.models import UserSettings

    await session.execute(insert(UserSettings).values(user_id=user_id, settings={})
                          .on_conflict_do_nothing(index_elements=[UserSettings.user_id]))
    record = (await session.execute(
        select(UserSettings).where(UserSettings.user_id == user_id).with_for_update()
    )).scalar_one()
    settings = dict(record.settings or {})
    settings["ai"] = {**(settings.get("ai") or {}), "monthly_budget_usd": budget_usd}
    record.settings = settings
    record.updated_at = datetime.now(UTC)
    await session.commit()


async def resume_paused(session: AsyncSession, limit: int = 500) -> int:
    """Re-queue paused items for people who are back under budget."""
    from .jobs import dispatch_jobs, enqueue_item_job

    owners = (await session.execute(
        select(SourceItem.user_id).where(SourceItem.processing_status == "paused").distinct()
    )).scalars().all()
    queued = []
    for owner in owners:
        if (await budget_status(session, owner)).exceeded:
            continue
        items = (await session.execute(
            select(SourceItem).where(writable(SourceItem, owner), SourceItem.processing_status == "paused")
            .order_by(SourceItem.created_at).limit(limit)
        )).scalars().all()
        for item in items:
            item.processing_status = "pending"
            job = await enqueue_item_job(session, owner, item.id, {
                "item_id": str(item.id), "storage_key": item.storage_key, "item_type": item.item_type,
                "user_id": str(owner), "content_type": item.content_type,
                "original_filename": item.original_filename,
            })
            queued.append(job.id)
    await session.commit()
    if queued:
        await dispatch_jobs(session, queued)
    return len(queued)
