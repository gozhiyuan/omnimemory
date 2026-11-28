# v0.2.0 Implementation Status

**Updated:** 2026-11-28.
**Release state:** In development. No full-release completion, home deployment, or household readiness is claimed here.
**Reviewed/current starting main:** `58b4081fd02fb722185d7d0f821262ea89bd4564`.

The user authorized implementation and PR submission. The initial parallel batch is in progress; the coordinator must replace provisional statuses below with exact commits, PR links, and validation results after integration.

## Initial batch

| Work | Status at documentation handoff | Planned evidence |
|---|---|---|
| English target release plan and handoff contracts | Drafted for review | Section/task/AC/link preservation; English-only prose check |
| OIDC identity binding/auth defaults/API-key scope enforcement | Implementation in progress | Identity collision/issuer/scope negative cases; migration tests |
| Storage signing and upload/ingest ownership | Implementation in progress | Owned legacy keys, originals/artifacts/attachments, forged key/cross-user/batch denials |
| Private selective text capture/lifecycle | Implementation in progress | Route tests plus isolated real-Postgres transactions/idempotency/revisions/tombstones |
| Minimal MCP and memory text web integration | Implementation in progress | Protocol/permission checks; production web build; actual client support recorded separately |
| Standalone production home runtime | Implementation in progress | Config/script checks; actual containers/Mac/network checks separately recorded |
| PRs | Pending coordinator submission | PR URLs, dependency order, commit SHAs, checks |

“In progress” is not a passed acceptance criterion. Feature owners and the coordinator must update this file with actual evidence rather than inferring success from a planned test.

## Remaining full-release work

This first batch does not complete the P0/P1 release. In particular, keep the following open until implemented and validated:

- Complete household/membership/grants and Family sharing/revocation across all media, text, summaries, graph, search, caches, and exports. Initial text capture is private-only and must reject unsupported Family requests.
- Operator-controlled legacy identity/data claim and complete migration/restore rehearsal against a development copy.
- Durable database jobs/outbox, stage checkpoints, restart recovery, and paid-stage idempotency for the media pipeline.
- Durable resumable media upload/cancellation/cleanup with real phone interruptions.
- Unified media/text event evidence, corrections, coverage, incremental changes, and complete nonresurrection/forgetting behavior.
- Provider capability/budget handling, tested OpenAI embeddings, embedding profiles, independent index migration/cutover/rollback, and retrieval evaluations.
- Generic JSON/Markdown/attachment export and legacy-content compatibility/export checks.
- Independent backups, empty-environment restore, external SSD missing/full/read-only behavior, and deletion reconciliation after restore.
- iPhone HEIC/MOV/M4A/Live Photo boundary, Android, timezones/DST/travel/midnight, Google Picker per-user callbacks/download recovery.
- Home Mac/Docker/Tailscale off-home access, power/restart behavior, protected media origins, OAuth and actual device tests.
- Actual supported assistant client read/opt-in text-capture verification, account/mobile support matrix, and external text recipes.
- Two-week household trial, cost/maintenance measures, independent security review, release documentation, and RC gates.

P2 remains separate: Cloudflare access, Takeout labels, local/multimodal embedding experiments, related-memory UI, other MCP writes, and manual full-chat export importer.

## Validation log

| Level | Result | Evidence/limitation |
|---|---|---|
| Historical baseline CI | Previously passed at reviewed main | [Historical run](https://github.com/gozhiyuan/omnimemory/actions/runs/21773418829); not evidence for new changes |
| Current documentation | Passed preservation/structure checks | All 110 numbered sections, 93 task/security/AC IDs, 42 unique reference URLs, 34 ordered ACs retained; all five docs have English-only prose, balanced fences, consistent tables |
| Current unit/route tests | Pending coordinator result | Record exact command/count/failures after integration |
| Real Postgres integration | Pending coordinator result | Must identify isolated database and actual result; a skip is not a pass |
| Production web build | Pending coordinator result | Record build result against integrated code |
| Compose/container operation | Unverified until explicitly run | Config parsing alone is insufficient |
| Actual home Mac/SSD/Tailscale/phones | Not performed by documentation workstream | Requires appropriate hardware/access |
| Actual ChatGPT/Claude/mobile connection | Not established by documentation | Protocol compliance does not prove product/account support |
| Actual Notion/Obsidian writes | Not performed by this core implementation | No core text-tool credentials; fixtures and real writes are separate |
| Production deployment/main merge/release | Not authorized or performed | PR review is the current delivery target |

## Resuming work

1. Read PLAN, CONTRACTS, OWNERSHIP, DECISIONS, current branch/PR state, and this evidence log.
2. Preserve completed work and user changes; do not restart from the historical baseline blindly.
3. Inspect actual implemented schemas and update contract differences explicitly.
4. Finish dependencies and meaningful checks; update per-task status with SHAs/results/limitations.
5. Submit or update coherent reviewable PRs without merging/deploying solely because this plan describes future gates.
