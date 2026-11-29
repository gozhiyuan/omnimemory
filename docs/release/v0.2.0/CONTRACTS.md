# v0.2.0 Implementation Contracts

**Revision:** 2026-11-28, first-batch integration checkpoint.
**Scope:** Shared invariants for the first implementation batch. The complete target remains [PLAN.md](PLAN.md). Endpoint schemas in implemented OpenAPI/tool definitions are authoritative; this file must be updated when those contracts change.

## Identity and credentials

- The authenticated server-side principal owns created resources. Client-supplied owner IDs do not establish identity or change ownership.
- OIDC identity is the validated issuer/subject pair. Do not silently link a new identity to an existing account by an unverified email address or a UUID-shaped subject.
- Authentication is enabled by default. Shared local development identity requires an explicit insecure-development opt-in and must not be represented as multi-user isolation.
- `auth.require_scope(user, required_scope)` is the shared synchronous scope check. Root owns its implementation and compatibility aliases for existing read/write API keys.
- New API keys default to read access. Granular capabilities are `memory:read`, `memory:write` for ingestion/upload, `memory:correct` for corrections, `memory:delete` for deletion, `memory:reprocess` for reruns, and `device:manage` for device administration. Possessing `memory:write` alone does not grant correction, deletion, reprocessing, or device management.
- Historical `read`/`write` scopes remain compatibility aliases; the old `write` scope remains broad. Preserve that distinction in migration guidance and prefer newly issued granular credentials for least-privilege assistant use.
- Read-only credentials cannot use ingest/correction/deletion/reprocessing or mint more powerful credentials. Scope errors are server-side failures, not prompt conventions.
- Independent routes that already validate device credentials must keep their device authentication boundary; browser authentication changes must not create a bypass.

## Object access

- New browser upload keys are owner-scoped under `users/{user_id}/uploads/` and registered in an `UploadObject` ownership ledger. A matching namespace alone is not proof that the user was issued the object.
- Filename/prefix inputs cannot select a different owner, escape a namespace, or act as an arbitrary URL/file path.
- Signing a download requires a database-backed ownership decision for a registered upload, original, derived artifact, or chat attachment. Unknown and unauthorized objects have indistinguishable denial behavior.
- Existing owned legacy keys remain readable through their database ownership records. Do not rewrite/delete legacy data to fix authorization.
- Single and batch ingestion validate storage references before creating source items or dispatching tasks; batch errors are reported per item.
- Storage ownership checks are not completion of Family sharing. Full household grants must later enter the same access policy.

## Access policy

- `app/access.py` is the single policy for shareable memory models (`SourceItem`, `ProcessedContext`, `DerivedArtifact`, `TextMemory`). Viewer queries filter with `readable(model, user_id)`; owner mutations with `writable(model, user_id)`. `readable()` adds active household grants (migration 019) for members while both owner and viewer belong to the household; `writable()` stays owner-only; `owned()` serves personal views such as dashboard counts. Grants are created and revoked only by the owner in an interactive session. See [Family sharing](../../family-sharing.md). A test fails when a viewer path filters these models directly. Background tasks, pipeline steps, and admin scripts act as the owner and are exempt.
- Personal records (settings, API keys, chat sessions, usage, upload reservations) are never shared and keep direct owner filters.
- Vector queries must name an owner; `vector_owner_filter()` refuses unscoped searches.
- Every authenticated mutation route declares its capability in `auth.ROUTE_CAPABILITIES`, keyed by method and route template. A test fails on undeclared or stale entries. Undeclared mutations fall back to the broad historical `write` scope.

## Selected text capture

