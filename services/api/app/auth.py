"""OIDC and API key authentication helpers for API requests."""

from __future__ import annotations

import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Optional
from uuid import UUID, uuid5, NAMESPACE_URL

import jwt
from jwt import InvalidTokenError, PyJWKClient, PyJWKClientError
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError

from .config import get_settings
from .db.models import ApiKey, DEFAULT_TEST_USER_ID, User, UserIdentity
from .db.session import get_session


# API Key prefix for OmniMemory
API_KEY_PREFIX = "omni_sk_"


bearer_scheme = HTTPBearer(auto_error=False)


@dataclass
class AuthUser:
    id: UUID
    subject: str
    email: Optional[str] = None
    display_name: Optional[str] = None
    claims: Optional[dict[str, Any]] = None
    credential_type: str = "oidc"


def require_scope(user: AuthUser, required_scope: str) -> None:
    """Enforce API-key capabilities without treating model input as identity."""
    if user.credential_type != "api_key" and not (user.claims or {}).get("api_key_id"):
        return
    scopes = set((user.claims or {}).get("scopes") or [])
    aliases = {
        "memory:read": "read", "memory:write": "write",
        "memory:correct": "write", "memory:delete": "write",
        "memory:reprocess": "write", "device:manage": "write",
        "legacy:write": "write",
    }
    if required_scope not in scopes and aliases.get(required_scope) not in scopes:
        raise HTTPException(status_code=403, detail=f"Missing required scope: {required_scope}")


def require_session_user(user: AuthUser) -> None:
    """Delegated API keys cannot mint or manage credentials."""
    if user.credential_type == "api_key" or (user.claims or {}).get("api_key_id"):
        raise HTTPException(status_code=403, detail="API-key management requires an interactive session.")


SESSION = "session"
READ_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

# Every authenticated mutation route declares its capability here; a test
# fails when a route is missing or stale. Unmatched mutations fall back to the
# broad historical `write` scope, so an undeclared route is never more open.
ROUTE_CAPABILITIES: dict[tuple[str, str], str] = {
    # Read-only queries that use POST bodies.
    ("POST", "/memory/search"): "memory:read",
    ("POST", "/memory/items/search"): "memory:read",
    ("POST", "/storage/download-url"): "memory:read",
    ("POST", "/api/openclaw/search"): "memory:read",
    ("POST", "/api/openclaw/search-advanced"): "memory:read",
    # Ingestion.
    ("POST", "/memory/ingest"): "memory:write",
    ("POST", "/upload/ingest"): "memory:write",
    ("POST", "/upload/ingest/batch"): "memory:write",
    ("POST", "/storage/upload-url"): "memory:write",
    ("POST", "/storage/upload-sessions"): "memory:write",
    ("POST", "/storage/upload-sessions/{session_id}/parts"): "memory:write",
    ("POST", "/storage/upload-sessions/{session_id}/complete"): "memory:write",
    # Cancelling an unfinished upload is not deleting a memory.
    ("DELETE", "/storage/upload-sessions/{session_id}"): "memory:write",
    ("POST", "/api/openclaw/ingest"): "memory:write",
    # Human corrections and curation.
    ("PATCH", "/memory/items/{memory_id}"): "memory:correct",
    ("POST", "/memory/people"): "memory:correct",
    ("PATCH", "/memory/people/{person_id}"): "memory:correct",
    ("DELETE", "/memory/people/{person_id}"): "memory:correct",
    ("PATCH", "/timeline/daily-summaries/{context_id}"): "memory:correct",
    ("POST", "/timeline/daily-summaries/{context_id}/voice"): "memory:correct",
    ("PATCH", "/timeline/episodes/{episode_id}"): "memory:correct",
    ("PATCH", "/timeline/items/{item_id}"): "memory:correct",
    ("PATCH", "/timeline/contexts/{context_id}"): "memory:correct",
    ("POST", "/timeline/highlights"): "memory:correct",
    ("DELETE", "/timeline/highlights/{highlight_date}"): "memory:correct",
    # Forgetting.
    ("DELETE", "/memory/items/{memory_id}"): "memory:delete",
    ("DELETE", "/timeline/items/{item_id}"): "memory:delete",
    # Lifting a tombstone re-enables importing forgotten content: owner only.
    ("DELETE", "/memory/forgotten-imports"): SESSION,
    # Regeneration that may spend model budget.
    ("POST", "/timeline/daily-summaries/{context_id}/reset"): "memory:reprocess",
    ("POST", "/settings/weekly-recap"): "memory:reprocess",
    ("POST", "/timeline/items/{item_id}/reprocess"): "memory:reprocess",
    # Devices.
    ("POST", "/devices/pair"): "device:manage",
    # Settings, credentials, and integrations need an interactive session.
    ("PUT", "/settings"): SESSION,
    ("PUT", "/settings/ai-budget"): SESSION,
    ("POST", "/settings/api-keys"): SESSION,
    ("DELETE", "/settings/api-keys/{key_id}"): SESSION,
    ("PUT", "/api/openclaw/prompts/{name}"): SESSION,
    ("DELETE", "/api/openclaw/prompts/{name}"): SESSION,
    ("PATCH", "/api/openclaw/settings"): SESSION,
    ("POST", "/integrations/google/photos/sync"): SESSION,
    ("POST", "/integrations/google/photos/picker-session"): SESSION,
    ("POST", "/integrations/google/photos/disconnect"): SESSION,
    # Household membership and Family sharing: only the person, interactively.
    ("POST", "/households"): SESSION,
    ("POST", "/households/invitations"): SESSION,
    ("POST", "/households/join"): SESSION,
    ("DELETE", "/households/members/{member_id}"): SESSION,
    ("POST", "/memory/grants"): SESSION,
    ("DELETE", "/memory/grants/{grant_id}"): SESSION,
    # Chat and agents write sessions and may call models; no granular scope yet.
    ("POST", "/chat"): "legacy:write",
    ("POST", "/chat/image"): "legacy:write",
    ("POST", "/chat/agents/cartoon"): "legacy:write",
    ("POST", "/chat/agents/insights"): "legacy:write",
    ("POST", "/chat/agents/surprise"): "legacy:write",
    ("POST", "/chat/attachments"): "legacy:write",
    ("POST", "/chat/feedback"): "legacy:write",
    ("POST", "/agent/chat"): "legacy:write",
}


