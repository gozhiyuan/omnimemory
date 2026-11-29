"""Consistent backups, verification, and empty-environment restore (OPS-01).

A backup directory holds:

- ``database.dump``: ``pg_dump`` custom format of the whole database.
- ``objects/<key>``: every object in the originals bucket.
- ``tombstones.jsonl``: every recorded deletion (identifiers only).
- ``manifest.json``: schema versions, counts, and SHA-256 for every file.

Restore only targets an empty database and an empty bucket. Deletions
recorded in newer backups can be re-applied (``reconcile_with``) so restoring
an older backup never resurrects forgotten records. Vector indexes are not
backed up: they are rebuilt from the restored database, which also prevents
stale vectors from resurrecting deleted content.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import quote
from uuid import UUID

from sqlalchemy import delete, func, select, text

from .access import writable
from .changes import record_change
from .db.change_models import MemoryChange
from .db.models import DailySummary, DerivedArtifact, MemoryEdge, ProcessedContext, SourceItem, User
from .db.text_memory_models import TextMemory, TextMemoryRevision
from .db.migrator import run_migrations
from .db.forgetting_models import ImportTombstone
from .forgetting import remember_forgotten

FORMAT_VERSION = 1
CHUNK = 1024 * 1024


class BackupError(RuntimeError):
    pass


@dataclass
class DatabaseTarget:
    host: str
    port: int
    user: str
    password: str
    database: str
    command_prefix: list[str] = field(default_factory=list)

    def _uri(self) -> str:
        return (f"postgresql://{quote(self.user, safe='')}:{quote(self.password, safe='')}"
                f"@{self.host}:{self.port}/{quote(self.database, safe='')}")

    def command(self, tool: str, *args: str) -> tuple[list[str], dict[str, str]]:
        if self.command_prefix:
            # Inside another container the URI carries the credentials.
            return [*self.command_prefix, tool, f"--dbname={self._uri()}", *args], dict(os.environ)
        env = {**os.environ, "PGPASSWORD": self.password}
        return [tool, "-h", self.host, "-p", str(self.port), "-U", self.user, "-d", self.database, *args], env


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_object_path(root: Path, key: str) -> Path:
    path = (root / key).resolve()
    if root.resolve() not in path.parents:
        raise BackupError(f"Refusing unsafe object key {key!r}")
    return path


def require_separate_disk(backup_dir: Path, media_dir: Path, *, allow_same_disk: bool = False) -> None:
    """A backup on the media disk does not survive that disk failing."""
    if allow_same_disk:
        return
    probe = backup_dir
    while not probe.exists():
        probe = probe.parent
    if probe.stat().st_dev == media_dir.stat().st_dev:
        raise BackupError(
            "The backup directory is on the same disk as the media directory; "
            "use a separate disk or pass --allow-same-disk for a test backup"
        )


def _list_objects(store) -> Iterable[dict[str, Any]]:
    paginator = store.client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=store.settings.bucket_originals):
        yield from page.get("Contents", [])


def _object_inventory(store) -> dict[str, tuple[int, str]]:
    return {entry["Key"]: (entry["Size"], entry["ETag"]) for entry in _list_objects(store)}


async def _has_table(session, name: str) -> bool:
    return (await session.execute(text("SELECT to_regclass(:name) IS NOT NULL"), {"name": name})).scalar_one()


async def _counts(factory) -> dict[str, int]:
    async with factory() as session:
        counts = {}
        for name, model in (("source_items", SourceItem), ("text_memories", TextMemory),
                            ("processed_contexts", ProcessedContext)):
            counts[name] = (await session.execute(select(func.count()).select_from(model))).scalar_one()
        return counts


async def _schema_versions(factory) -> list[str]:
    async with factory() as session:
        rows = await session.execute(text("SELECT version FROM schema_migrations ORDER BY version"))
        return [row[0] for row in rows]


async def create_backup(dest_root: Path, database: DatabaseTarget, store, factory, *,
                        run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    dest = Path(dest_root) / f"omnimemory-{stamp}"
    dest.mkdir(mode=0o700, parents=True, exist_ok=False)
    partial = dest / ".incomplete"
    partial.touch()

    inventory = _object_inventory(store)
    dump = dest / "database.dump"
    command, env = database.command("pg_dump", "--format=custom", "--no-owner", "--no-privileges")
    with dump.open("wb") as handle:
        result = run(command, stdout=handle, stderr=subprocess.PIPE, env=env, check=False)
    if result.returncode != 0:
        raise BackupError(f"pg_dump failed: {result.stderr.decode(errors='replace')[:500]}")

    objects_root = dest / "objects"
    objects = []
    for key, (expected_size, _) in inventory.items():
        path = _safe_object_path(objects_root, key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(store.fetch(key))
        size = path.stat().st_size
        if size != expected_size:
            raise BackupError("Stored object size changed during backup")
        objects.append({"key": key, "size": size, "sha256": _sha256(path)})
    if _object_inventory(store) != inventory:
        raise BackupError("Object storage changed during backup. Pause all writers and retry.")

    tombstones = dest / "tombstones.jsonl"
    async with factory() as session:
        with tombstones.open("w") as handle:
            if await _has_table(session, "memory_changes"):
                rows = await session.execute(
                    select(MemoryChange.resource_type, MemoryChange.resource_id, MemoryChange.user_id, MemoryChange.changed_at)
                    .where(MemoryChange.kind == "deleted").order_by(MemoryChange.change_id)
                )
                for resource_type, resource_id, user_id, changed_at in rows:
                    handle.write(json.dumps({
                        "resource_type": resource_type, "resource_id": str(resource_id),
                        "user_id": str(user_id), "deleted_at": changed_at.isoformat(),
                    }) + "\n")
            if await _has_table(session, "import_tombstones"):
                rows = await session.execute(select(ImportTombstone))
                for row in rows.scalars():
                    handle.write(json.dumps({
                        "resource_type": "import_tombstone", "user_id": str(row.user_id),
                        "provider": row.provider, "external_id": row.external_id,
                    }) + "\n")

    counts = await _counts(factory)
    counts["objects"] = len(objects)
    manifest = {
        "format_version": FORMAT_VERSION,
        "created_at": datetime.now(UTC).isoformat(),
        "schema_versions": await _schema_versions(factory),
        "counts": counts,
        "files": {name: _sha256(dest / name) for name in ("database.dump", "tombstones.jsonl")},
        "objects": objects,
        "notes": "Vector indexes are rebuilt after restore, not backed up.",
    }
    (dest / "manifest.json").write_text(json.dumps(manifest, indent=2))
    verify_backup(dest, _creating=True)
    partial.unlink()
    return dest


def verify_backup(backup_dir: Path, *, _creating: bool = False) -> dict[str, Any]:
    backup_dir = Path(backup_dir)
    if not _creating and (backup_dir / ".incomplete").exists():
        raise BackupError("Backup did not finish")
    try:
        manifest = json.loads((backup_dir / "manifest.json").read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise BackupError("Backup manifest is missing or unreadable") from exc
    if manifest.get("format_version") != FORMAT_VERSION:
        raise BackupError("Unsupported backup format")
    for name, digest in manifest["files"].items():
        if _sha256(backup_dir / name) != digest:
            raise BackupError(f"{name} does not match its checksum")
    for entry in manifest["objects"]:
        path = _safe_object_path(backup_dir / "objects", entry["key"])
        if not path.exists() or _sha256(path) != entry["sha256"]:
            raise BackupError(f"Object {entry['key']} is missing or changed")
    return manifest


async def _database_is_empty(factory) -> bool:
    async with factory() as session:
        exists = await session.execute(text(
            "SELECT EXISTS (SELECT 1 FROM information_schema.tables "
            "WHERE table_schema = current_schema() AND table_name = 'source_items')"
        ))
        return not exists.scalar_one()


def _bucket_is_empty(store) -> bool:
    response = store.client.list_objects_v2(Bucket=store.settings.bucket_originals, MaxKeys=1)
    return not response.get("Contents")


def _read_tombstones(paths: Iterable[Path]) -> list[dict[str, str]]:
    seen, result = set(), []
    for path in paths:
        for line in Path(path).read_text().splitlines():
            if line.strip():
                entry = json.loads(line)
                marker = (entry["resource_type"], entry["user_id"], entry.get("resource_id"),
                          entry.get("provider"), entry.get("external_id"))
                if marker not in seen:
                    seen.add(marker)
                    result.append(entry)
    return result


async def _apply_tombstones(factory, store, tombstones: list[dict[str, str]]) -> int:
    applied = 0
    async with factory() as session:
        for entry in tombstones:
            kind = entry["resource_type"]
            owner = UUID(entry["user_id"])
            if kind == "import_tombstone":
                if await session.get(User, owner) is not None:
                    await remember_forgotten(session, owner, entry["provider"], entry["external_id"])
                continue
            resource_id = UUID(entry["resource_id"])
            if kind == "source_item":
                item = await session.get(SourceItem, resource_id)
                if item is None:
                    continue
                if item.user_id != owner:
                    raise BackupError("Deletion record owner does not match the restored item")
                await remember_forgotten(session, owner, item.provider, item.external_id)
                artifacts = (await session.execute(select(DerivedArtifact).where(
                    DerivedArtifact.source_item_id == item.id,
                ))).scalars().all()
                keys = {item.storage_key}
                for artifact in artifacts:
                    keys.add(artifact.storage_key)
                    payload = artifact.payload or {}
                    keys.add(payload.get("storage_key"))
                    for preview in [payload.get("poster"), *(payload.get("frames") or [])]:
                        if isinstance(preview, dict):
                            keys.add(preview.get("storage_key"))
                contexts = (await session.execute(select(ProcessedContext).where(
                    writable(ProcessedContext, owner),
                    ProcessedContext.source_item_ids.contains([item.id]),
                ))).scalars().all()
                await session.execute(delete(MemoryEdge).where(
                    MemoryEdge.user_id == owner, MemoryEdge.source_item_id == item.id,
                ))
                for context in contexts:
                    await _delete_context(session, context)
                    await record_change(session, owner, "processed_context", context.id, "deleted")
                await session.delete(item)
                for key in keys:
                    if key and not key.startswith(("http://", "https://")):
                        store.delete(key)
            elif kind == "text_memory":
                memory = await session.get(TextMemory, resource_id)
                if memory is None or memory.deleted_at is not None:
                    continue
                if memory.user_id != owner:
                    raise BackupError("Deletion record owner does not match the restored memory")
                memory.original_content = memory.content = ""
                memory.provenance, memory.occurred_at = {}, None
                memory.deleted_at = memory.updated_at = datetime.now(UTC)
                memory.revision += 1
                await session.execute(TextMemoryRevision.__table__.update()
                                      .where(TextMemoryRevision.memory_id == resource_id).values(snapshot={}))
            elif kind == "processed_context":
                context = await session.get(ProcessedContext, resource_id)
                if context is None:
                    continue
                if context.user_id != owner:
                    raise BackupError("Deletion record owner does not match the restored context")
                await _delete_context(session, context)
            else:
                continue
            await record_change(session, owner, kind, resource_id, "deleted")
            applied += 1
        await session.commit()
    return applied


async def _delete_context(session, context: ProcessedContext) -> None:
    if context.context_type == "daily_summary":
        summary_date = (context.processor_versions or {}).get("daily_summary_date")
        try:
            day = date.fromisoformat(summary_date) if summary_date else context.event_time_utc.date()
        except (TypeError, ValueError):
            day = context.event_time_utc.date()
        await session.execute(delete(DailySummary).where(
            DailySummary.user_id == context.user_id, DailySummary.summary_date == day,
        ))
    await session.execute(delete(MemoryEdge).where(
        MemoryEdge.user_id == context.user_id, MemoryEdge.source_context_id == context.id,
    ))
    await session.delete(context)


async def restore_backup(backup_dir: Path, database: DatabaseTarget, store, factory, *,
                         reconcile_with: Iterable[Path] = (),
                         run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> dict[str, Any]:
    backup_dir = Path(backup_dir)
    manifest = verify_backup(backup_dir)
    if not await _database_is_empty(factory):
        raise BackupError("Restore target database is not empty")
    if not _bucket_is_empty(store):
        raise BackupError("Restore target bucket is not empty")

    tombstones = _read_tombstones([backup_dir / "tombstones.jsonl", *reconcile_with])
    command, env = database.command("pg_restore", "--no-owner", "--no-privileges", "--single-transaction", "--exit-on-error")
    with (backup_dir / "database.dump").open("rb") as handle:
        result = run(command, stdin=handle, stderr=subprocess.PIPE, env=env, check=False)
    if result.returncode != 0:
        raise BackupError(f"pg_restore failed: {result.stderr.decode(errors='replace')[:500]}")

    await run_migrations(factory.kw["bind"])

    for entry in manifest["objects"]:
        path = _safe_object_path(backup_dir / "objects", entry["key"])
        store.store(entry["key"], path.read_bytes(), "application/octet-stream")

    # Apply this backup's own tombstones too: deleted objects never return.
    reconciled = await _apply_tombstones(factory, store, tombstones)
    counts = await _counts(factory)
    return {
        "restored_objects": len(manifest["objects"]),
        "reconciled_deletions": reconciled,
        "counts": counts,
        "schema_versions": manifest["schema_versions"],
        "reindex_required": True,
    }
