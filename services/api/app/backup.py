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
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import quote
from uuid import UUID

from sqlalchemy import delete, func, select, text

from .access import writable
from .changes import record_change
from .db.change_models import MemoryChange
from .db.models import DerivedArtifact, ProcessedContext, SourceItem
from .db.text_memory_models import TextMemory, TextMemoryRevision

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
    dest.mkdir(parents=True, exist_ok=False)
    partial = dest / ".incomplete"
    partial.touch()

    dump = dest / "database.dump"
    command, env = database.command("pg_dump", "--format=custom", "--no-owner", "--no-privileges")
    with dump.open("wb") as handle:
        result = run(command, stdout=handle, stderr=subprocess.PIPE, env=env, check=False)
    if result.returncode != 0:
        raise BackupError(f"pg_dump failed: {result.stderr.decode(errors='replace')[:500]}")

    objects_root = dest / "objects"
    objects = []
    for entry in _list_objects(store):
        key = entry["Key"]
        path = _safe_object_path(objects_root, key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(store.fetch(key))
        objects.append({"key": key, "size": path.stat().st_size, "sha256": _sha256(path)})

    tombstones = dest / "tombstones.jsonl"
    async with factory() as session:
        rows = await session.execute(
            select(MemoryChange.resource_type, MemoryChange.resource_id, MemoryChange.user_id, MemoryChange.changed_at)
            .where(MemoryChange.kind == "deleted").order_by(MemoryChange.change_id)
        )
        with tombstones.open("w") as handle:
            for resource_type, resource_id, user_id, changed_at in rows:
                handle.write(json.dumps({
                    "resource_type": resource_type, "resource_id": str(resource_id),
                    "user_id": str(user_id), "deleted_at": changed_at.isoformat(),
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
    partial.unlink()
    verify_backup(dest)
    return dest


def verify_backup(backup_dir: Path) -> dict[str, Any]:
    backup_dir = Path(backup_dir)
    if (backup_dir / ".incomplete").exists():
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
                marker = (entry["resource_type"], entry["resource_id"])
                if marker not in seen:
                    seen.add(marker)
                    result.append(entry)
    return result


async def _apply_tombstones(factory, store, tombstones: list[dict[str, str]]) -> int:
    applied = 0
    async with factory() as session:
        for entry in tombstones:
            resource_id = UUID(entry["resource_id"])
            kind = entry["resource_type"]
            if kind == "source_item":
                item = await session.get(SourceItem, resource_id)
                if item is None:
                    continue
                keys = [item.storage_key]
                artifacts = await session.execute(select(DerivedArtifact.storage_key).where(
                    DerivedArtifact.source_item_id == item.id, DerivedArtifact.storage_key.is_not(None)))
                keys += [key for key in artifacts.scalars().all() if key]
                await session.execute(delete(ProcessedContext).where(
                    writable(ProcessedContext, item.user_id),
                    ProcessedContext.source_item_ids == [item.id]))
                await session.delete(item)
                for key in keys:
                    if key and not key.startswith(("http://", "https://")):
                        store.delete(key)
            elif kind == "text_memory":
                memory = await session.get(TextMemory, resource_id)
                if memory is None or memory.deleted_at is not None:
                    continue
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
                await session.delete(context)
            else:
                continue
            await record_change(session, UUID(entry["user_id"]), kind, resource_id, "deleted")
            applied += 1
        await session.commit()
    return applied


async def restore_backup(backup_dir: Path, database: DatabaseTarget, store, factory, *,
                         reconcile_with: Iterable[Path] = (),
                         run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> dict[str, Any]:
    backup_dir = Path(backup_dir)
    manifest = verify_backup(backup_dir)
    if not await _database_is_empty(factory):
        raise BackupError("Restore target database is not empty")
    if not _bucket_is_empty(store):
        raise BackupError("Restore target bucket is not empty")

    command, env = database.command("pg_restore", "--no-owner", "--no-privileges", "--exit-on-error")
    with (backup_dir / "database.dump").open("rb") as handle:
        result = run(command, stdin=handle, stderr=subprocess.PIPE, env=env, check=False)
    if result.returncode != 0:
        raise BackupError(f"pg_restore failed: {result.stderr.decode(errors='replace')[:500]}")

    for entry in manifest["objects"]:
        path = _safe_object_path(backup_dir / "objects", entry["key"])
        store.store(entry["key"], path.read_bytes(), "application/octet-stream")

    # Apply this backup's own tombstones too: deleted objects never return.
    reconciled = await _apply_tombstones(
        factory, store, _read_tombstones([backup_dir / "tombstones.jsonl", *reconcile_with])
    )
    counts = await _counts(factory)
    return {
        "restored_objects": len(manifest["objects"]),
        "reconciled_deletions": reconciled,
        "counts": counts,
        "schema_versions": manifest["schema_versions"],
        "reindex_required": True,
    }
