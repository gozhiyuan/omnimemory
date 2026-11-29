"""Claim legacy development-user data for one identity-bound person (MIG-01).

    python -m app.scripts.claim_legacy_data --to <user-uuid>            # dry run
    python -m app.scripts.claim_legacy_data --to <user-uuid> --apply

Back up first (`omni home backup`). The target must already have a login
binding (see app.scripts.bind_oidc_identity). Claimed data stays private.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from uuid import UUID

from sqlalchemy.ext.asyncio import async_sessionmaker

from ..db.models import DEFAULT_TEST_USER_ID
from ..db.session import build_async_engine
from ..legacy_claim import ClaimError, claim


async def _run(args) -> dict:
    engine = build_async_engine()
    try:
        return await claim(async_sessionmaker(engine, expire_on_commit=False), args.from_user, args.to, apply=args.apply)
    finally:
        await engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--from", dest="from_user", type=UUID, default=DEFAULT_TEST_USER_ID)
    parser.add_argument("--to", type=UUID, required=True)
    parser.add_argument("--apply", action="store_true", help="Perform the claim (default is a dry run)")
    args = parser.parse_args()
    try:
        print(json.dumps(asyncio.run(_run(args)), indent=2))
    except ClaimError as exc:
        print(f"Claim refused: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
