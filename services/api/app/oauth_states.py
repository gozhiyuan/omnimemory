"""Per-user OAuth state in Postgres, with PKCE (ING-04).

The previous in-process store lost state on restart or with several API
workers, so callbacks failed. State is single-use, expires after 15 minutes,
is stored only as a hash, and carries the PKCE verifier for the token
exchange.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import AsyncSession

from .db.oauth_models import OAuthState

STATE_TTL = timedelta(minutes=15)


@dataclass(frozen=True)
class ConsumedState:
    user_id: UUID
    code_verifier: str


def _hash(state: str) -> str:
    return hashlib.sha256(state.encode()).hexdigest()


def code_challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


async def create(session: AsyncSession, user_id: UUID, provider: str) -> tuple[str, str]:
    """Return (state, S256 code challenge) for a new authorization request."""
    now = datetime.now(UTC)
    await session.execute(delete(OAuthState).where(OAuthState.expires_at < now - timedelta(days=1)))
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)[:96]
    session.add(OAuthState(state_hash=_hash(state), user_id=user_id, provider=provider,
                           code_verifier=verifier, expires_at=now + STATE_TTL))
    await session.commit()
    return state, code_challenge(verifier)


async def consume(session: AsyncSession, state: str, provider: str) -> ConsumedState | None:
    """Atomically mark the state used; None if unknown, used, expired, or another provider's."""
    now = datetime.now(UTC)
    result = await session.execute(
        update(OAuthState)
        .where(OAuthState.state_hash == _hash(state), OAuthState.provider == provider,
               OAuthState.used_at.is_(None), OAuthState.expires_at > now)
        .values(used_at=now)
        .returning(OAuthState.user_id, OAuthState.code_verifier)
    )
    row = result.first()
    await session.commit()
    return ConsumedState(user_id=row[0], code_verifier=row[1]) if row else None
