"""Review or apply an explicit identity binding for a preserved legacy user.

Run locally as the database administrator after verifying the identity in the
trusted OIDC provider. The default is a dry run; no application route exposes it.
"""

from __future__ import annotations

import argparse
import asyncio
from uuid import UUID

from sqlalchemy import select

from ..db.models import User, UserIdentity
from ..db.session import isolated_session


async def bind_identity(user_id: UUID, issuer: str, subject: str, apply: bool) -> str:
    if not issuer.startswith("https://") and not issuer.startswith("http://localhost"):
        raise ValueError("Use the exact trusted HTTPS issuer (localhost is allowed for development).")
    if not subject.strip():
        raise ValueError("Subject must not be empty.")
    async with isolated_session() as session:
        user = await session.get(User, user_id, with_for_update=True)
        if user is None:
            raise ValueError("The target legacy user does not exist.")
        existing = (await session.execute(select(UserIdentity).where(
            UserIdentity.issuer == issuer, UserIdentity.subject == subject,
        ))).scalar_one_or_none()
        if existing is not None:
            if existing.user_id != user_id:
                raise ValueError("This identity is already bound to a different user; no changes made.")
            return "The identity is already bound to this user; no changes made."
        if not apply:
            return f"Dry run: would bind the reviewed issuer/subject to user {user_id}. Re-run with --apply after verifying ownership."
        session.add(UserIdentity(user_id=user_id, issuer=issuer, subject=subject))
        await session.commit()
        return f"Bound the reviewed identity to user {user_id}; existing memories and API keys were preserved."


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user-id", required=True, type=UUID)
    parser.add_argument("--issuer", required=True)
    parser.add_argument("--subject", required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    print(asyncio.run(bind_identity(args.user_id, args.issuer, args.subject, args.apply)))


if __name__ == "__main__":
    main()