def _template_pattern(template: str) -> re.Pattern[str]:
    parts = re.split(r"(\{[^}]+\})", template)
    return re.compile("^" + "".join("[^/]+" if part.startswith("{") else re.escape(part) for part in parts) + "$")


_TEMPLATE_PATTERNS = [
    (method, _template_pattern(template), capability)
    for (method, template), capability in ROUTE_CAPABILITIES.items()
]


def iter_api_routes(routes, prefix: str = ""):
    """Yield (full template, APIRoute) on any FastAPI version.

    Older FastAPI flattens included routers into ``app.routes`` with full
    paths; newer versions keep nested included-router nodes whose own route
    paths lack the prefix.
    """
    from fastapi.routing import APIRoute

    for route in getattr(routes, "routes", routes):
        if isinstance(route, APIRoute):
            yield prefix + route.path, route
            continue
        nested = getattr(route, "original_router", None)
        if nested is not None:
            context = getattr(route, "include_context", None)
            yield from iter_api_routes(nested.routes, prefix + (getattr(context, "prefix", "") or ""))


_TEMPLATE_CACHE: dict[int, list[tuple[frozenset[str], str, re.Pattern[str]]]] = {}


def route_template(request: Request) -> str | None:
    """The full route template for this request, never a prefix-less fragment."""
    path = request.url.path.rstrip("/") or "/"
    route = request.scope.get("route")
    candidate = getattr(route, "path", None)
    if candidate and _template_pattern(candidate.rstrip("/") or "/").match(path):
        return candidate
    app = request.scope.get("app")
    if app is None:
        return None
    entries = _TEMPLATE_CACHE.get(id(app))
    if entries is None:
        entries = [(frozenset(r.methods or ()), t, _template_pattern(t.rstrip("/") or "/"))
                   for t, r in iter_api_routes(app.routes)]
        _TEMPLATE_CACHE[id(app)] = entries
    for methods, template, pattern in entries:
        if request.method in methods and pattern.match(path):
            return template
    return None


def _mutation_capability(method: str, template: str | None, path: str) -> str:
    if template is not None and (method, template) in ROUTE_CAPABILITIES:
        return ROUTE_CAPABILITIES[(method, template)]
    for declared_method, pattern, capability in _TEMPLATE_PATTERNS:
        if declared_method == method and pattern.match(path):
            return capability
    return "legacy:write"


def _read_requires_session(path: str) -> bool:
    return path.startswith(("/settings/api-keys", "/settings/audit-events")) or (
        path.startswith("/integrations/") and not path.endswith("/status")
    )


def enforce_request_scope(request: Request, user: AuthUser) -> None:
    path = request.url.path.rstrip("/") or "/"
    if request.method in READ_METHODS:
        if _read_requires_session(path):
            require_session_user(user)
            return
        require_scope(user, "memory:read")
        return
    capability = _mutation_capability(request.method, route_template(request), path)
    if capability == SESSION:
        require_session_user(user)
        return
    require_scope(user, capability)


