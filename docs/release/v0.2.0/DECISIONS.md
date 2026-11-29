# v0.2.0 Design Decisions

**Date:** 2026-11-28. These decisions preserve the user's first-principles boundaries during implementation. Changes require a recorded reason and affected contracts/tests.

| ID | Decision | Consequence |
|---|---|---|
| D-01 | OmniMemory is a multimodal memory service | Core owns ingestion/evidence/retrieval/permissions/lifecycle, not a general assistant |
| D-02 | Assistant is the application/orchestration layer | ChatGPT/Claude independently connect memory, text, health, calendar, and other tools |
| D-03 | One authority per curated document/field | Notion/Obsidian own formal journals/person cards/plans; no default bidirectional sync |
| D-04 | Accept original text as memory | Selected chat experiences/self-reports are valid sources alongside media |
| D-05 | Selective capture by default | No automatic all-chat collection/listener or assumed complete ChatGPT history access |
| D-06 | Formal output need not pass through memory | Assistant may combine accessible chat and memory evidence and write directly to text tools |
| D-07 | Generated snapshots keep lineage | Optional copies cannot corroborate their own source evidence or overwrite current notes |
| D-08 | No external text/health credentials in core | Memory service remains usable without Notion/vault/health authorization |
| D-09 | Default read-only MCP, separately enabled P1 text capture | Write requires real server-side permission; other MCP writes remain P2 |
| D-10 | Initial text-capture slice is private-only | Reject Family requests until complete grants exist; household release acceptance stays open |
| D-11 | Authentication determines actor/owner | Model parameters/email resemblance never establish access; OIDC issuer/subject binding required |
| D-12 | Transactional per-user idempotency and honest persistence state | Retried capture creates one record; conflicts explicit; saved and searchable distinguished |
| D-13 | Preserve legacy records when narrowing product scope | Existing summaries/chats/manual edits remain readable/exportable; no automatic wipe |
| D-14 | Retain the current modular stack | Reuse FastAPI/Celery/Postgres/Qdrant/Redis/RustFS; no required Kubernetes/graph database |
| D-15 | Tailscale private access is the home default | Cloud-assistant reachability/auth remains separately validated; Cloudflare is P2 |
| D-16 | SSD is explicit, NAS optional | Validate real media mount identity; NAS/RAID is not required and not a backup substitute |
| D-17 | Standalone home Compose is a bounded first step | Preserve development configuration; config tests do not prove production hardware behavior |
| D-18 | Parallel work, dependency-aware integration | Isolated worktrees/owners/resources; coherent PRs, shared-file single owner |
| D-19 | English-first documentation | All new/updated docs, implementation notes, and PR prose in English; unrelated historical docs need not be rewritten in this batch |
| D-20 | Implement and submit PRs now | Supersedes earlier document-only authorization; no implied protected-branch merge, production deployment, public exposure, or release publication |
| D-21 | Granular new credentials separate ingest from mutation | `memory:write` alone cannot correct/delete/reprocess/manage devices; historical broad `write` remains an explicit compatibility exception |
| D-22 | First text slice uses private SQL storage/search and text-only changes | `ready` does not imply embeddings or unified media/text retrieval; full-release integration remains open |
| D-23 | Issued upload ownership is recorded | User-shaped key prefixes alone cannot authorize forged storage references |
| D-24 | Voice-log linking and sourced media facts move to v0.2.1 (2026-11-29) | VOICE-01, MEM-01 and MEM-03 are no longer v0.2.0 gates. v0.2.0 answers one question: can two people reliably import, find, share and recover their memories. Text memories, person labels/aliases (MEM-02) and owner corrections of descriptions remain in v0.2.0 |
| D-25 | First assistant integration uses a bearer-header MCP client (2026-11-29) | The journal workflow test uses Claude Code against the existing MCP server with a scoped key. Direct hosted ChatGPT access needs MCP OAuth and a reachable endpoint and is a separate milestone, not a v0.2.0 gate |

## Implementation choices that must remain explicit

- A bounded dedicated text-memory model is acceptable as a first slice if it preserves source/provenance semantics. It must not be mistaken for complete integration with the existing media timeline, graph, or retrieval pipeline.
- The integrated first text slice uses direct Postgres text search, making a save searchable without invoking a cloud model. Do not claim embeddings, cross-modal ranking, or unified event associations unless actually implemented and tested.
- Redis persistence reduces broker-loss risk but does not satisfy the planned database job/outbox guarantees by itself.
- Historical read/write aliases preserve compatibility: old `write` is broad, while new defaults are read-only and new granular `memory:write` is ingest/upload only. Compatibility must never broaden read-only permissions or let a key mint stronger credentials.
- Legacy identity migration must be explicit. Rejecting an unsafe automatic email link is preferable to silently assigning an existing user's data to a new identity.
- Tests with fixtures, real Postgres, real infrastructure, real models, actual phones, and actual assistant accounts are distinct evidence levels and must be reported separately.

The full release scope, priorities, and acceptance criteria remain in [PLAN.md](PLAN.md); current progress belongs in [STATUS.md](STATUS.md).
