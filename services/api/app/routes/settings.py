"""User settings and API key management endpoints."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import case, func, literal, select
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import generate_api_key, get_api_key_prefix, get_current_user_id, API_KEY_PREFIX
from ..db.audit_models import AuditEvent
from ..db.models import ApiKey, UserSettings


from ..access import owned
from ..auth import AuthUser, get_current_user, require_session_user
from ..budgets import budget_status, month_breakdown, set_monthly_budget
from ..db.models import ApiKey, SourceItem, UserSettings
from ..db.session import get_session
from ..recaps import resolve_week_window
from ..tasks.recaps import weekly_recap_for_user
from ..user_settings import fetch_user_settings
from ..config import get_settings


router = APIRouter()


class SettingsResponse(BaseModel):
    settings: dict[str, Any]
    updated_at: Optional[datetime] = None


class SettingsUpdateRequest(BaseModel):
    settings: dict[str, Any]


class WeeklyRecapRequest(BaseModel):
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    force: bool = False


class WeeklyRecapResponse(BaseModel):
    task_id: str
    start_date: date
    end_date: date
    status: str = "queued"


@router.get("/settings", response_model=SettingsResponse)
async def get_user_settings(
    user_id: UUID = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> SettingsResponse:
    settings = get_settings()
    result = await session.execute(
        select(UserSettings).where(UserSettings.user_id == user_id)
    )
    record = result.scalar_one_or_none()
    if not record:
        default_openclaw = {
            "openclaw": {
                "syncMemory": bool(settings.openclaw_sync_memory),
                "workspace": settings.openclaw_workspace,
            }
        }
        return SettingsResponse(settings=default_openclaw, updated_at=None)
    stored = record.settings or {}
    openclaw = stored.get("openclaw")
    if not isinstance(openclaw, dict):
        openclaw = {}
    if "syncMemory" not in openclaw:
        openclaw = {**openclaw, "syncMemory": bool(settings.openclaw_sync_memory)}
    if "workspace" not in openclaw:
        openclaw = {**openclaw, "workspace": settings.openclaw_workspace}
    if openclaw:
        stored = {**stored, "openclaw": openclaw}
    return SettingsResponse(settings=stored, updated_at=record.updated_at)


@router.put("/settings", response_model=SettingsResponse)
async def update_user_settings(
    payload: SettingsUpdateRequest,
    user_id: UUID = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> SettingsResponse:
    now = datetime.now(timezone.utc)
    table = UserSettings.__table__
    # Read the current AI settings in the upsert itself. A stale full-form save
    # must never replace a budget written by the dedicated endpoint.
    settings_payload = {key: value for key, value in payload.settings.items() if key != "ai"}
    preserved_ai = case(
        (table.c.settings.has_key("ai"), func.jsonb_build_object("ai", table.c.settings["ai"])),
        else_=literal({}, type_=JSONB),
    )
    stmt = insert(table).values(
        {
            table.c.user_id: user_id,
            table.c.settings: settings_payload,
            table.c.updated_at: now,
        }
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=[table.c.user_id],
        set_={
            table.c.settings: stmt.excluded.settings.op("||")(preserved_ai),
            table.c.updated_at: now,
        },
    ).returning(table.c.settings)
    saved = (await session.execute(stmt)).scalar_one()
    await session.commit()
    return SettingsResponse(settings=saved, updated_at=now)


@router.post("/settings/weekly-recap", response_model=WeeklyRecapResponse)
async def trigger_weekly_recap(
    payload: WeeklyRecapRequest,
    user_id: UUID = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> WeeklyRecapResponse:
    settings_payload = await fetch_user_settings(session, user_id)
    notifications = settings_payload.get("notifications") if isinstance(settings_payload, dict) else {}
    weekly_enabled = bool(notifications.get("weeklySummary")) if isinstance(notifications, dict) else False
    if not payload.force and not weekly_enabled:
        raise HTTPException(status_code=400, detail="Weekly recap is disabled in settings.")

    preferences = settings_payload.get("preferences") if isinstance(settings_payload, dict) else {}
    tz_name = preferences.get("timezone") if isinstance(preferences, dict) else None
    window = resolve_week_window(
        tz_name=tz_name,
        start_date=payload.start_date,
        end_date=payload.end_date,
    )
    task = weekly_recap_for_user.delay(
        str(user_id),
        start_date=window.start_date.isoformat(),
        end_date=window.end_date.isoformat(),
        tz_name=window.timezone,
    )
    return WeeklyRecapResponse(
        task_id=task.id,
        start_date=window.start_date,
        end_date=window.end_date,
    )


# ---------------------------------------------------------------------------
# API Key Management
# ---------------------------------------------------------------------------


class ApiKeyCreateRequest(BaseModel):
    """Request to create a new API key."""

    name: str
    scopes: Optional[list[str]] = None  # Default: read-only
    expires_in_days: Optional[int] = None  # None = never expires


class ApiKeyCreateResponse(BaseModel):
    """Response after creating an API key. Full key shown only once."""

    id: str
    name: str
    key: str  # Full key - shown only once!
    key_prefix: str
    scopes: list[str]
    created_at: datetime
    expires_at: Optional[datetime]


class ApiKeyInfo(BaseModel):
    """API key info (without the full key)."""

    id: str
    name: str
    key_prefix: str
    scopes: list[str]
    created_at: datetime
    last_used_at: Optional[datetime]
    expires_at: Optional[datetime]


class ApiKeyListResponse(BaseModel):
    """List of API keys."""

    keys: list[ApiKeyInfo]


@router.post("/settings/api-keys", response_model=ApiKeyCreateResponse)
async def create_api_key(
    payload: ApiKeyCreateRequest,
    user_id: UUID = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> ApiKeyCreateResponse:
    """Create a new API key for external integrations.

    The full key is returned only once in this response.
    Store it securely - it cannot be retrieved again.
    """
    # Validate name
    if not payload.name or len(payload.name) > 255:
        raise HTTPException(status_code=400, detail="Name is required and must be 255 characters or less.")

    # Generate key
    full_key, key_hash = generate_api_key()
    key_prefix = get_api_key_prefix(full_key)

    # Calculate expiration
    expires_at = None
    if payload.expires_in_days:
        from datetime import timedelta

        expires_at = datetime.now(timezone.utc) + timedelta(days=payload.expires_in_days)

    # Default scopes
    scopes = payload.scopes if payload.scopes is not None else ["memory:read"]
    allowed_scopes = {
        "read", "write", "memory:read", "memory:write", "memory:correct",
        "memory:delete", "memory:reprocess", "device:manage",
    }
    if not scopes or any(scope not in allowed_scopes for scope in scopes):
        raise HTTPException(status_code=422, detail="Scopes must be a nonempty list of supported read/write capabilities.")

    now = datetime.now(timezone.utc)
    api_key = ApiKey(
        user_id=user_id,
        key_hash=key_hash,
        key_prefix=key_prefix,
        name=payload.name,
        scopes=scopes,
        created_at=now,
        expires_at=expires_at,
    )
    session.add(api_key)
    await session.commit()
    await session.refresh(api_key)

    return ApiKeyCreateResponse(
        id=str(api_key.id),
        name=api_key.name,
        key=full_key,  # Only time the full key is returned!
        key_prefix=key_prefix,
        scopes=scopes,
        created_at=api_key.created_at,
        expires_at=api_key.expires_at,
    )


@router.get("/settings/api-keys", response_model=ApiKeyListResponse)
async def list_api_keys(
    user_id: UUID = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> ApiKeyListResponse:
    """List all API keys for the current user (without revealing the full keys)."""
    result = await session.execute(
        select(ApiKey)
        .where(ApiKey.user_id == user_id, ApiKey.revoked_at.is_(None))
        .order_by(ApiKey.created_at.desc())
    )
    keys = result.scalars().all()

    return ApiKeyListResponse(
        keys=[
            ApiKeyInfo(
                id=str(key.id),
                name=key.name,
                key_prefix=key.key_prefix,
                scopes=key.scopes or [],
                created_at=key.created_at,
                last_used_at=key.last_used_at,
                expires_at=key.expires_at,
            )
            for key in keys
        ]
    )


@router.delete("/settings/api-keys/{key_id}")
async def revoke_api_key(
    key_id: str,
    user_id: UUID = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Revoke (delete) an API key."""
    try:
        key_uuid = UUID(key_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid key ID.")

    result = await session.execute(
        select(ApiKey).where(
            ApiKey.id == key_uuid,
            ApiKey.user_id == user_id,
            ApiKey.revoked_at.is_(None),
        )
    )
    api_key = result.scalar_one_or_none()

    if api_key is None:
        raise HTTPException(status_code=404, detail="API key not found.")

    api_key.revoked_at = datetime.now(timezone.utc)
    await session.commit()

    return {"success": True, "message": "API key revoked."}


class AuditEventOut(BaseModel):
    action: str
    target: dict
    status_code: int
    credential_type: str
    api_key_id: Optional[str] = None
    created_at: datetime


class AuditEventsResponse(BaseModel):
    events: list[AuditEventOut]


@router.get("/settings/audit-events", response_model=AuditEventsResponse)
async def list_audit_events(
    limit: int = 100,
    user_id: UUID = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> AuditEventsResponse:
    """The caller's own audited writes, newest first (interactive session only)."""
    rows = await session.execute(
        select(AuditEvent).where(AuditEvent.actor_user_id == user_id)
        .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc()).limit(max(1, min(limit, 500)))
    )
    return AuditEventsResponse(events=[
        AuditEventOut(action=e.action, target=e.target, status_code=e.status_code,
                      credential_type=e.credential_type, api_key_id=e.api_key_id, created_at=e.created_at)
        for e in rows.scalars().all()
    ])


class AiBudgetStep(BaseModel):
    step: str
    model: str
    events: int
    cost_usd: float


class AiBudgetResponse(BaseModel):
    month_start: datetime
    budget_usd: Optional[float]
    spent_usd: float
    paused: bool
    paused_items: int
    by_step: list[AiBudgetStep] = []


class AiBudgetUpdate(BaseModel):
    # null removes this person's budget (the server default, if any, applies).
    budget_usd: Optional[float] = Field(..., ge=0, le=100_000)


async def _ai_budget(session: AsyncSession, user_id: UUID) -> AiBudgetResponse:
    status = await budget_status(session, user_id)
    paused_items = (await session.execute(
        select(func.count()).select_from(SourceItem)
        .where(owned(SourceItem, user_id), SourceItem.processing_status == "paused")
    )).scalar_one()
    return AiBudgetResponse(month_start=status.month_start, budget_usd=status.budget_usd,
                            spent_usd=round(status.spent_usd, 6), paused=status.exceeded,
                            paused_items=paused_items,
                            by_step=await month_breakdown(session, user_id, status.month_start))


@router.get("/settings/ai-budget", response_model=AiBudgetResponse)
async def get_ai_budget(
    user_id: UUID = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> AiBudgetResponse:
    return await _ai_budget(session, user_id)


@router.put("/settings/ai-budget", response_model=AiBudgetResponse)
async def update_ai_budget(
    payload: AiBudgetUpdate,
    user: AuthUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AiBudgetResponse:
    require_session_user(user)
    await set_monthly_budget(session, user.id, payload.budget_usd)
    return await _ai_budget(session, user.id)