class OIDCVerifier:
    def __init__(
        self,
        jwks_url: str,
        issuer: Optional[str],
        audience: Optional[str],
        algorithms: list[str],
        leeway_seconds: int,
    ) -> None:
        self._jwk_client = PyJWKClient(jwks_url)
        self._issuer = issuer
        self._audience = audience
        self._algorithms = algorithms
        self._leeway_seconds = leeway_seconds

    def decode(self, token: str) -> dict[str, Any]:
        signing_key = self._jwk_client.get_signing_key_from_jwt(token)
        options = {
            "verify_aud": bool(self._audience),
            "verify_iss": bool(self._issuer),
            "require": ["exp", "iss", "sub"],
        }
        return jwt.decode(
            token,
            signing_key.key,
            algorithms=self._algorithms,
            audience=self._audience,
            issuer=self._issuer,
            options=options,
            leeway=self._leeway_seconds,
        )


@lru_cache(maxsize=1)
def get_oidc_verifier() -> OIDCVerifier:
    settings = get_settings()
    jwks_url = settings.oidc_jwks_url
    if not jwks_url:
        raise HTTPException(status_code=503, detail="OIDC JWKS endpoint must be configured.")
    issuer = str(settings.oidc_issuer_url) if settings.oidc_issuer_url else None
    if not issuer or not settings.oidc_audience:
        raise HTTPException(status_code=503, detail="OIDC issuer and audience must be configured.")
    return OIDCVerifier(
        jwks_url=str(jwks_url),
        issuer=issuer,
        audience=settings.oidc_audience,
        algorithms=settings.oidc_algorithms,
        leeway_seconds=settings.oidc_leeway_seconds,
    )


def _subject_to_uuid(subject: str, issuer: Optional[str]) -> UUID:
    namespace = f"omnimemory:oidc:v2:{issuer or ''}\x00{subject}"
    return uuid5(NAMESPACE_URL, namespace)


async def _require_legacy_review(session: AsyncSession, settings: Any) -> None:
    """Refuse new accounts while pre-binding accounts await operator review.

    Before migration 014 accounts were keyed by email or a different subject
    hash. Without this guard an existing user whose token lacks a verified
    email would silently receive a new, empty account after upgrade.
    """
    if getattr(settings, "oidc_legacy_review_complete", False):
        return
    # The seeded development user is not a person's account; its data is
    # transferred by the explicit legacy-claim command instead.
    unbound = select(User.id).where(
        User.id != DEFAULT_TEST_USER_ID,
        ~select(UserIdentity.id).where(UserIdentity.user_id == User.id).exists(),
    ).limit(1)
    if (await session.execute(unbound)).scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=409,
            detail=(
                "Existing accounts have no identity binding yet. An administrator must link them with "
                "`python -m app.scripts.bind_oidc_identity` or set OIDC_LEGACY_REVIEW_COMPLETE=true."
            ),
        )


async def _ensure_oidc_user(session: AsyncSession, payload: dict[str, Any]) -> User:
    """Bind a validated issuer/subject pair; never join accounts by email or UUID sub."""
    issuer, subject = payload.get("iss"), payload.get("sub")
    if not isinstance(issuer, str) or not issuer or not isinstance(subject, str) or not subject:
        raise HTTPException(status_code=401, detail="Token is missing issuer or subject.")
    query = select(UserIdentity).where(UserIdentity.issuer == issuer, UserIdentity.subject == subject)
    identity = (await session.execute(query)).scalar_one_or_none()
    if identity is not None:
        user = await session.get(User, identity.user_id)
        if user is None:
            raise HTTPException(status_code=401, detail="Identity user not found.")
        return user

    settings = get_settings()
    email = payload.get(settings.oidc_email_claim) if settings.oidc_email_claim else None
    # A profile email is display data, never evidence of account ownership.
    email = email if isinstance(email, str) and payload.get("email_verified") is True else None
    if email:
        existing = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
        if existing is not None:
            concurrent = (await session.execute(query)).scalar_one_or_none()
            if concurrent is not None:
                bound = await session.get(User, concurrent.user_id)
                if bound is not None:
                    return bound
            raise HTTPException(status_code=409, detail="Existing account requires an administrator-reviewed identity binding.")
    user_id = _subject_to_uuid(subject, issuer)
    if await session.get(User, user_id) is not None:
        concurrent = (await session.execute(query)).scalar_one_or_none()
        if concurrent is not None:
            bound = await session.get(User, concurrent.user_id)
            if bound is not None:
                return bound
        raise HTTPException(status_code=409, detail="Existing account requires an administrator-reviewed identity binding.")
    await _require_legacy_review(session, settings)
    name = payload.get(settings.oidc_name_claim) or payload.get("preferred_username")
    user = User(id=user_id, email=email, display_name=name if isinstance(name, str) else None)
    session.add(user)
    try:
        await session.flush()
        session.add(UserIdentity(user_id=user_id, issuer=issuer, subject=subject))
        await session.commit()
    except IntegrityError:
        await session.rollback()
        identity = (await session.execute(query)).scalar_one_or_none()
        if identity is not None:
            existing = await session.get(User, identity.user_id)
            if existing is not None:
                return existing
        raise HTTPException(status_code=409, detail="Identity registration conflict; administrator review is required.")
    return user


