"""Operator backup commands. Run in the home `backup` service:

    docker compose -f compose.home.yml --profile ops run --rm backup create --offline
    docker compose -f compose.home.yml --profile ops run --rm backup verify /backups/<dir>
    docker compose -f compose.home.yml --profile ops run --rm backup restore /backups/<dir> \
        [--reconcile-with /backups/<newer>/tombstones.jsonl ...]

Restore requires an empty database and bucket (a fresh environment). After a
restore, rebuild vectors with `python -m app.scripts.reindex_context_embeddings`.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from sqlalchemy.ext.asyncio import async_sessionmaker

from ..backup import BackupError, DatabaseTarget, create_backup, require_separate_disk, restore_backup, verify_backup
from ..config import get_settings
from ..db.session import build_async_engine
from ..storage import get_storage_provider


def _target() -> DatabaseTarget:
    settings = get_settings()
    return DatabaseTarget(
        host=settings.postgres_host, port=settings.postgres_port, user=settings.postgres_user,
        password=settings.postgres_password, database=settings.postgres_db,
    )


async def _run(args: argparse.Namespace) -> dict:
    engine = build_async_engine()
    factory = async_sessionmaker(engine, expire_on_commit=False)
    store = get_storage_provider()
    try:
        if args.command == "create":
            if not args.offline:
                raise BackupError("Stop all database and bucket writers, then pass --offline. The home CLI pauses managed writers.")
            if args.media_dir:
                require_separate_disk(Path(args.dest), Path(args.media_dir), allow_same_disk=args.allow_same_disk)
            path = await create_backup(Path(args.dest), _target(), store, factory)
            return {"backup": str(path), "manifest": verify_backup(path)["counts"]}
        if args.command == "verify":
            return {"verified": str(args.path), "counts": verify_backup(Path(args.path))["counts"]}
        return await restore_backup(
            Path(args.path), _target(), store, factory,
            reconcile_with=[Path(p) for p in args.reconcile_with],
        )
    finally:
        await engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create", help="Write a new verified backup")
    create.add_argument("--offline", action="store_true", help="Confirm all database and bucket writers are paused")
    create.add_argument("--dest", default="/backups")
    create.add_argument("--media-dir", default=None, help="Media mount, to refuse same-disk backups")
    create.add_argument("--allow-same-disk", action="store_true")
    verify = sub.add_parser("verify", help="Check a backup's checksums")
    verify.add_argument("path")
    restore = sub.add_parser("restore", help="Restore into an empty environment")
    restore.add_argument("path")
    restore.add_argument("--reconcile-with", action="append", default=[],
                         help="tombstones.jsonl from a newer backup; may repeat")
    args = parser.parse_args()
    try:
        print(json.dumps(asyncio.run(_run(args)), indent=2, default=str))
    except BackupError as exc:
        print(f"Backup error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
