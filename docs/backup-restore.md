# Backup and restore

Backups run in the operator-only `backup` service of `compose.home.yml`, which
uses the API image with PostgreSQL 15 client tools.

```bash
omni home backup                 # write a verified backup to OMNI_BACKUP_DIRECTORY
omni home verify /backups/omnimemory-<stamp>
omni home restore /backups/omnimemory-<stamp> \
  --reconcile-with /backups/omnimemory-<newer>/tombstones.jsonl
omni home doctor                 # disk, services, gateway, auth, backup freshness
omni home upgrade                # preflight, backup, rebuild, migrate, restart
```

## What a backup contains

| File | Contents |
|---|---|
| `database.dump` | `pg_dump` custom format of the whole database |
| `objects/<key>` | every object in the originals bucket |
| `tombstones.jsonl` | every recorded deletion (identifiers and times only) |
| `manifest.json` | schema versions, counts, SHA-256 of every file and object |

A backup is written to a new directory and marked incomplete until the
manifest is written and verified. `omni home doctor` reports an incomplete or
older-than-26-hours backup as unhealthy.

`OMNI_BACKUP_DIRECTORY` must be on a different disk from
`OMNI_MEDIA_DIRECTORY`. The command refuses a same-disk backup unless
`--allow-same-disk` is passed for testing. A NAS or second external disk both
work; copying backups off-site is recommended and left to the operator.

## Restore

Restore only targets an **empty** environment: a database without the schema
and an empty bucket. It never merges into live data. Steps:

1. Verify every checksum.
2. `pg_restore` the database.
3. Upload every object.
4. Re-apply deletions from this backup and from any `--reconcile-with`
   tombstone files from newer backups. Restoring an older backup therefore
   does not bring back records that were forgotten later. Deleted media
   objects are removed again and the deletion is recorded in the change log.
5. Rebuild the vector index from the restored database. Vector indexes are
   never backed up, so stale vectors cannot resurrect deleted content.

## Not yet verified

The commands are tested against real PostgreSQL 15 and RustFS in isolated
databases and buckets. A full home restore rehearsal on the actual Mac, and
behaviour when the external SSD disappears during a backup, have not been
exercised. Scheduling (launchd or cron calling `omni home backup`) is left to
the operator.