- Capture is a bounded memory operation, not a conversation listener, all-chat sync, or a Notion writer.
- The initial batch is **private-only**. Reject Family visibility until grants are implemented; do not silently downgrade a Family request to private.
- Root owns the capability settings `text_capture_enabled` (default false) and `text_capture_max_chars` (initial agreed default 20,000), auth integration, route registration, and MCP/web adapters. The domain owner owns the published request/response schema.
- Integrated domain routes are `POST /memory/ingest`, `GET /memory/items/{id}`, `POST /memory/items/search`, `GET /memory/changes`, `PATCH /memory/items/{id}`, and `DELETE /memory/items/{id}`. Local checks are recorded in STATUS; publication/CI/client status remains a separate claim.
- Preserve content form, author role, originating app, optional source references, original event time/uncertainty, server capture time, and derived lineage. Assistant paraphrases are never user quotes; storing a statement is not independent verification of its truth.
- Event time, when supplied, must be timezone-aware. Unknown time is allowed and must not be silently replaced by capture time as a claimed event fact.
- No source URL is fetched as a side effect of capture.
- Enforce user-scoped idempotency transactionally in Postgres. Repeating a key/payload returns the same result; different payload with the same key returns conflict. Cross-user equality is not exposed.
- A successful durable save has a stable ID/revision and an accurate processing/searchability state. The first text slice stores private text in dedicated tables and is immediately searchable through SQL, so `ready` describes SQL retrieval; no embedding or Qdrant indexing is performed by text capture.
- Every lookup, search, change feed, correction, export, and deletion must enforce owner visibility. `/memory/changes` serves the unified `memory_changes` log (migration 018): text memories, source items, and processed contexts, with `resource_type`/`resource_id` and kinds `created`, `corrected`, `processed`, `deleted`. Rows carry identifiers only, never bodies. `memory_id` remains as a deprecated alias for text entries. Writers append through `app.changes.record_change()` immediately before commit; it takes the owner row lock so cursors never skip uncommitted earlier changes. Generic export remains full-release work.
- Text correction routes require `memory:correct`; deletion requires `memory:delete`. Ingest-only `memory:write` credentials cannot invoke either. Corrections preserve provenance/revision semantics. Tombstones prevent normal retry/reimport from resurrecting deleted content and do not retain forgotten body text.
- Dedicated text-domain tables are acceptable for the bounded first slice when they preserve source/assertion semantics and do not create an authoritative contact/journal/chat product. Document integration gaps with media timeline and unified retrieval.

## MCP

- MCP is a thin adapter to authorized domain operations, not a second persistence or permissions layer.
- Default tools are read-only. P1 text `ingest_memory` requires both `text_capture_enabled` and the independent `mcp_text_capture_enabled` switch plus `memory:write`. The minimal MCP save tool does not expose correction/deletion/reprocessing even if other API capabilities exist; those MCP writes remain P2.
- Tool discovery/annotations never replace authorization during execution.
- Calls contain bounded arguments. No arbitrary SQL, shell, local path, or URL downloader is exposed.
- Protocol tests and a real local client are distinct from actual ChatGPT/Claude/mobile account support. Record each separately.
- A private Tailscale phone route does not establish cloud-assistant reachability.

## Home runtime

- `compose.home.yml` is a separate home configuration; preserve the legacy development Compose file while documenting the difference.
- Serve a production web build and API behind one loopback-bound entry point suitable for Tailscale Serve. Keep databases, Redis, Qdrant, and object-store administration internal.
- Use relative browser API access through the gateway; explicitly handle object signing/upload/playback origins rather than retaining browser localhost URLs.
- Migrations, API, worker, and beat have explicit dependency/startup behavior. Persistent Redis AOF helps broker recovery but does not replace the release's remaining database outbox/job work.
- External media directories must already exist and pass identity/write/capacity checks. Never silently create a missing SSD mount on the internal disk.
- Secrets have no production fallback values that resemble secure configuration.
- Container/config/script tests are not actual Mac, SSD-removal, phone-5G, OAuth, Tailscale, or power-failure validation.

## Shared-file and migration agreement

| Shared surface | Owner | Rule |
|---|---|---|
| Auth, settings, app/router registration, shared models, CI | Root/coordinator | Workers request changes; no concurrent edits |
| Migration `014` | Root/coordinator | Identity/security foundation |
| Migration `015` | Text-capture owner | Selective text memory; coordinate before changing number/schema |
| Migration `016` | Root/coordinator integration | UploadObject ownership ledger |
| Migration `017` | Root/coordinator | Device owner binding |
| Existing dependency locks | Root/coordinator | No independent lockfile regeneration |
| Release documentation | Documentation owner, then coordinator | Preserve English-first source and update evidence after integration |

Future migrations receive a unique reserved number before parallel edits. Contracts changed during integration include callers, old/new behavior, compatibility, and required validation.

## Validation and reporting

Use synthetic/redacted fixtures and isolated test databases. Never run a migration or cleanup against the household instance during development. Record exact commands and outcomes in [STATUS.md](STATUS.md), separating unit mocks, real Postgres, real services, models, devices, and assistant clients.

External formal text/health credentials do not enter OmniMemory. Journal/profile recipes may use fixtures, but real external writes require an authorized destination and separate outcome reporting.
