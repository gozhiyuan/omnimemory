# Durable processing jobs

Postgres, not Redis, decides whether processing work exists.

## Lifecycle

`queued` → `dispatched` → `running` → `succeeded`, or back to `queued` with
exponential backoff (30 s doubling, capped at 1 h) until `max_attempts`
(default 5), then `failed`.

- Every ingest path (browser single/batch, devices, OpenClaw, Google Photos,
  backfill, reprocess) creates the job **in the same transaction** as the source
  item. A committed upload therefore always has its processing recorded.
- After commit the API tries to send the job immediately. If the broker is
  down, the job stays `queued`.
- The `jobs.dispatch` beat task (every 30 s) sends ready queued jobs, re-sends
  `dispatched` jobs older than 30 minutes (lost message), and re-queues
  abandoned `running` jobs whose heartbeat is older than 30 minutes. It marks
  stale jobs that have used all their attempts as `failed`.
- Each completed pipeline step is recorded in `checkpoint.completed_steps` and
  refreshes the heartbeat. Each step holds the current attempt's lease while
  writing results. A worker that loses its lease stops processing that attempt.
- Workers acknowledge messages late. A redelivered job that already finished,
  or is claimed by another worker, is skipped.
- At most one active job exists per item.

## Paid stages

Re-running a job does not repeat paid model calls whose inputs are unchanged:
OCR, VLM, media chunk analysis (including transcription), geocoding, and
embeddings reuse stored artifacts keyed by input fingerprint.
An interrupted call can be billed again if its artifact was never committed.

## API

- `GET /memory/jobs?status=&source_item_id=` lists the owner's jobs with
  attempts, completed steps, and the last error.
- `POST /timeline/items/{item_id}/reprocess` (requires `memory:reprocess`)
  queues a new job, or returns the active one.

## Limits

Checkpoints are recorded for visibility and recovery. A retried job still runs
every step, because later steps need in-memory results from earlier ones.
Paid-call reuse comes from the artifact store rather than from skipping steps.