def generate_api_key() -> tuple[str, str]:
    """Generate a new API key and its hash.

    Returns:
        tuple: (full_key, key_hash) where full_key is shown to user once
    """
    key_suffix = secrets.token_urlsafe(32)
    full_key = f"{API_KEY_PREFIX}{key_suffix}"
    key_hash = hashlib.sha256(full_key.encode()).hexdigest()
    return full_key, key_hash


def hash_api_key(key: str) -> str:
    """Hash an API key for storage/lookup."""
    return hashlib.sha256(key.encode()).hexdigest()


def get_api_key_prefix(key: str) -> str:
    """Get the display prefix for an API key (e.g., 'omni_sk_a3f8...')."""
    if key.startswith(API_KEY_PREFIX):
        suffix_start = len(API_KEY_PREFIX)
        return key[:suffix_start + 4] + "..."
    return key[:12] + "..."


async def _validate_api_key(
    token: str,
    session: AsyncSession,
) -> AuthUser:
    """Validate an API key and return the associated user."""
    key_hash = hash_api_key(token)

    result = await session.execute(
        select(ApiKey).where(
            ApiKey.key_hash == key_hash,
            ApiKey.revoked_at.is_(None),
        )
    )
    api_key = result.scalar_one_or_none()

    if api_key is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid API key.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Check expiration
    if api_key.expires_at and api_key.expires_at < datetime.now(timezone.utc):
        raise HTTPException(
            status_code=401,
            detail="API key has expired.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Update last_used_at (fire and forget, don't block the request)
    await session.execute(
        update(ApiKey)
        .where(ApiKey.id == api_key.id)
        .values(last_used_at=datetime.now(timezone.utc))
    )
    await session.commit()

    # Get user
    user = await session.get(User, api_key.user_id)
    if user is None:
        raise HTTPException(
            status_code=401,
            detail="API key user not found.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return AuthUser(
        id=user.id,
        subject=f"api_key:{api_key.id}",
        email=user.email,
        display_name=user.display_name,
        claims={"api_key_id": str(api_key.id), "scopes": api_key.scopes},
        credential_type="api_key",
    )


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    session: AsyncSession = Depends(get_session),
    request: Request = None,
) -> AuthUser:
    user = await _resolve_current_user(credentials, session)
    if request is not None:
        request.state.audit_actor = user
    return user


async def _resolve_current_user(
    credentials: HTTPAuthorizationCredentials | None,
    session: AsyncSession,
) -> AuthUser:
    settings = get_settings()
    if not settings.auth_enabled:
        if not settings.allow_insecure_dev_auth:
            raise HTTPException(status_code=503, detail="Authentication is disabled without explicit development opt-in. Set AUTH_ENABLED=true, or for local-only development set both AUTH_ENABLED=false and ALLOW_INSECURE_DEV_AUTH=true.")
        return AuthUser(id=DEFAULT_TEST_USER_ID, subject="local", credential_type="local")

    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=401,
            detail="Missing authentication credentials.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = credentials.credentials

    # Check if this is an API key (starts with omni_sk_)
    if token.startswith(API_KEY_PREFIX):
        return await _validate_api_key(token, session)

    # Otherwise, validate as OIDC JWT token
    try:
        payload = get_oidc_verifier().decode(token)
    except (InvalidTokenError, PyJWKClientError) as exc:
        raise HTTPException(
            status_code=401,
            detail="Invalid authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    user = await _ensure_oidc_user(session, payload)
    return AuthUser(
        id=user.id, subject=payload["sub"], email=user.email,
        display_name=user.display_name, claims=payload,
    )


async def get_current_user_id(request: Request, user: AuthUser = Depends(get_current_user)) -> UUID:
    request.state.audit_actor = user  # before the scope check, so denials are audited too
    enforce_request_scope(request, user)
    return user.id
