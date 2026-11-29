# v0.2.0 Workstream Ownership

**Baseline:** `58b4081fd02fb722185d7d0f821262ea89bd4564`.
**Current batch:** Security foundation, selected-text memory, private home runtime, and English release handoff. This is a subset of the full [release backlog](PLAN.md#202-issue-ready-tasks).

| Owner/workstream | Branch | Owned changes | Integration dependency |
|---|---|---|---|
| Root/coordinator | `codex/v0.2-memory-foundation` | Identity/auth/granular scopes, migrations 014/017, shared config/models/router/CI, MCP/web integration, final review/PR creation | Coordinates all shared files |
| Storage authorization | `codex/v0.2-storage-authorization` | `app/storage_access.py`, storage/upload routes, UploadObject ledger/migration 016 coordinated with root, relevant tests | Root scope helper and authenticated principal |
| Selective text capture | `codex/v0.2-selective-text-capture` | Text domain/models/routes, migration 015, text tests, feature documentation | Root auth/settings/router registration |
| Home runtime | `codex/v0.2-home-runtime` | Standalone home Compose, home orchestration/scripts, production web Dockerfile, runtime docs/tests | Root auth/config and actual browser/proxy contract |
| English release handoff | `codex/v0.2-english-plan` | `docs/release/v0.2.0/{PLAN,CONTRACTS,OWNERSHIP,STATUS,DECISIONS}.md` | Coordinator updates final SHAs/evidence/PR links |

Paths above omit the common `services/api/` prefix where appropriate. A branch name identifies ownership; it does not imply the branch is already pushed, a PR is open, or its code is merged.

## Shared ownership rules

- Root is the single editor/integrator for shared auth/config/model registration/router/CI/lockfile surfaces. Other workers request changes with the proposed interface and consumer.
- Migration numbers are reserved: 014 identity, 015 selective text memory, 016 upload ownership ledger, 017 device owner binding, 018 unified memory change log, 019 households/memberships/grants, 020 processing jobs/outbox, 021 resumable upload sessions, 022 import tombstones, 023 audit events. Do not renumber another worker's migration independently.
- Workers use separate worktrees and only commit their owned changes. Preserve existing user edits and other worktrees.
- Root integrates one consistent commit route, records dependency SHAs, and creates coherent capability PRs. Workers do not push the shared integration branch or merge main.
- Non-authors review permission, deletion, migration, and persistence behavior before completion claims.
- All new or updated documentation, implementation notes, and PR prose are English. Historical unrelated documentation is not rewritten solely for translation in this batch.

## Runtime isolation

Use separate test database names, ports, object prefixes/buckets, vector collections, Redis namespaces, and temporary paths. A coordinated shared test dependency stack is allowed when resources are limited. Never share household production data/credentials.

Only the coordinator controls real model-call budgets, remote PR submission, and final cross-workstream verification. The user has authorized implementation/PR creation, not production deployment, main-branch merge, release publication, or public exposure.


## PR dependency order

| PR | Scope | Dependency/status at this checkpoint |
|---|---|---|
| [#15](https://github.com/gozhiyuan/omnimemory/pull/15) | English release plan/handoff | Independent documentation PR; coordinator updates final evidence |
| [#16](https://github.com/gozhiyuan/omnimemory/pull/16) | Identity/scopes/object authorization/security foundation | Foundation to merge before dependent runtime/capture PRs; CI green at the recorded head |
| [#17](https://github.com/gozhiyuan/omnimemory/pull/17) | Home runtime | Merged into `develop` with gateway/container CI green |
| [#18](https://github.com/gozhiyuan/omnimemory/pull/18) | Text memory/MCP/web | Merged into `develop` |

Review may proceed concurrently. Merge #16 before the runtime and capture PRs; rebase/update dependent bases as appropriate after it lands. #15 can merge independently. No merge is performed merely by recording this order.
