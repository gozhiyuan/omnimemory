"""Record authenticated writes after they complete (SEC-09).

Authentication stores the principal on ``request.state.audit_actor``. This
middleware then writes one row per non-read request: method and route
template, path identifiers, credential, and status code. Request bodies and
memory content are never stored. An audit failure is logged, never raised.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from loguru import logger
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from .db.audit_models import AuditEvent
from .db.session import get_sessionmaker

READ_METHODS = {"GET", "HEAD", "OPTIONS"}


def _session_factory(app: FastAPI):
    """Audit rows use their own session, never the request's transaction."""
    return getattr(app.state, "audit_session_factory", None) or get_sessionmaker()


class AuditMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        if request.method in READ_METHODS:
            return response
        actor = getattr(request.state, "audit_actor", None)
        if actor is None:
            return response
        route = request.scope.get("route")
        template = getattr(route, "path", None) or request.url.path
        params: dict[str, Any] = {k: str(v) for k, v in (request.scope.get("path_params") or {}).items()}
        claims = actor.claims or {}
        event = AuditEvent(
            actor_user_id=actor.id,
            credential_type=actor.credential_type if not claims.get("api_key_id") else "api_key",
            api_key_id=str(claims["api_key_id"]) if claims.get("api_key_id") else None,
            action=f"{request.method} {template}"[:255],
            target=params,
            status_code=response.status_code,
        )
        try:
            async with _session_factory(request.app)() as session:
                session.add(event)
                await session.commit()
        except Exception as exc:  # never let auditing break a request
            logger.warning("Audit write failed for {}: {}", event.action, exc)
        return response
