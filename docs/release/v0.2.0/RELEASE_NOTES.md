# OmniMemory v0.2.0 release notes (draft)

OmniMemory becomes a private household memory service: phones and devices
add media and selected text, and assistants read evidence through a scoped
API and MCP.

## Breaking changes

- **Authentication is on by default.** Local-only development needs both
  `AUTH_ENABLED=false` and `ALLOW_INSECURE_DEV_AUTH=true`.
- **Accounts are bound to issuer and subject, not email.** Existing accounts
  must be bound with `app.scripts.bind_oidc_identity` before new sign-ups are
  allowed (`OIDC_LEGACY_REVIEW_COMPLETE`). Data made without authentication
  is moved with `app.scripts.claim_legacy_data`. `migrate_user_id` is retired.
- **API keys default to `memory:read`.** Granular scopes replace broad
  `write` for new keys; old `write` keys keep working.
- **Uploads only accept media and plain documents**, and ingest checks the
  format against the item type (415 otherwise).
- **Device pairing refuses the default `DEVICE_TOKEN_SECRET`.**
- `/memory/changes` entries gain `resource_type`/`resource_id`.

## Upgrade

1. Take an inventory and a verified backup.
2. Pull, then `omni home upgrade` (preflight, backup, build, migrate, restart).
3. Bind existing accounts, claim legacy data, then set
   `OIDC_LEGACY_REVIEW_COMPLETE=true`.
4. Rebuild vectors if you change embedding profiles
   (`app.scripts.embedding_index`).

## New

Households and revocable sharing; durable processing jobs; resumable
uploads; backups with deletion-safe restore; corrections that survive
reprocessing; export; audit log; AI budgets; embedding profiles and OpenAI
embeddings; day evidence bundles; people aliases; Family and Processing pages.

See `docs/` for each feature, and `docs/release/v0.2.0/VALIDATION.md` for
what still needs real-device verification.
