# Resumable uploads

Large phone media (videos, Live Photo pairs, long recordings) can upload in
parts and resume after a dropped connection. This needs S3-compatible
storage (RustFS, MinIO, AWS S3); Supabase storage returns HTTP 501.

## Flow

1. `POST /storage/upload-sessions` with `idempotency_key`, `filename`,
   `content_type`, and `size_bytes`. Repeating the same key and file returns the
   same session; reusing the key for a different file returns 409. The response
   gives `part_size` (at least 8 MiB) and `total_parts`.
2. `POST /storage/upload-sessions/{id}/parts` with up to 100 `part_numbers`
   returns presigned URLs (valid one hour). `PUT` each part's bytes and keep its
   `ETag`.
3. After an interruption, `GET /storage/upload-sessions/{id}` lists the parts the
   store already holds. Request URLs only for the missing parts.
4. `POST /storage/upload-sessions/{id}/complete` with the parts (or an empty list
   to use the store's own part list). The server checks every part is present
   and the assembled size matches `size_bytes`, then returns `storage_key`.
   Repeating completion returns the same key.
5. `POST /upload/ingest` with that `storage_key`. Retrying ingest for an object
   that is already ingested returns the original `item_id` with
   `status: "duplicate"` and creates no second item or job.

`DELETE /storage/upload-sessions/{id}` cancels and discards uploaded parts.
Sessions expire after 24 hours. The hourly `uploads.cleanup_sessions` task
aborts expired multipart uploads so partial parts do not accumulate.

All session routes require `memory:write`. Sessions are visible only to their
owner.

## Browser validation

The web client uses upload sessions for large files. Browser tests cover
resumption after simulated interruptions. Real iPhone and Android network
switching and backgrounding remain open in the
[household walkthrough](release/v0.2.0/VALIDATION.md#one-day-household-walkthrough).
