"""Build and inspect embedding indexes for a profile (RET-01).

    python -m app.scripts.embedding_index status
    python -m app.scripts.embedding_index build --provider openai --model text-embedding-3-small --dimension 1536
    python -m app.scripts.embedding_index status --provider openai --model text-embedding-3-small --dimension 1536

Cutover: when status shows indexed == contexts, set EMBEDDING_PROVIDER,
EMBEDDING_MODEL, and EMBEDDING_DIMENSION to the new profile and restart the
API and worker. Rollback: restore the previous values and restart. Old
collections are kept; rerun build after a rollback to catch up new contexts.
"""

from __future__ import annotations

import argparse
import asyncio
import json

from sqlalchemy.ext.asyncio import async_sessionmaker

from ..db.session import build_async_engine
from ..embedding_profiles import EmbeddingProfile, active_profile, build_index, index_status


def _profile(args) -> EmbeddingProfile:
    if args.provider:
        return EmbeddingProfile(args.provider, args.model, args.dimension)
    return active_profile()


async def _run(args) -> dict:
    engine = build_async_engine()
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        profile = _profile(args)
        if args.command == "build":
            return await build_index(factory, profile, batch_size=args.batch_size)
        return await index_status(factory, profile)
    finally:
        await engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["build", "status"])
    parser.add_argument("--provider", choices=["gemini", "openai", "none"])
    parser.add_argument("--model")
    parser.add_argument("--dimension", type=int)
    parser.add_argument("--batch-size", type=int, default=200)
    args = parser.parse_args()
    if args.provider and not (args.model and args.dimension):
        parser.error("--model and --dimension are required with --provider")
    print(json.dumps(asyncio.run(_run(args)), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
