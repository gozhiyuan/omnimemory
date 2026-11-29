# v0.2.0 Implementation Status

**Updated:** 2026-11-28.

**Release state:** v0.2.0 development is consolidated on `develop`. See the linked PRs for the first batch's merge history and checks.

**Starting main:** `58b4081fd02fb722185d7d0f821262ea89bd4564`.

Four PRs implement the first bounded slice. All new implementation documentation, contracts, PR descriptions, and release handoff material are English. No household production data, main-branch merge, network exposure, or release deployment was performed.

## Submitted PRs

| PR | Result | Current review boundary |
|---|---|---|
| [#15: English release plan](https://github.com/gozhiyuan/omnimemory/pull/15) | Complete target plan, contracts, ownership, decisions, and this evidence log | Independent documentation; preserves all 34 acceptance criteria |
| [#16: Security foundation](https://github.com/gozhiyuan/omnimemory/pull/16) | Explicit OIDC issuer/subject bindings, secure defaults, granular key scopes, database-owned signing, browser/OpenClaw/device reference validation | 177 API tests passed in CI, including five real PostgreSQL cases; Family grants remain separate |
| [#17: Home runtime](https://github.com/gozhiyuan/omnimemory/pull/17) | Standalone production gateway, managed services, internal data ports, persistent broker, SSD startup identity/mount checks, optional text/MCP settings | Host tests, Compose configuration, AMD64 gateway build, and rendered Nginx configuration verified; actual home Mac/phones remain untested |
| [#18: Selected text memories](https://github.com/gozhiyuan/omnimemory/pull/18) | Private sourced text, safe retries, SQL search, corrections, tombstones, text changes, authenticated MCP, mobile browser | 232 API/protocol tests including 15 real PostgreSQL cases; four Chromium scenarios; private-only and not a complete media/text release |

## Review and integration order

The first batch targets `develop`, with the English plan (#15) and security foundation (#16) preceding the dependent home-runtime (#17) and text-memory (#18) changes. Use `develop` as the base for subsequent capability branches and PRs. Review may proceed concurrently. The release PR targets `main` after the release gates pass.

A local integration branch combined all four workstreams without conflicts. The combined local suite passed **230 tests**, with **15 PostgreSQL cases skipped locally** because this execution environment cannot start a database socket. Those same database cases ran successfully in CI; skips are never counted as passes.

## Verified evidence

| Level | Result | Exact evidence and limits |
|---|---|---|
| English target plan | Passed preservation/structure checks | 110 numbered sections, 93 original task/security/AC IDs, 42 unique reference URLs, 34 ordered ACs; balanced Markdown and English prose |
| Security API/PostgreSQL | **177 passed** | [Run 46194926367](https://github.com/gozhiyuan/omnimemory/actions/runs/46194926367), head `19db6b42d52300026bd9088763dad9aeb0cc8ff7`; two identity/migration and three storage PostgreSQL cases executed |
| Capture API/protocol/PostgreSQL | **232 passed** | [Run 46195943868](https://github.com/gozhiyuan/omnimemory/actions/runs/46195943868), head `9f7f95d3937a2357d6aba9b3ff466d2808125e63`; includes all 15 PostgreSQL integration cases |
| Chromium memory page | **Four passed** | [Run 46195943863](https://github.com/gozhiyuan/omnimemory/actions/runs/46195943863), same capture head; selected-content attribution, retry key reuse, correction/deletion, and 360px navigation using synthetic API responses |
| MCP HTTP transport | **Seven tests passed** | Actual SDK initialization/discovery/calls, per-request identities/scopes, disabled flags, owner/Family rejection, Host/Origin protection, DST day bounds; domain fixtures are distinct from actual assistant accounts |
| Production web build | Passed locally and in PR CI | Local CSS compilation replaces runtime CDN dependencies; sentinel check confirmed server model credentials do not enter the bundle |
| CLI build | Passed locally | `npm ci --ignore-scripts --no-audit --no-fund` and `npm run build` in `apps/cli` |
| Home startup safeguards | **13 passed** | Missing directory/mount, identity mismatch, capacity, unsafe env input, and refusal before Docker; fixtures isolated from API environment variables |
| Home Compose/gateway | Passed at current runtime head | [Run 46196085800](https://github.com/gozhiyuan/omnimemory/actions/runs/46196085800), head `849a08b07dbe4c4153adcf7eac5ae2144d8df4c0`; quiet Compose validation, AMD64 production gateway build, rendered Nginx configuration |
| Combined local integration | **230 passed, 15 skipped** | `PYTHONPATH=services/api <test-python> -m pytest services/api/tests tests/home -q`; all workstreams combined; no home instance used |
| Full container stack / ARM64 / actual Mac | Not verified | Gateway validation does not establish the API/worker/storage stack on Apple Silicon |
| Tailscale / phone cellular / OAuth | Not verified on actual household hardware | No tailnet, tunnel, disk migration, or production configuration was changed |
| Actual ChatGPT/Claude/mobile connection | Not established | SDK protocol checks do not establish account-specific OAuth/client support or cloud reachability |
| Actual Notion/Obsidian writes | Not performed | Core contains no text-tool or health credentials; external recipes remain separate |

The initial browser runner was unsupported by the locked Playwright version; pinning Ubuntu 24.04 resolved installation. CI then identified two ambiguous test locators; exact heading/original-content-region selectors resolved them. The final recorded browser run passed all four scenarios. These corrections did not weaken the assertions.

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

## Resuming implementation

1. Read PLAN, CONTRACTS, OWNERSHIP, DECISIONS, this evidence log, and the live PR state.
2. Preserve existing implementation and user changes; do not restart from the historical baseline.
3. Follow the dependency order, update shared contracts explicitly, and continue the remaining release tasks.
4. Use synthetic fixtures and isolated databases. Record actual models, services, devices, client support, and unresolved gaps separately.
5. Update the evidence log and PR descriptions after relevant changes. Do not infer household readiness from unit tests or gateway builds.


## Second batch (2026-11-28)

Integrated on `v0.2/integration` (develop plus #19 to #23); #24 to #37 are
based on it. Each PR records its own tests; real-device rows are tracked in
[VALIDATION.md](VALIDATION.md).

| PR | Tasks |
|---|---|
| #19 | Review fixes: legacy-account upgrade guard, auth messaging, deletion gating, pinned images |
| #20 | Single access policy, declared route capabilities, mandatory vector owner |
| #21 | Unified media/text change log |
| #22 | IAM-01 households and revocable grants |
| #23 | JOB-01 durable job outbox |
| #24 | ING-01/02 resumable uploads, idempotent ingest |
| #25 | OPS-01, CLI-01, STO-01 backups, restore, home commands |
| #26 | COR-01, LIFE-01 corrections and non-resurrection |
| #27 | EXP-01 export |
| #28 | SEC-05/06/08/09 hardening and audit |
| #29 | MIG-01 legacy claim |
| #30 | ING-04 durable OAuth state with PKCE, per-user sync |
| #31 | RET-02 shared search, recheck, CJK |
| #32 | RET-01 embedding profiles, OpenAI embeddings |
| #33 | AI-01/02, ING-03/05 budgets and formats |
| #34 | API-01, QUAL-01 evidence bundles |
| #35 | MEM-02 people aliases |
| #36 | WEB-01 Family and Processing pages |
| #37 | REL-01 inventory; APP-01 to 04, DOC-01, NET-01, QA-01, PROD-01 documentation |

The next integration includes the resumable browser upload client (#42),
AI budget UI (#44), startup fixes (#45), Gemini evaluation harness (#46),
and synthetic assistant workflow verification (#47). The owner can now
correct an item's time and descriptions and keep a list of people and their
other names from the web app (COR-01, MEM-02 UI); a real-backend browser test
shows a time fixed in the browser survives reprocessing. The household beta
still needs the paid Gemini evaluation and the hardware and account checks in
[VALIDATION.md](VALIDATION.md).

Moved to v0.2.1 ([D-24](DECISIONS.md)): VOICE-01 narration linking, MEM-01
event-to-media evidence links beyond `source_item_ids`, and MEM-03 sourced
assertions for media. Hosted ChatGPT access (MCP OAuth and a reachable
endpoint) is a separate milestone ([D-25](DECISIONS.md)); the first journal
test uses Claude Code with a bearer header.
