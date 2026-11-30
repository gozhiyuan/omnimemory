# OmniMemory v0.2.0 release notes (draft)

OmniMemory is the household memory layer. It ingests media and selected text, preserves their source evidence, and lets the browser and authorized assistants retrieve memories. The assistant composes journal entries and writes to the chosen text app through its own connection.

[Architecture diagram](../../../README.md#architecture) · [Step-by-step Mac mini setup](../../mac-mini-setup.md)

## Home deployment

The v0.2.0 release targets Apple Silicon macOS with Docker Desktop and
Compose v2. A Mac mini is recommended for continuous use. Other compatible
Apple Silicon Macs can use the same setup. Media uses local RustFS on the
internal disk or an optional external SSD. Use private Tailscale Serve for
Android and iPhone browser access away from home. The Mac needs to stay
awake, online, and running the stack for remote access and processing.

Docker Compose passed runtime checks on Linux x86_64 as a compatibility
path. The [real Mac and phone checks](VALIDATION.md) are still pending.
Cloudflare Tunnel and Access, R2 or other external S3 storage, and
Cloudflare Workers hosting are outside the v0.2.0 deployment scope.

[Home runtime reference](../../home-runtime.md)

The setup walkthrough uses local Codex with an OmniMemory API key and a
private Notion test page. The [assistant recipes](../../recipes/assistant-recipes.md)
also cover Claude Code and Obsidian. Hosted
ChatGPT access is a separate milestone. The home profile disables both
OpenClaw API routes and automatic file sync. [Legacy compatibility](../../../legacy/README.md)

## Breaking changes

- **Authentication is on by default.** Local-only development needs both
  `AUTH_ENABLED=false` and `ALLOW_INSECURE_DEV_AUTH=true`.
- **Accounts are bound to issuer and subject, not email.** Existing accounts
  must be bound with `app.scripts.bind_oidc_identity` before new sign-ups are
  allowed (`OIDC_LEGACY_REVIEW_COMPLETE`). Data made without authentication
  is moved with `app.scripts.claim_legacy_data`. `migrate_user_id` is retired.
- **Chat and the agent default to `gemini-3.8-flash`.** Google stops serving
  the previous defaults, `gemini-2.5-flash` and `gemini-2.5-pro`, on
  2026-12-01 and bills them at their replacements' rates. Set `chat.model` or
  `agent.prompt_model` to keep another model. Temperatures are no longer sent
  to Gemini 3.5 Flash-Lite, 3.6 and later models, which ignore them and will
  reject them in later releases. Photo, video and audio analysis stays on
  `gemini-2.5-flash-lite`.
- **Agent images default to `gemini-3.1-flash-lite-image`.** Google shuts down
  `gemini-2.5-flash-image` on 2027-03-15. The new default costs about $0.034
  per image (1K only). Set `agent.image_model: gemini-3-pro-image` for higher
  quality. Image output is now priced in the AI budget ($30 per 1M image
  tokens) instead of being reported as unpriced.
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

Photos, videos and recordings from before the upgrade are added to the change
feed (`created`, and `processed` once analyzed), after any existing entries, so
an assistant reading `/memory/changes` or `get_changes` from cursor 0 sees the
whole archive. Cursors already handed out keep their meaning.

## New

Households and revocable sharing; durable processing jobs; resumable
uploads; backups with deletion-safe restore; corrections that survive
reprocessing; export; audit log; AI budgets; embedding profiles and OpenAI
embeddings; day evidence bundles; people aliases; Family and Processing pages.

See `docs/` for each feature, and `docs/release/v0.2.0/VALIDATION.md` for
what still needs real-device verification.
