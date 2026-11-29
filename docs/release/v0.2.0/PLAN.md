# OmniMemory v0.2.0 Release Plan

## Multimodal Memory Service

**Design revision:** 2026-11-28, first-principles redesign and selective chat memory capture.
**Status:** Implementation has started. This document defines the full target release; it does not claim that every requirement is implemented, tested, merged, or deployed. See [STATUS.md](STATUS.md) for actual progress.
**Primary environment:** An Apple Silicon Mac running macOS and Docker Desktop with Compose v2. A Mac mini is recommended for continuous use. Media can live on the internal disk or an optional external SSD. Two household users access the web app from Android or iPhone over private Tailscale HTTPS.
**Reviewed source baseline:** `gozhiyuan/omnimemory@58b4081fd02fb722185d7d0f821262ea89bd4564`.
**Target version:** The reviewed API package is `0.1.0`; the next release remains `0.2.0`, named **Multimodal Memory Service**. Do not bump a package version merely to imply completion.

**Supersession:** This document replaces the earlier “Family Memory & Voice Journal” design. Core tasks for an OmniMemory-owned formal journal, contact cards, Notion synchronization, Obsidian bidirectional synchronization, and health platform integration have been removed. Do not combine that earlier backlog with this release scope.

**Implementation authorization:** The user has now authorized implementation and PR submission, with all new or updated documentation in English. Sections 19.2–19.4 define parallel AI implementation and handoff. This authorizes development and PR creation; it does not authorize merging protected branches, deploying the home production instance, publishing a release, or exposing a public service.

---

## 1. First principles: one responsibility

### 1.1 Product definition

> OmniMemory is a personal and household multimodal memory service. It reliably accepts media and user-selected original textual experiences, preserves source evidence, builds correctable memories with time and provenance, and provides retrieval and access to users and AI assistants under explicit authorization.

### 1.2 Three independent product layers

1. **Memory layer: OmniMemory.** Owns media, transcripts, retrievable events, evidence, memory relationships, permissions, indexes, corrections, and lifecycle.
2. **Application/orchestration layer: ChatGPT, Claude, or another tool-using assistant.** Owns conversation, reasoning across sources, journal composition, knowledge updates, reminders, and cross-tool workflows.
3. **Authoritative text layer: Notion, Obsidian, or the user's chosen text application.** Owns curated journals, person cards, knowledge notes, plans, and human edits.

Health data, calendars, and email are other sources the assistant can connect to independently. They are peers of OmniMemory, not data that must pass through it before an assistant can use them.

The application layer does not require building another chat client or general agent service. OmniMemory's own web interface is for direct memory operations and management.

### 1.3 Keep the intelligence needed for memory

OmniMemory may call suitable models for transcription, image descriptions, video segmentation, event extraction, deduplication assistance, embeddings, retrieval reranking, and short sourced memory summaries. These support indexing and evidence retrieval rather than a general personal assistant.

**Text is not automatically a note-tool concern:** Original narration, transcripts, OCR, memory labels, manual corrections, and processing metadata belong in the memory layer. Formal journals, current person profiles, and curated knowledge belong in the text layer. Pure text memories are supported without turning OmniMemory into a complete note editor.

### 1.4 Value the release must demonstrate

- Both users can reliably import from their phones with correct private and household visibility.
- Finding a photo, spoken passage, or event returns source, time, and permission context.
- Assistants can use the same restricted interface to retrieve memories and independently combine them with text or health sources.
- Replacing the assistant or note tool does not require rebuilding the original media archive.
- The memory service operates fully without Notion, Obsidian, or health-platform write credentials.

## 2. Data ownership and boundaries

### 2.1 Authoritative storage locations

| Content | Authoritative location | Other layers may |
|---|---|---|
| Original photos, videos, and recordings | OmniMemory media storage | Retrieve authorized previews or segments |
| Transcripts, OCR, segment timestamps, machine descriptions | OmniMemory | Read and reason over them; accept user corrections |
| Events, media links, person labels, sourced assertions | OmniMemory | Treat them as sourced observations, not automatically current facts |
| User-selected chat quotes, experiences, and feelings | OmniMemory when explicitly saved | Record provenance and ownership without archiving the entire conversation |
| Transient questions, deliberation, and wording edits | Assistant chat history by default | Leave them out of durable memory and note storage |
| Current friend profiles, birthdays, relationships, long-term preferences | Selected Notion or Obsidian text location | Read/update them; retain a source statement or external reference in memory when requested |
| Formal journals, curated knowledge, plans | Selected text application | Generate or edit without automatic memory-layer overwrite |
| Health records | Relevant health source or user-selected data source | Read independently and combine with memories |
| Vector indexes and short memory summaries | Rebuildable derived data in OmniMemory | Avoid treating them as independent original evidence |
| Cross-system workflow state | Assistant or workflow runner executing the task | Report each system's step independently |

Select one primary authority per document or field. Notion and Obsidian may coexist, but their responsibilities must be explicit. The core release does not synchronize both automatically in both directions.

### 2.2 Sourced assertions versus current knowledge

- OmniMemory records: “In the 2026-11-28 recording, the user said Alex's birthday is October 12,” with a transcript location.
- Notion/Obsidian records: “Birthday: October 12, confirmed.”
- If corrected later, mark the memory assertion corrected while retaining its source and correction history; the assistant updates the authoritative person card according to user intent.
- When a friend changes jobs, the old recording remains historical evidence; the text profile can hold the current job and effective date.

OmniMemory may retain stable person labels, user-provided aliases, and external record references for retrieval. It does not maintain a second contact master that overwrites formal person cards.

### 2.3 Text snapshots and evidence loops

When a user explicitly imports a formal journal copy, mark provenance such as `external_document_snapshot` or `assistant_generated`. Store its external location, version, source memory IDs, and confirmation state.

The copy is retrievable but is not evidence independent of the photos or transcript that produced it. Repeated AI paraphrases must not count as multiple confirmations. Old snapshots must not automatically overwrite current text documents.

### 2.4 Routing chat, experiences, and formal notes

Route by purpose, not file format or originating app. ChatGPT/Claude conversations can contain original experiences; OmniMemory is not media-only.

| Intent/content | Default action | Unnecessary prerequisite |
|---|---|---|
| “Remember today's meeting with my friend” | Save selected original words or a clearly labeled paraphrase in OmniMemory | Creating a Notion page first |
| “Write my journal from today's material” | Assistant combines accessible chat, memory evidence, and existing notes; writes to the selected text application | Importing every chat into memory first |
| “I actually felt disappointed today” | When the user requests capture, save a timestamped self-report | Inferring feelings from photos or labeling polished prose as a quote |
| “Turn this discussion into a project plan” | Save the formal plan in the selected text application | Saving the entire discussion or plan back into memory |
| “Back up all my chats” | Separate optional archival task with explicit scope and export provenance | Treating every model response as a confirmed fact |

Formal journals/plans may cite memory IDs or stable links without being copied back in full. Explicit snapshots follow section 2.3. Original experiences and curated notes serve distinct purposes; do not duplicate everything indiscriminately.

### 2.5 Limits of ChatGPT's own memory

ChatGPT Memory/Reference chat history can personalize responses, but its official documentation says it does not retain every detail of every conversation. It is not this project's complete, portable memory archive. An assistant uses only conversation content and tool results actually available in that invocation and explains whether daily chat coverage is incomplete.

Users can obtain chats through ChatGPT data export. This does not establish a continuous consumer-account history API, automatic daily scanning, or access to all past chats. v0.2.0 must not depend on unverified access, scrape session cookies, or request account passwords. See section 23.

## 3. Repository baseline: reuse and narrow

### 3.1 Existing capabilities at the reviewed baseline

| Capability | Location | Treatment |
|---|---|---|
| FastAPI/Celery media processing | `routes/upload.py`, `tasks/process_item.py` | Retain; add durable tasks and idempotency |
| Google Photos Picker | `routes/integrations.py`, `tasks/google_photos.py` | Retain; improve per-user authorization and remote callbacks |
| HEIC/HEIF | `pipeline/steps.py`, `pillow-heif` | Retain; test on real devices |
| OIDC/API keys | `auth.py` | Secure defaults; enforce scopes and object authorization |
| Timeline/daily summaries | `routes/timeline.py`, `tasks/episodes.py` | Retain memory browsing/evidence briefs; do not expand into formal journal editing |
| Memory graph | `tasks/memory_graph.py`, MemoryNode/MemoryEdge | Use for person/event/source relationships; no new graph database |
| Qdrant, full-text fusion, LLM reranking | `vectorstore.py`, `rag.py` | Reuse and measure improvements |
| Memory API | `routes/memory.py` | Make it a core interface |
| Built-in chat/ADK/illustration tasks | `chat/`, `agent/`, related code | Preserve compatibility; disable/hide by default; no mainline expansion |
| OpenClaw file synchronization | `integrations/openclaw_sync.py`, related code | Optional compatibility extension, disabled by default |
| Local S3-compatible storage | `storage.py`, RustFS | Retain with explicit SSD mounts |
| CLI/Compose | `apps/cli/`, `docker-compose.yml` | Package for managed operation and diagnostics |

### 3.2 Known baseline gaps

- `/storage/download-url` signs an arbitrary supplied key without checking ownership. Upload/ingest object references also need common authorization.
- Disabled authentication uses a shared development identity and cannot isolate spouses.
- The complete household/membership/share model is missing.
- Frontend API, object storage, and OAuth default to localhost; exposing only the home page is insufficient.
- Web startup relies on Vite development serving; Compose/CLI/README behavior differs.
- A RustFS named volume does not automatically move onto an external SSD. Redis persistence and task recovery are incomplete.
- Beat scheduling/managed operation is incomplete. An old Picker session is not unlimited library synchronization.
- Uploads are sequential whole-file transfers, without demonstrated durable resumption.
- Defaults are approximately 1 GB/file, five-minute video, and one-hour audio; longer media needs measured chunking/budgets.
- Embedding provider is `gemini|none`, defaulting to `gemini-embedding-001`.
- Historical API tests/web build passed; real-service, two-user, phone E2E behavior has not thereby been proven.
- Local media storage does not imply all inference stays local.

These are source-review findings, not a home Mac audit, historical secret audit, or a complete rerun. Inspect current code and preserve newer improvements and uncommitted user work.

## 4. Release scope and earlier-task disposition

### 4.1 Priorities

- **P0:** Security, ownership, persistence, migration, backup/restore. Blocks household beta and release.
- **P1:** Complete launch memory service: phone ingestion, processing, retrieval, core API, minimal MCP adapter, lightweight web, corrections, deletion.
- **P2:** Bounded enhancements validated separately; do not block P0/P1.
- **Out of core:** Application/text-layer functions, not OmniMemory server integrations.

### 4.2 Scope matrix

| Capability | Scope |
|---|---|
| Photo/audio/video/original text memory ingestion | P1 |
| Transcription, descriptions, segments, times, provenance | P1 |
| Voice-log narration linked to events and media (VOICE-01, MEM-01) | v0.2.1 ([D-24](DECISIONS.md)) |
| Private libraries/Family sharing/revocation | P0/P1 |
| Hybrid retrieval, evidence, index migration | P1 |
| Person labels, aliases, relationship corrections | P1; no authoritative contact database |
| Sourced assertions from media with correction (MEM-03) | v0.2.1 ([D-24](DECISIONS.md)) |
| API, change cursor, default read-only MCP | P1; actual client availability tested separately. First client: Claude Code with a bearer header ([D-25](DECISIONS.md)) |
| MCP OAuth and a reachable endpoint for hosted ChatGPT | Separate milestone ([D-25](DECISIONS.md)) |
| Selected chat/text capture API and minimal MCP write | P1; separately enabled/scoped; no other write capability implied |
| Selective importer for full chat export files | P2; manual export, no promised continuous synchronization |
| Apple Silicon macOS, optional media SSD, Tailscale, backup/restore | P0/P1 release path |
| Cloudflare Tunnel/Access and external S3 storage (including R2) | Future deployment work outside the v0.2.0 release scope |
| Auto-capture analysis sampling and budgets | P1 |
| Lightweight memory browser/upload/job status | P1 |
| Local embeddings, multimodal enhancement, related-memory panel | P2; retain interfaces/experiment path |
| Google Takeout metadata/person-name import | P2 |
| JSON/standard Markdown evidence bundle export | P1 generic export; no note-platform write dependency |
| Journal writing, birthday profile updates, reminders | Application-layer recipes |
| Notion/Obsidian connection and writes | Assistant calls those tools directly; no core adapter |
| Health/calendar/email connections and cross-source analysis | Assistant connects directly; no dedicated core backend |
| Complete chat product, large dashboard, graph editor, vlog video editing | Outside this release |

### 4.3 Explicit replacements for earlier tasks

| Earlier direction/ID | Replacement |
|---|---|
| JOUR-01/02/03 | VOICE-01 and MEM-01: narration ingestion, transcription, events, evidence matching |
| JOUR-04/05 formal journal revision/late uploads | CHG-01 and APP-01: memory revisions/changes plus external incremental-update recipe |
| PPL-01/02 contact master/current facts | MEM-02/03 labels/sourced assertions; formal profiles belong in text tools |
| COR-01 | Memory corrections retained; external document fixes executed by assistant |
| EXT-01 writing an Obsidian vault | EXP-01 generic export, with no vault credentials |
| EXT-04 Notion synchronizer | Removed from core; APP-02 external orchestration recipe |
| EXT-07 reminders/Web Push | Assistant platform handles external reminders; OmniMemory supplies entry points/job status |
| GRAPH-01 | P2 memory relationship browsing, not a knowledge-management product |
| Large product dashboard | Capacity, source coverage, jobs, indexes, connection status only |

Earlier IDs are mapping aids only. Implement section 20's backlog, not old journal/Notion server tasks or superseded coordinator prompts.

## 5. Architecture and primary flows

### 5.1 Core topology

```mermaid
flowchart TD
    U["Phone upload or narration"] --> W["Memory web / ingestion API"]
    W --> M["OmniMemory authorization and memory service"]
    M --> P["Background processing"]
    P --> S["SSD media objects"]
    P --> D["Postgres sources, events, grants, jobs"]
    P --> V["Retrieval indexes"]
    A["ChatGPT / Claude / other assistant"] --> T["Memory API / MCP"]
    T --> M
    A --> N["Notion / Obsidian"]
    A --> H["Health / calendar / email"]
```

Edges represent independently authorized calls, not proven support in every assistant client. OmniMemory does not hold N/H credentials or synchronize those systems with one another.

### 5.2 Internal implementation

- Keep the FastAPI modular monolith, Celery, Postgres, Qdrant, Redis/Valkey, local RustFS, and OIDC.
- Provide one stable HTTPS entry point for production web, API, and protected media.
- Postgres is authoritative for permissions, jobs, relationships, and revisions; indexes are rebuildable.
- Redis is a queue/cache, not the sole job state store. Use a database outbox or equivalent recoverable dispatch.
- Worker/beat run as managed services; schedules serve maintenance, recovery, and necessary memory processing.
- Monitoring is an optional profile; a household install need not run all of Grafana/Prometheus/Flower.
- No required microservices split, Kubernetes, or separate graph database.

### 5.3 End-to-end flow

1. Phone upload → original validation/archive → transcription/segmentation/descriptions → events/indexes.
2. Assistant queries date/scope → memory evidence bundle, coverage, revision.
3. Assistant independently reads authoritative text/other sources → composes requested journal, explanation, or profile update.
4. Assistant saves to the selected text location. Core memory responsibility ends at supplying evidence.
5. Authorized corrections/external references may be written to OmniMemory; no automatic full-document copyback.
6. New chat experiences may be saved independently through restricted `ingest_memory`; otherwise compose directly from existing accessible material.

## 6. Identity, household permissions, and cross-tool authorization

### 6.1 Separate identities

| Identity | Responsibility |
|---|---|
| OmniMemory user | Memory object and Family access |
| ChatGPT/Claude account | Assistant product, sessions, available tools |
| Notion account/Obsidian vault permissions | Authoritative text reads/edits |
| Health-source authorization | External data scope |
| macOS/operator account | Local service and disk administration |

One service supports both users. Daily use does not require two simultaneous GPT/Codex desktop logins on the Mac. Assistant connections use their own OmniMemory identity. A model-supplied `user_id` or statement “I am the spouse” never establishes authorization.

### 6.2 Launch permissions

- One private library per user and one shared household; ownership is separate from grants.
- Uploads default private. Sharing to Family is explicit and does not duplicate large media.
- Owners edit/delete their own originals, labels, and corrections. No mutual overwrite of private data at launch.
- Household administrators manage membership/quotas, without automatic access to private application content.
- Application permissions do not claim to stop an administrator with direct disk/database access reading underlying data.
- Shared person identity does not automatically share private observations, recordings, or events about that person.

**First implementation batch:** New text capture is private-only. Reject Family visibility until the full grants path exists; do not represent a private-only slice as completion of household sharing.

### 6.3 Enforce every access path

Originals, thumbnails, transcripts, segments, summaries, lists, jobs, search, reranker inputs, graph, changes, exports, and deletion must use common authorization.

Filter candidates before reranking and recheck before return. Partition caches by identity/scope/authorization version. Revocation immediately invalidates visible caches and affected household-derived summaries, followed by asynchronous rebuilding.

### 6.4 Cross-tool boundaries

- Permission to read a private memory is not permission to copy it to a shared Notion page.
- Assistant copying follows the user's request and destination audience. `visibility` metadata helps, but OmniMemory cannot enforce another system's permissions.
- A receiving system creates an independent copy. Revoking memory access does not retract already copied material.
- Household examples identify private/Family targets instead of silently merging both users' records.
- Local Codex administration is separate from per-user Memory API access. Daily assistants get no arbitrary shell/SQL capability.

## 7. Security and open-source defaults

| ID | Task | Acceptance |
|---|---|---|
| SEC-01 | Object authorization for signing, upload keys, ingest references | User A cannot read/reference B's private objects |
| SEC-02 | Authentication by default; explicit isolated development mode | Production rejects shared development identity |
| SEC-03 | Bind OIDC issuer and subject; validate migration | Unverified email/another issuer cannot take over an account |
| SEC-04 | Enforce token/API-key scopes | Read-only credentials cannot correct, reprocess, or delete |
| SEC-05 | Upload validation, bounds, external URL/SSRF defense | Reject traversal, internal fetches, unauthorized references |
| SEC-06 | Secret audit, server-only credentials, redacted logs | No real secrets in releases, frontend, logs |
| SEC-07 | Internal service ports/admin entry isolation | Phones access only necessary application services |
| SEC-08 | Treat OCR/transcripts/external text as untrusted | Embedded instructions cannot change authorization or execute tools |
| SEC-09 | Auditable user operations | Corrections/deletion/reprocessing log actor, object, outcome without duplicating bodies |

Open-source code, templates, and synthetic samples; never household records, databases, or real configuration. Provide SECURITY.md, reporting instructions, dependency update policy, and threat model.

External assistants treat memory as data. The API does not return executable shell commands, and prompts do not replace server-side permission checks. External notes/health records are not new system authorization.

## 8. Memory models, evidence, and migration

### 8.1 Minimum domain entities

| Entity | Purpose |
|---|---|
| User/Household/Membership/ResourceGrant | Identity, ownership, revocable sharing |
| SourceItem/MediaSegment | Original, interval, capture time, import source, quality |
| Transcript/MediaObservation | Transcript, OCR, descriptions, visible observations, model/processing versions |
| MemoryEvent/EvidenceLink | Event interval, related media, association rationale, corrections |
| PersonLabel/Alias/EntityReference | Retrieval labels, user-context aliases, optional external record |
| MemoryAssertion/Correction | Who said what, source, time precision, confidence state, later corrections |
| UploadSession/ImportBatch/ProcessingJob | Resumption, idempotency, checkpoints, failure/recovery |
| MemoryRevision/ChangeRecord/Tombstone | Cursors, deletion, restore reconciliation |
| EmbeddingProfile/IndexRun | Model, modality, preprocessing, dimensions, cutover |
| Optional ExternalDocumentReference | External URI/ID/version and imported snapshot lineage; no note-platform credentials |

Reuse SourceItem, ProcessedContext, MemoryNode/Edge, and DerivedArtifact where appropriate. Logical names need not map one-to-one to tables. Formal JournalEntry/current CRM Fact models are no longer required additions.

### 8.2 Semantic requirements

- Separate capture, upload, recording, event, and processing time with explicit timezone/precision.
- Assertions identify user statements, machine inference, or corrections; they do not automatically replace curated knowledge.
- General vision models must not guess identity. Photo labels and user confirmation are separate provenance.
- Interpret aliases in user context. Equal names do not prove identity; “Mom” does not resolve to one person across both users.
- Keep original text, user corrections, and machine-derived records distinct. AI summaries cannot override human corrections.
- Content deduplication grants no access. Physical deduplication must not reveal another user's possession of the same content.
- Memory batch processing cannot overwrite formal external documents. Broken external references do not delete originals.

### 8.3 Minimum chat-text provenance contract

Reuse source/assertion concepts; do not build a complete Conversation/Message product. A/D coordinate concrete field names, which must express:

- `source_kind`: distinguish `user_text`, `chat_excerpt`, `chat_export`, machine summaries, and external snapshots.
- `content`/`content_form`: distinguish original words, user-submitted paraphrases, and assistant-authored text. Never fabricate verbatim quotes when original wording is unavailable.
- `source_app`, optional conversation/message references or excerpt locator, original content hash. Missing platform IDs/URLs remain missing; links do not grant access to the original conversation.
- `occurred_at`/interval/timezone/precision separately from capture/import time. Resolve “today” using user context; retain uncertainty when needed.
- `author_kind`, speaker, `submitted_by`, optional `on_behalf_of`: separate user, assistant, and tool content. Authentication determines the submitter. Recording another person's words changes neither owner nor account access.
- Private `visibility` by default. Family uses real grants; mentioning a spouse does not share the record.
- `derived_from`, confirmation, correction chain: a sourced claim is not independently verified truth. Approving storage of model prose does not turn it into a user quote.
- Client operation ID/`idempotency_key` and payload fingerprint. Same actor/operation retries return the same record; reusing a key with different content is a conflict. Cross-user duplicate probing is forbidden.

Protect body/source locators in source records. Audit only necessary metadata. Text participates in timeline, retrieval, changes, correction, deletion, and generic export under the same permission rules.

### 8.4 Upgrade path

1. Inventory real Mac configuration and unpushed work; create a complete recoverable copy.
2. Record schema, object counts/sizes, sample hashes, and existing index profiles.
3. Operator explicitly claims legacy development-user data after a dry run. Default private, never automatically Family.
4. Add authorization/revision/object-reference mapping and close legacy access bypasses.
5. Build new indexes separately, validate, switch, retain rollback window.
6. Preserve existing daily summaries, manual edits, person data, and chats as legacy with export support. Narrowing scope must not delete data.
7. Document compatibility/deprecation windows. Compatibility endpoints still enforce new authorization.
8. Incompatible schema rollback uses a verified backup/restore, not merely an older image.

## 9. Ingestion and phone/Apple access

### 9.1 Supported entry points

- Local photos, videos, recordings, optional original text; web multi-file selection.
- User exports from Meta/Looki/other apps and imports files; no dedicated SDK for every device.
- iPhone system Photos picker or Files, without requiring complete iCloud cloud-library access.
- Optional web recording with file-upload fallback for HTTPS/microphone permission limitations.
- User selects Google Photos Picker media; the Mac downloads selected items to local storage.

### 9.2 Chat input and optional archival

P1 supports pasted excerpts, original-text API, and minimal capture from authorized clients. Users select a passage; no daily all-chat import or conversation-listening daemon is required.

P2 `CHAT-02` imports manually obtained chat exports: preview conversations/dates/speakers and select scope before archival. Parse local input within limits; validate sizes, archive paths, and attachment references. Do not automatically fetch remote URLs. Recognize repeated source/version imports, preserve user/assistant/tool roles, and never turn all messages into user facts. Archive attachments only when actually provided and authorized; explain missing attachments. Reimport after deletion follows tombstones/explicit reimport policy.

Validate formats against real redacted exports. Pasting excerpts remains a fallback. Full-chat archives are retrieval material, not automatic assertions for every sentence; model/tool output remains untrusted.

### 9.3 Actual iPhone support boundary

Validate HEIC/HEIF, JPEG, MOV/HEVC, M4A, orientation, missing MIME, iCloud original-download waiting, dates, and filename changes.

Launch support guarantees the still image from a Live Photo; pairing/playback of its motion component has a separate support status. PWA/web cannot promise locked-screen bulk uploads or uniform system-share reception.

Browser restarts may require file reselection for resumption; disclose measured behavior. After upload completes, server processing continues with the phone closed.

### 9.4 Google Photos and Takeout

- Per-user OAuth; correct state, callbacks, refresh, revocation, pagination, expired URLs, video preparation.
- No promise of complete background library sync. Reusing an old Picker session does not discover future photos.
- Store media IDs, account connection, capture time, and batch; temporary Google URLs are insufficient archival data.
- Downloads may omit location or return transcoded video. Record quality limitations rather than claiming complete originals.
- Picker does not return directly transferable person names/face tags.
- P2 Takeout validates media/JSON pairing, time, location, albums, and any available person names. Names are labels, not a promise to transfer biometric models or continuous face sync.

### 9.5 Reliable upload

`batch → scope → upload session → validation → original archive → SourceItem → durable job → perception → event/index → revision/changes`

Use an authenticated upload gateway by default. Spike one mature tus or server multipart approach and one UploadSession model; do not maintain two resumable protocols at launch.

Support progress, cancellation, retries, idempotent finalization, temporary cleanup, and resumption. Show “saved” separately from “analyzed.” Never expose the object-store console just to simplify remote access.

## 10. Perception, events, coverage, and analysis budgets

### 10.1 Memory processing responsibilities

- Images: orientation, EXIF, previews, descriptions, OCR, retrievable observations.
- Audio: segmented transcription with source offsets and original retention; native audio vectors when validated.
- Video: audio/frame/segment processing and aligned previews; do not load all long media at once.
- Narration: relative time, people, events, candidate photo/recording associations.
- Events: time/location/user labels/content-based relationships with explicit uncertainty.
- Memory brief: concise sourced event lists, not formal external journal writing or invented subjective feelings.

### 10.2 Narration is memory input

If the user says, “This afternoon my spouse and I went to the beach, then had coffee; I was tired,” preserve original words, transcript, afternoon event, candidate media, and the expressed feeling.

The backend need not produce a polished journal. The assistant later composes it from evidence and writing preferences.

### 10.3 Daily coverage

- Show imported sources/counts/event intervals, missing timestamps, unprocessed and failed items.
- Distinguish no material, no connection, and queued material; none proves “no activity.”
- Briefs/API return `as_of`, `memory_revision`, range, sources, and processing coverage.
- No unsupported “92% of your whole day” claim. Upload completion may use actual byte/item denominators.
- Journal recipes disclose insufficient evidence rather than presenting a few afternoon photos as a complete day.

### 10.4 Large auto-capture collections

1. Accept, validate, and archive originals; track model analysis separately.
2. Prefer cheap local hashes, thumbnails, timestamps, approximate features, and burst/duplicate grouping.
3. Select representatives by temporal coverage, scene diversity, user stars, and narration links.
4. Show suggested analysis count, estimated costs, caps, and economical/balanced/detailed strategies.
5. Expand representatives to original groups; mark unanalyzed files and allow on-demand analysis.
6. Prioritize starred/user-selected evidence. Pause optional expensive analysis at budget limits; do not delete originals or silently change providers.

Test many near-duplicate frames alongside rare important events. Measure calls, costs, missed events. Original retention and semantic-index coverage are different metrics.

### 10.5 Job recovery

Persist ProcessingJob/attempt/input version/checkpoint in the database. An outbox or equivalent prevents committed-but-not-enqueued work from disappearing.

Support pending/running/waiting/completed/failed/cancelled and stage-specific transcription/description/event/vector reruns rather than repaying for all stages.

Recover after worker/broker restarts with idempotent retries. Deletion/revocation takes precedence over stale tasks. Set media, concurrency, temporary-space, and budget limits after real Mac measurement.

## 11. Corrections, late uploads, and forgetting

### 11.1 Unified correction

Use the same correction entry point from media, events, and search for wrong person/date/place, duplicate events, or misread assertions.

Update authoritative memory first, propagate to events/indexes/caches/derived briefs, and show propagation state. Retain originals, versions, and evidence; do not silently rewrite recordings.

Person merge/split must not merge or expose private observations; stable mappings remain traceable. Corrections cannot expand visibility.

External corrections are separate: the assistant rereads Notion/Obsidian documents and edits under authorization. OmniMemory emits changes rather than editing external pages itself.

### 11.2 Changes after late uploads

- Today's upload of yesterday's photo belongs to yesterday's event date and produces range-specific revision/changes.
- Stable cursors/object IDs and idempotent processing prevent duplicate changes.
- The assistant checks new/corrected/revoked memories since its last revision and proposes only necessary journal additions.
- If the user edited the journal, generate a patch/addition instead of rewriting the whole document.
- OmniMemory need not hold journal text or monitor Notion. A user request or authorized external automation starts the recipe.

### 11.3 Deletion and forgetting

Distinguish revoking sharing, deleting only originals, and forgetting a whole memory/event. Preview effects and trash/permanent-deletion policy.

Complete forgetting tracks originals, transcripts, segments, observations, event links, vectors, caches, and derived briefs. Hide immediately and stop related jobs, then physically clean up. Independent sources and user-confirmed corrections follow explicit policy.

All active/building indexes and retries honor tombstones. Minimum tombstones retain necessary IDs/times, never forgotten body text.

Backups may retain older versions. Explain retention/cleanup windows. Reconcile tombstones before opening restored content to queries or household access.

OmniMemory cannot guarantee removal of external journals, screenshots, downloads, or third-party copies and holds no external deletion credentials. Changes expose deletion/revocation; users may authorize the assistant to clean other tools and report each result. Users decide how confirmed formal external text is treated.

## 12. Models, embeddings, and retrieval

### 12.1 Separate capabilities

| Capability | Core use |
|---|---|
| Transcription | Timestamped audio transcription |
| MediaUnderstanding | Visible image/video content and structured observations |
| MemoryExtraction | Events, candidate person labels, narrated times, bounded evidence briefs |
| TextEmbedding | Retrieval of transcripts, OCR, descriptions, observations |
| MultimodalEmbedding | Native image/audio/video segment retrieval; P2 enhancement |
| Reranking | Rank authorized candidates |

Core interfaces exclude general chat/planning/journal-writing providers. The service's processing model is independent of whether the user's assistant is ChatGPT or Claude.

### 12.2 Practical support scope

- Keep the old Gemini text index as a migration baseline; add tested OpenAI text embeddings.
- Validate Gemini/OpenAI analysis and transcription against actual modality/timestamp capabilities. API compatibility does not prove equal audio/video support.
- Record tested model IDs, schema, prompts, and usage at release. Setup checks account availability rather than blindly selecting a moving “latest.”
- Evaluate Gemini Embedding 2 as a multimodal option. Its multi-input aggregation differs from the `001` assumption of one vector per batched string.
- EmbeddingGemma 2/Qwen3-VL and other local options are P2. Measure Mac memory, throughput, runtime support; do not assume Docker automatically accesses the Apple GPU.
- Attribute costs/concurrency by user/batch, explicitly budget real calls, and never silently send failures to another provider.

### 12.3 Retrieval pipeline

1. Authenticate and filter private/Family access.
2. Resolve dates, person labels, sources, locations, and intent with English/Chinese and timezone support.
3. Combine text vectors and existing full-text search; add media-vector candidates when justified.
4. Use interpretable fusion such as RRF, not raw-score addition across models.
5. Bound reranking, near-duplicate control, and event-to-original-segment drilldown.
6. Return evidence, intervals, and processing coverage rather than unsourced life advice.

Use the existing graph for entities/events/media/evidence. A P2 related-memory panel explains relationships and filters the whole path; no large graph editor or authoritative knowledge-graph manager.

### 12.4 Index migration and rollback

EmbeddingProfile binds model version, dimensions, normalization, task instructions, modality, segmentation/preprocessing, and distance metric. Different profiles remain separate even when dimensions match.

Build new indexes in the background, catch up incrementally, evaluate, switch atomically, and retain older versions. Queries use the matching encoder. Deletion/revocation applies to active and building indexes.

Changing embeddings reuses existing transcripts/descriptions rather than rerunning all paid vision analysis. Retain Qdrant/Postgres when they satisfy the need.

## 13. Memory API, MCP, and assistant protocol

### 13.1 Capability contract

Names below are proposed; implementation publishes the authoritative schemas.

| Tool/API capability | Behavior | Permission |
|---|---|---|
| `search_memories` | Query by text/time/person/source/scope | Read |
| `get_memory`/`get_event` | Context, segments, evidence | Read |
| `get_day_context` | Date evidence bundle and coverage | Read |
| `get_media_preview`/`get_transcript_segment` | On-demand media/transcript excerpts | Bounded, short-lived read |
| `get_changes` | Added/corrected/revoked/deleted records by scoped cursor | Read |
| `get_job` | Own task/batch state | Read |
| `ingest_memory` | Authorized text/media memory input; originals use upload sessions | Write |
| `correct_memory`/`reprocess_item` | Limited corrections or stage-specific reruns | Restricted write |
| `export_memory_bundle` | Standard JSON/Markdown/attachment manifest | Export |

**Launch-scope revision:** MCP defaults to read tools. P1 includes a separately enabled minimal `ingest_memory` text-capture tool for “remember this experience.” The MCP path accepts bounded text/provenance only. Large media uses upload sessions; arbitrary URLs/local filesystem paths are not ingestion shortcuts. Other MCP writes, including corrections/reprocessing, remain P2. Restricted web/API operations may precede them.

Read credentials cannot write. Capture requires the server capability switch, the current credential's independent `memory:write` scope (proposed name), and the user's requested scope. Client support is claimed only after tool/auth/network checks. Enabling capture does not grant deletion, correction, reprocessing, administration, or Family sharing.

### 13.2 Required response context

Return stable memory/event/source IDs, versions, event time/precision, provenance, evidence links, owner/visibility hints, processing coverage, and optional external references.

Distinguish machine descriptions, self-reports, manual corrections, and snapshots. Bound pagination, time ranges, excerpt lengths, and response size; do not send the entire library to a model.

`get_day_context` is an evidence bundle, not an instruction to write a formal journal. Keep response structure assistant-neutral.

### 13.3 Minimal MCP deployment

- MCP is a thin domain-API adapter, not a second business-logic implementation; identity/scopes are enforced server-side.
- Desktop/local assistants may use authorized private access. Cloud ChatGPT/Claude require a reachable authenticated route.
- Tailscale phone access does not prove a cloud assistant can reach home. Validate Secure MCP Tunnel or an appropriate authenticated HTTPS route.
- Test account plan, mobile client, OAuth, and tools with target accounts; model MCP support does not imply every client supports the connection.
- P1 requires protocol operation, isolation, and at least one real supported client call. Track ChatGPT/Claude separately in the support matrix; unknown is not “connected.”
- A Cloudflare Access browser login page does not replace machine-client OAuth; validate separately.
- If cloud connection is unavailable, web/local API/CLI remain usable. Never expose the database or arbitrary shell to bypass limitations.

### 13.4 Assistant capability does not expand permissions

Different assistants can access one user's authorized memory account with separately scoped/revocable credentials. A text-tool login grants no household memory access, and vice versa.

Tools expose bounded domain actions. Operator Codex handles code changes, database repair, and upgrades outside daily memory tools.

### 13.5 Minimal text capture protocol and outcome

1. Submit only the selected experience/content. “Write a journal” is not permission to archive all chats. An explicit, unambiguous “save this as private memory” authorizes execution without repeated confirmation; clarify ambiguous content/audience.
2. Validate identity, independent write scope, length, time, source fields, visibility. Supplied `user_id` never changes owner. Follow section 8.3's deduplication/transaction contract.
3. Return stable `memory_id`, revision, actual visibility, `saved`/`processing`/`ready`, and errors. Asynchronous indexing must not be described as already searchable. Index retries do not create a second original.
4. After timeout, query the operation or retry the same idempotency key. Report unsuccessful persistence honestly; do not silently redirect to Notion or replace a service result with “I remembered it” in chat.
5. Test user text, assistant paraphrases, retries, no-write credentials, unauthorized Family requests, wrong identities, and interruptions. At least one supported real client must exercise reads/opt-in capture. Unsupported ChatGPT/mobile accounts have explicit status and web-paste/API fallback.

## 14. Application recipes: text, journals, people, and health

These are external assistant workflow specifications and acceptance examples, not a new OmniMemory agent runtime, Notion adapter, or health adapter.

### 14.1 Narration to formal journal

1. User uploads narration/day media; the memory service processes/indexes it.
2. Assistant calls `get_day_context`/retrieval and reads coverage/evidence.
3. Combine actually accessible chat with existing journals, style preferences, and person profiles read directly from the selected text tool. Built-in history is not assumed to cover all daily conversations.
4. Draft while preserving expressed feelings and avoiding invented missing intervals.
5. On a save request, create/edit the selected text document with stable source links.
6. Formal text remains there. An optional external reference in memory does not require full-text copyback.

### 14.2 Narration updating a friend profile

Memory retains “this narration mentioned a birthday/job/preference.” The assistant reads the authoritative person card, checks identity/conflicts/precision, and proposes or performs the already-authorized update.

Do not invent a birthday year. “May move” is a plan, not a current-address change. Each user's “Mom” is resolved in their own context. Formal confirmation is a text-record or explicit action state, never a consequence of embedding similarity.

### 14.3 Late uploads, corrections, and external documents

Record the last memory revision and external document version. On rerun, query `get_changes`, reread current text, and update only affected content.

Preserve human paragraphs instead of rewriting whole pages. Use operation IDs/content hashes or equivalent deduplication per destination so retries do not duplicate journals/cards.

Cross-tool steps are not one transaction. If Notion saves but the optional source-reference write fails, report both and retry only the failure. Reread current text before writing. Without conditional writes, narrow edits, recheck, and surface conflicts; do not claim atomic concurrency guarantees.

### 14.4 Independent Notion/Obsidian connections

- Assistant uses an official/suitable authorized Notion tool against explicit pages/databases.
- An Obsidian vault is local files. Assistant access requires an authorized local-file/plugin/tool route; cloud chat cannot simply read the Mac.
- OmniMemory holds neither tokens nor vault write access and runs no automatic bidirectional synchronizer.
- User/assistant takes generic exports and writes the destination. Markdown download is not an Obsidian synchronization service.
- Changing assistant/text app or disabling text tools does not disable memory.
- External shared documents have their own audience. The assistant checks it before copying; OmniMemory cannot retract resulting copies.

### 14.5 Health and other sources

Assistant independently connects authorized health/calendar/email sources and combines them with memory events. Core does not implement a health database, device SDKs, standardized health metrics, diagnosis, or medical advice.

A future explicitly requested health file can be a generic time-scoped memory input with sensitive visibility and provenance. This does not create a health product or imply sharing permission.

Real adapter availability, completeness, and analysis boundaries are validated in the relevant application/tool. This plan does not claim a particular device already connects.

### 14.6 Reminders and scheduled workflows

Assistant platforms or user-selected automation runners handle journal/birthday reminders. OmniMemory exposes date pages, jobs, changes, bounded queries; it does not own full third-party reminder configuration.

Extracting a birthday does not create a reminder. External schedules require specified scope/time/channel and cannot depend on an eternally running ChatGPT conversation. Retain a manual recipe if scheduling is unavailable.

### 14.7 “Remember this experience”

Example: “I had lunch with Alex today. He plans to move to New York, and I feel sad about that.” The user then requests capture.

- Assistant calls `ingest_memory` for the selected passage with event time, quote/paraphrase semantics, chat provenance, private default. It neither updates a current address nor archives all discussion.
- Store the self-report and retrievable event. “Plans to move” remains a plan; feelings must be expressed, not invented.
- Report actual persistence state. Claude may later retrieve the same authorized memory without relying on ChatGPT's own Memory.
- Updating the friend's formal profile is a separate requested operation under 14.2, not an ingestion prerequisite.

### 14.8 “Write today's journal” and partial failure

Default: `accessible chat + OmniMemory evidence + existing formal text → assistant composition → selected text application`. No all-chat prerequisite or automatic full-journal copyback.

If the user requests both memory capture and a journal, save the selected new experience, then compose from it and other evidence. If capture fails, drafting may still proceed under the user's request, but disclose that the experience is not persisted and do not fabricate a memory ID. If the journal save fails after memory succeeds, report both outcomes and retry only the failed step. Protect human edits under 14.3.

Archive a finished document only when requested; mark `assistant_generated`/`external_document_snapshot` and lineage. It is not independent evidence. Follow 6.4 for all copying; private chat does not default to Family memory or a shared journal.

## 15. Lightweight text interface: Memory Browser

Users still need a web entry point for memory operations, not another full knowledge-note application.

### 15.1 Pages

- **Import/Record:** Files, Photos, Google Picker, optional recording.
- **Memory/Timeline:** Dates, media, events, transcripts, provenance, limited labels.
- **Search:** Memories, excerpts, evidence, without a new general chat product.
- **Review:** Person/time/transcript corrections, merge/split events, late-upload state.
- **Status:** Upload/processing, capacity, indexes, failures/retries, source coverage.
- **Settings:** Identity, household sharing, models/budgets, access, backups, exports.

### 15.2 Phone experience

Support 360–430 CSS px, mobile navigation instead of a fixed sidebar, recording/file-picker fallbacks.

PWA supports a home-screen icon/standalone mode and app-shell caching. Private media, tokens, and API results must not enter uncontrolled caches; clear user state on logout.

No new polished diary composer, contact CRM, large analytics dashboard, or interactive graph editor. Preserve/hide/mark existing pages legacy rather than deleting old content unconditionally.

### 15.3 Simple memory text input

Users enter a memory, paste a selected chat passage, or correct a transcript. Save source, time, author, revision under 8.3/13.5 and show actual private/Family target plus saved/processing/searchable state. Until grants are implemented, present private-only capture honestly. Do not expose a fictitious full-chat synchronization switch.

For curated notes, offer export/assistant evidence-bundle handoff rather than another Notion inside core.

## 16. Remote access and continuous operation

### 16.1 Default: private Tailscale access

- Authorize the Mac and both phones in Tailscale; use private Serve or equivalent.
- Expose only web/required interfaces, not SSH/database/queue/Qdrant/the whole LAN by default.
- Stable HTTPS origin, relative API paths, authorized media gateway or validated signing route.
- Configure browser OIDC issuer/redirect separately from internal JWKS access as needed; register exact Google OAuth callbacks.
- Test phone 5G/external Wi-Fi login, upload, playback, resumption, logout, expiration.
- Tailscale does not replace application identity or automatically connect cloud assistants.

### 16.2 Future Cloudflare and external storage options

Cloudflare Tunnel and Access are candidates for a future remote-access guide. The tunnel would reach the Docker Compose host. Validate access policy, application login, private caching, upload limits and resumption, media playback and seeking, and OAuth callbacks on a staging instance. Machine authentication for hosted MCP needs separate validation.

The v0.2.0 home profile uses local RustFS for media. R2 and other external S3 providers require a separate storage profile and end-to-end validation of signed uploads, playback, backup and restore. Cloudflare Workers hosting and a packaged cloud VM deployment are outside the v0.2.0 release scope.

### 16.3 Deployment packaging

- Apple Silicon macOS with Docker Desktop and Compose v2 is the primary release target. A Mac mini is recommended for an always-on host. Other compatible Apple Silicon Macs can use the same setup.
- Linux x86_64 with Docker Engine and Compose v2 has passed container-level verification as a compatibility path. Release acceptance still requires the real Mac, SSD, and phone checks.
- Record ARM64/AMD64 image support and tested environments; do not promise every NAS model.
- Production web build, managed worker/beat/auth/storage/database, health checks, restart policies.
- Pin validated dependencies/images; separate development hot reload/public port profiles.
- Mac must stay awake, online, and running services; screen may be off. Explain FileVault unlock/Docker startup after reboot rather than promising unattended power-loss recovery by bypassing OS protection.
- Recovery scans matter; process startup alone does not prove no jobs were lost.

## 17. Storage, SSD, backups, and restore

### 17.1 Data directories

- `state_directory`: Database/index/queue state, internal SSD by default.
- `media_directory`: Originals/derived media, optionally external SSD.
- `temporary_directory`: Bounded upload/transcode staging with cleanup.
- RustFS uses an explicit mount; attaching an SSD does not migrate named volumes.
- Record/validate disk or mount identity. Reject writes on missing/full/read-only/inaccessible disk instead of writing into an internal same-name directory.
- Preview migration, pause writes, copy, verify, switch, retain old disk. Do not format disks.
- User-readable date folders come from generic exports; do not manually edit object-store internals.

### 17.2 Backups

Back up consistent Postgres state, originals, corrections, grants, revisions/tombstones, and necessary configuration. Protect credentials/decryption keys separately.

Indexes/previews are rebuildable but may be backed up to reduce recovery time. A backup on the same disk is not an independent copy; NAS RAID does not replace backup.

Restore into an empty environment and verify users, private/Family visibility, original hashes, transcripts, corrections, tombstones, and rebuilt indexes. Record last success and recovery duration.

OmniMemory backups do not include the complete Notion workspace, Obsidian vault, or health account. Back those up independently. Source links are not external-system backups.

## 18. Installation, configuration, and open-source usability

### 18.1 Initial setup

1. Choose state/media/temp directories and validate the disk.
2. Create the first identity, invite the spouse, choose explicit sharing defaults once household grants are available.
3. Select processing presets, enter server-side credentials, validate capabilities/budgets.
4. Set up local access and use private Tailscale Serve for remote access.
5. Select an independent backup target and test it.
6. Show API/MCP connection instructions; authorize assistant/text tools on their own sides.

No Notion key, vault path, health key, or dual GPT desktop login is required.

### 18.2 Proposed configuration schema

This is a design schema, not a claim that the entire configuration format or commands already exist. Actual environment variables are documented alongside implemented features.

```yaml
config_version: 2
product:
  role: multimodal-memory-service
deployment:
  profile: home
  public_base_url: https://<configured-host>
paths:
  state_directory: <local-state-directory>
  media_directory: <local-or-external-media-directory>
  temporary_directory: <bounded-temporary-directory>
auth:
  provider: oidc
  enabled: true
processing:
  transcription: <validated-profile>
  media_understanding: <validated-profile>
  memory_extraction: <validated-profile>
  daily_analysis_budget: <configured-budget>
retrieval:
  strategy: hybrid
  embedding_text: <versioned-profile>
  embedding_media: <optional-profile>
  active_index_profile: <profile-id>
interfaces:
  api:
    enabled: true
  mcp:
    enabled: true
    tool_set: read-only
    text_capture_enabled: false  # Opt-in P1; credential still needs memory:write.
legacy:
  built_in_chat:
    enabled: false
  openclaw_sync:
    enabled: false
```

Use protected local files/secrets/environment injection, never frontend/public templates. Per-user OAuth tokens are connection data, not global configuration.

### 18.3 CLI and export

Improve setup/start/stop/status/doctor, backup/restore preview, upgrade checks, media migration, index rebuild/cutover/rollback, job queries, and restricted stage reruns.

EXP-01 exports standard JSON/Markdown/attachment manifests with stable IDs/provenance. No automatic vault writes or third-party editor credentials. Distinguish private/Family; temporary signed URLs are not durable citations.

Stopping preserves data; upgrading does not require wiping volumes. Destructive commands need explicit confirmation. Support clean install, existing-data migration, nondeveloper documentation, and synthetic examples.

## 19. Parallel AI implementation and launch prompts

### 19.1 Principles

Develop in parallel, integrate by dependency, and verify one release. Establish minimum shared contracts before independent work; do not wait for every small PR before starting the next capability. Use one branch/worktree per AI, bounded ownership, and one owner for each shared file.

The current user instruction authorizes implementation and PR submission. Proceed with reversible development and authorized repository writes. Production migration/deployment, protected-branch merge, public exposure, and release publication require their own authorization.

### 19.2 Execution strategy

#### 19.2.1 Workstreams

| Role | Responsibility | Boundary |
|---|---|---|
| Coordinator | Whole plan/latest repository/contracts/ownership/integration/review/progress | Verify real behavior, not just worker reports |
| A: identity/data | SEC/IAM/MIG, grants, schema/revisions/corrections/deletion | Own shared models/migration numbers; reject authoritative CRM/journal scope |
| B: ingestion/web | Phone uploads/resumption/iPhone/Picker/status/Memory Browser | Own navigation shell; no full chat/note product |
| C: memory processing | Transcripts/events/evidence/assertions/late uploads/perception/corrections | Emit memories/changes; never write formal external text |
| D: retrieval/API/MCP | Providers/profiles/evaluations/evidence API/minimal MCP | No duplicate authorization/general agent/cross-tool runner |
| E: runtime/storage | Compose/SSD/gateway/Tailscale/backups/CLI/optional Cloudflare | Coordinate deletion/restore; no text/health credentials |
| F: independent verification | Contracts/real dependencies/two users/E2E/faults/restore/recipes | Non-author review; distinguish mocks, real devices/models |

Prefer one coordinator and 4–6 bounded workers, subject to tool/host capacity. Combine workstreams when resources are limited. Separate AI sessions may follow the same task cards; never claim unavailable agents were launched.

#### 19.2.2 Shared contracts first

Define:

1. User/household/resource/event/person-label/memory IDs and scopes.
2. Common authorization; actor never comes from arbitrary model input.
3. Upload/job state, error schema, pagination, time semantics.
4. Evidence, corrections, revisions/changes/tombstones.
5. Processing/embedding capabilities, batches/modalities/usage/errors.
6. API/MCP output, stable citations, read ranges, external-copy semantics; selected-text provenance/roles/time/idempotency/actual save state.
7. Configuration, migration numbers, flags, shared-file owners, redacted fixtures.

Create a reviewable foundation, then let workers use fixtures for unfinished dependencies while recording real integration gaps. Phone and processing work need not wait for the whole foundation implementation.

#### 19.2.3 Isolated code and runtime resources

- Separate branches/worktrees; preserve user edits and never reset/clean another worker's changes.
- Single-owner integration for auth, models, migrations, config, router, root Compose, global web types, dependency locks.
- B owns navigation/shell; others coordinate UI integration rather than rewriting it concurrently.
- Isolate database, bucket, vector collection, Redis namespace, temp paths, and ports per workstream.
- Baseline fixed container names/ports must be removed or parameterized before Compose project names can isolate stacks.
- If hardware is limited, share one coordinated test stack instead of running multiple heavy stacks competing for GPU/disk.
- Tests never connect to household production databases. One designated workstream controls actual model-call budgets.
- No secrets/private media/narration/health records in tasks, logs, fixtures, status files, commits, or PRs.

#### 19.2.4 Parallel waves

| Wave | Concurrent work | Integration gate |
|---|---|---|
| W0 | A/coordinator contracts; B upload spike; C perception spike; D baseline; E disk/runtime; F fixtures | Minimum contracts and recoverable development copy |
| W1 | A identity/models; B phone ingest; C memory processing; D providers/API; E runtime/backup; F contracts/negative cases | Secure foundation; mocks isolate unfinished dependencies |
| W2 | Connect upload/storage/processing/retrieval/evidence; corrections/deletion/changes | Real dependency E2E, no authorization bypass; external recipes tested separately |
| W3 | Phones/migration/restore/evaluation/trial/docs/RC | All P0/P1 acceptance; explicit P2 support status |

Journal recipes can use fixtures in W1. External tool availability must not block independent memory processing work.

#### 19.2.5 PR and branch strategy

- PRs are coherent capabilities, such as authorization, reliable ingestion, memory processing, retrieval/API, runtime, or MCP. Multiple draft PRs may be open concurrently.
- A PR may contain related frontend/backend/tests; do not split mechanically by line count.
- Integrate foundation first; record dependency SHA/contract rather than copying it into every branch.
- Start capability branches from `develop` and target their PRs there. The coordinator keeps `develop` current and integrates dependencies before their callers.
- Keep `main` as the release baseline. Open a `develop`-to-`main` release PR after the release gates pass.
- Workers own their capability branches. The coordinator manages integration and verifies CI against the combined changes.
- Choose merge or cherry-pick consistently; avoid duplicate integration and force-pushing active branches.
- Publish updated SHA/contracts after integration and run affected checks. Flags cannot disable security checks.
- Respect repository reviews and branch protection. Treat release review and household deployment as separate decisions.
- Without remote access, keep implementing local commits/diffs and report the blocker rather than stopping independent work.

Each PR records behavior, task IDs, API/schema, permissions, migration/rollback, actual validation, and unverified conditions.

#### 19.2.6 Task card

```text
Task ID / outcome:
Owner / reviewer:
Baseline branch + SHA / worktree:
Contract version:
Owned modules / allowed files:
Shared changes and their owner:
Dependencies / blockers:
Acceptance criteria:
Required checks and fixtures:
Authorization / real-data / cloud-cost constraints:
Feature flag / migration / rollback:
Deliverables (commits / diff / authorized draft PR / evidence):
Non-goals: no general assistant, no direct PKM/health integration.
```

#### 19.2.7 Handoff and status

Maintain `docs/release/v0.2.0/{PLAN,CONTRACTS,OWNERSHIP,STATUS,DECISIONS}.md` or an established equivalent.

Record behavior, paths, SHA, contract, commands/results, config/migration, failures, next steps, and dependency availability. Leave resumable context before ending a worker session.

Public interface changes include old/new schema, callers, and compatibility policy, coordinated by the owner. Proceed on routine reversible choices; escalate materially destructive actions, missing authorization, or fundamental product ambiguity.

#### 19.2.8 Independent verification

Authors run module checks. F/non-authors review important permission/deletion/index/migration changes. Coordinator verifies actual integration; multiple successful mocks are not real E2E.

Connect login → upload → disk → job → memory → retrieval → evidence early. Assistant-to-text writes have separate acceptance and are not proof of core API completeness.

Once required checks pass, rerun only for new changes/failures/unresolved concerns. Contract/schema/auth changes trigger affected callers, restore, or two-user tests. Mark missing devices/credentials/accounts unverified.

#### 19.2.9 Scope guard

Ask whether code directly serves ingestion, persistence, processing, retrieval, authorization, or lifecycle. Note composition, comprehensive health analysis, general chat, and external scheduling belong in recipes/extensions instead of default server scope.

Convenience integrations must not silently reintroduce Notion tokens, vault writes, health SDKs, formal CRM, or bidirectional sync. Legacy preservation does not mean continued legacy expansion.


### 19.3 Coordinator launch prompt

```text
Implement OmniMemory v0.2.0 using the attached first-principles release plan.
Write all new or updated documentation, implementation notes, and PR prose in English.

Act as coordinator and integration owner. Read the whole current plan and all
applicable repository AGENTS.md instructions. Inspect the actual latest code,
branch, tests, and user changes. The historical SHA is an earlier review baseline,
not permission to discard newer work. This redesigned plan supersedes older
"Family Memory & Voice Journal" scope and backlog.

Product boundary:
- OmniMemory is the multimodal memory service: ingestion, original media,
  transcripts, observations, events, evidence, labels, retrieval, authorization,
  corrections, changes, deletion, storage, and reliable operations.
- ChatGPT/Claude/other assistants orchestrate tasks, compose journals, maintain
  current knowledge in the chosen text application, and access health/calendar/
  other sources independently.
- Notion/Obsidian are the authority for user-curated journals and knowledge.
- Do not build direct Notion/Obsidian/health connectors, a general agent runtime,
  a formal contacts CRM, or a second full note/chat product inside OmniMemory.
- Capture user-selected chat experiences as sourced text memories when requested;
  do not ingest all chats by default or treat model answers as user testimony.
- Save polished journals/plans directly in the selected text app. Do not require
  chat-first ingestion or automatic full-document writeback into OmniMemory.
- ChatGPT memory/history is not a guaranteed complete archive. Use only available
  context; no assumed daily history API. Full export importing is optional P2.
- P1 includes a separately enabled, scoped, idempotent text-only ingest MCP tool;
  other MCP writes remain P2. Keep read-only credentials unable to write.
- Existing legacy content must be preserved and exportable during migration.

Use parallel AI workers if supported, preferably one coordinator plus 4–6 bounded
workstreams from section 19.2. Give each an isolated branch/worktree, owned files,
contract version, dependencies, and acceptance criteria. Establish the minimal
shared contracts and safe migration baseline first. Develop ingestion/UI,
perception/memory, retrieval/API/MCP, deployment/storage, and tests concurrently.
Use fixtures for incomplete dependencies while keeping real integration gaps
explicit. Integrate early through coherent capability PRs, not a mandatory queue
of tiny serial PRs. Shared schema/config/router/lock files have one owner.

Implement P0 and P1 before P2. Prioritize object authorization, family isolation,
reliable ingestion, evidence retrieval, core API/MCP (read-only by default, with
separately authorized P1 text capture), corrections and lifecycle. Reuse the existing hybrid search and processing foundations. Model
adapters serve memory tasks; the user's external assistant choice is independent.

Use isolated test resources and agreed model-call budgets. Never migrate, delete,
expose, or reconfigure the home production instance without authorization for
that operation. Never put secrets, private media, or health records in logs,
fixtures, status documents, commits, or PRs. Do not bypass auth to make tests pass.

Persist contracts, ownership, status, and decisions under the release docs.
Proceed through normal reversible implementation choices. Escalate material
ambiguities or blocked access while continuing independent unblocked work.

Create local branches/commits and submit reviewable PRs as authorized by the
current user instruction. Record branch dependencies and actual validation. Respect
repository review rules. Do not merge protected branches, deploy production, or
publish a release solely because the plan describes those future operations.

Verify actual behavior. Distinguish mocks, real services, real models, phone
checks, protocol conformance, and actual ChatGPT/Claude/text-tool availability.
Do not claim account-dependent integrations work without evidence. Deliver
implemented behavior, commit references, tests, migration/rollback, blockers,
and next gates. Do not stop after producing another plan when coding is authorized.
```


### 19.4 Worker prompt template

```text
You own workstream <A/B/C/D/E/F> for OmniMemory v0.2.0.
Read applicable repository instructions, the current first-principles plan,
your task card, shared contracts, ownership, and relevant acceptance criteria.
Coordinator provides <baseline SHA>, <worktree>, <contract>, <tasks>, <allowed
files>, <dependencies>, and <reviewer>.

Implement the bounded memory-service behavior and meaningful checks in your
worktree. Preserve user changes. Coordinate shared-file/schema changes with
the owner; continue independent work while dependencies are being resolved.

Do not add direct Notion/Obsidian/health access or a general assistant/diary/CRM
application. An external recipe is documentation/validation of a client workflow,
not permission to put its credentials or orchestration inside OmniMemory.
For chat capture, follow sections 2.4–2.5, 8.3 and 13.5: selected content, accurate
provenance, private default, scoped/idempotent saves and honest saved/indexed state.
Do not assume full ChatGPT history access or auto-save every generated journal.

Use isolated data/budgets. Enforce permissions everywhere. Preserve original
records and human corrections. Do not operate on home production data or expose
services without authorization.

Deliver branch/commit references, behavior, interface/migration changes, actual
test evidence, limitations, and integration steps. Mark mocks, unavailable client
features, and untested hardware clearly. Update status/handoff so another AI can
resume. Do not publish a release or modify the shared integration branch yourself.
```

## 20. Milestones and implementation backlog

### 20.1 Milestones

| Stage | Work | Completion gate |
|---|---|---|
| M0 | Latest repository/Mac inventory, backup, contracts, baseline, ingestion/client spikes | Recoverable copy, ownership, actual constraints |
| M1 | Authentication/sharing/object authorization/revisions/migration | Two-user negative tests and explicit legacy claim |
| M2 | Runtime/SSD/backup/restore/Tailscale/durable jobs/uploads | Off-home phone ingestion and recoverable work |
| M3 | Perception/narration/events/evidence/coverage/corrections/forgetting | Original-to-correctable-memory loop |
| M4 | Providers/indexes/retrieval/API/changes/default-read-only MCP/opt-in text capture | Authorized evidence retrieval and idempotent selected-experience capture |
| M5 | Lightweight web/generic export/external recipes/optional P2 | Independent core; separately reported external outcomes |
| M6 | Phones/migration/restore/cost/retrieval evaluation/household trial/RC | All P0/P1 acceptance and release artifacts |

Security is an integration dependency. B/C/D/E/F may develop against contracts in parallel; milestones do not force every PR to start serially.

### 20.2 Issue-ready tasks

| ID | Work | Priority | Owner |
|---|---|---|---|
| REL-01 | Latest repository/home config/data/compatibility inventory | P0 | Coordinator/E |
| REL-02 | Recoverable copy/redacted samples/baseline/support matrix | P0 | E/F |
| PAR-01 | Contracts/task board/file ownership/decisions | P0 | Coordinator |
| PAR-02 | Worktree/runtime isolation and integration flow | P0 | Coordinator/E |
| SEC-01–09 | Section 7 security package | P0/P1 | A/F |
| IAM-01 | Household/grants/object authorization/scopes | P0 | A |
| MIG-01 | Legacy claim/compatibility routes/preservation/export | P0 | A/E |
| DEP-01 | Production web/single entry/managed services/beat | P0 | E |
| STO-01 | SSD mount/capacity/migration/verification | P0/P1 | E |
| OPS-01 | Consistent backups/restore/tombstone reconciliation | P0 | A/E/F |
| NET-01 | Private Tailscale/OAuth/off-home phone verification | P1 | E/B |
| CLI-01 | Setup/doctor/status/upgrade/restore commands | P1 | E |
| ING-01 | Upload batches/sessions/validation/idempotency | P1 | B |
| ING-02 | Resumption/cancellation/retries/temporary cleanup | P1 | B/E |
| ING-03 | iPhone Photos/Files/HEIC/MOV/M4A | P1 | B/F |
| ING-04 | Per-user Google Picker/download recovery | P1 | B |
| JOB-01 | Database jobs/outbox/checkpoints/stage-specific reruns | P0/P1 | C/E |
| VOICE-01 | Narration/original text/transcription/time parsing | v0.2.1 (D-24) | C |
| MEM-01 | Events/media matching/EvidenceLink/briefs | v0.2.1 (D-24) | C |
| MEM-02 | Person labels/context aliases/external references | P1 | A/C |
| MEM-03 | Sourced assertions/precision/uncertainty/correction | v0.2.1 (D-24) | C |
| QUAL-01 | Source coverage/unprocessed status/bundle as-of | P1 | B/C |
| ING-05 | Auto-capture grouping/representative analysis/budgets | P1 | B/C/D |
| COR-01 | Unified corrections/event/index/cache propagation | P1 | A/C/D |
| LIFE-01 | Delete/forget/tombstones/nonresurrection | P1 | A/C/E/F |
| AI-01 | Perception providers/capability verification/versioning | P1 | C/D |
| AI-02 | Usage/budgets/chunking/controlled fallback | P1 | C/D |
| RET-01 | Embedding profiles/new index/rollback | P1 | D |
| RET-02 | Full-text/vector fusion/Chinese/name/evidence retrieval | P1 | D |
| CHG-01 | Revisions/change cursors/late-upload incremental API | P1 | A/C/D |
| API-01 | Evidence bundles/segments/bounded queries/stable links | P1 | D |
| MCP-01 | Default-read-only MCP/identity/scopes/connection docs | P1 | A/D/E |
| CHAT-01 | Selected-chat provenance/roles/time/retrieval/changes/lifecycle | P1 | A/B/C |
| API-02 | Minimal text API/MCP/capability switch/write scope/idempotency/state | P1 | A/D |
| WEB-01 | Memory Browser/status/corrections/sharing | P1 | B |
| EXP-01 | Generic JSON/Markdown/attachment manifest export | P1 | C/D |
| APP-01 | External journal/late-upload recipe/sample bundles | P1 docs/acceptance | Coordinator/F |
| APP-02 | External person-profile update recipe/conflicts | P1 docs/acceptance | Coordinator/F |
| APP-03 | Health/other-source independent-access boundaries | P1 docs | Coordinator |
| APP-04 | Selective-chat/direct-journal recipes/partial failures/client verification | P1 docs/acceptance | Coordinator/F |
| QA-01 | Two users/integration/phones/restore/client verification | P0/P1 | F |
| PROD-01 | Household trial/operating burden/retrieval/cost metrics | P1 | Coordinator/F |
| EXT-02 | Cloudflare access configuration/verification | P2 | E |
| EXT-05 | Takeout metadata/person-name labels | P2 | B/C |
| EXT-06 | Local embedding/multimodal experiments | P2 | D |
| GRAPH-01 | Related-memory panel | P2 | B/D |
| MCP-W01 | Limited correction/reprocessing MCP writes, separate from P1 text capture | P2 | A/D |
| CHAT-02 | Manual chat-export preview/selection/archive/roles/versions | P2 | B/C/F |
| DOC-01 | Installation/privacy/restore/protocol/release notes | P1 | Coordinator/F |

APP tasks specify client workflows and conditional real validation, not a new service/synchronizer/chat app. Set S/M/L estimates and calendar timing in M0 from actual hardware and weekly capacity; AI count does not guarantee linear speedup.

## 21. Acceptance, evaluation, and product success

### 21.1 Acceptance matrix

| ID | Scenario | Pass condition |
|---|---|---|
| AC-01 | Clean Mac install | Configure/login/upload/retrieve without business-code edits |
| AC-02 | Concurrent spouses | Identity/uploads/jobs do not cross accounts |
| AC-03 | Access-denial cases | IDs/keys/search/MCP/graph/changes/exports cannot expose the other's private content |
| AC-04 | Family revocation | No residual visibility in segments/summaries/caches/indexes |
| AC-05 | Real iPhone | Explainable HEIC/MOV/M4A/time/playback/errors |
| AC-06 | External network | Tailscale HTTPS/login/Google callbacks/upload/playback pass |
| AC-07 | Interrupted uploads | Resume without duplicate ingest; explain reselection requirements |
| AC-08 | Task recovery | Worker/broker faults lose no committed jobs and do not repeat paid stages |
| AC-09 | Narrated event | Source-linked words/transcript/time/person candidates/photo associations; no forced guesses |
| AC-10 | People/assertions | User-context aliases, no false same-name merge, no invented birthday year, traceable corrections |
| AC-11 | Model capabilities | Reject unsupported input; track versions/cost; no silent external sending |
| AC-12 | Index migration | Build/catch-up/cutover/rollback with matching query encoder |
| AC-13 | SSD failure | Reject writes on missing/full disk; never write to the wrong disk |
| AC-14 | Restore/forgetting | Empty restore reconciles tombstones; jobs/old indexes do not resurrect deletion |
| AC-15 | Core boundary | Core works with no text/health credentials and OpenClaw/legacy chat disabled |
| AC-16 | Generic export | Correct scope/stable provenance/no required vault write |
| AC-17 | Time boundaries | Los Angeles/travel/midnight/DST/late uploads are correct |
| AC-18 | Untrusted content | OCR/transcripts cannot change authorization or call admin tools |
| AC-19 | Coverage | Actual sources/ranges/failures visible; no invented all-day completeness |
| AC-20 | Late changes | Stable cursor lets an assistant identify updates without overwriting human journals |
| AC-21 | Correction propagation | Relationships/segments/indexes/caches/changes converge correctly |
| AC-22 | External-copy boundary | Deletion report explains external copies; assistant cleans them only when separately authorized |
| AC-23 | Large collections | Separate full original retention from sampled analysis; budgets and stars respected |
| AC-24 | Related memories (P2) | Explainable recommendations with no unauthorized path |
| AC-25 | Memory API/MCP | Correct read scope/pagination/ranges/evidence; at least one real supported client |
| AC-26 | Application/text separation | Assistant independently accesses memory/text; no PKM/health credentials/sync daemon in core |
| AC-27 | External write failures/conflicts | Partial failures/retries do not repeat successes; preserve human text |
| AC-28 | Legacy preservation | Existing journals/chats/manual material remain readable or exportable |
| AC-29 | Selected-chat capture | Only selected content saved; correct quote/paraphrase/role/source/time; retrieve/correct/delete/export |
| AC-30 | Minimal write/privacy | Reject read-only/disabled capture; private default; no forged owner or spouse-mention sharing |
| AC-31 | Retry/state | No duplicate on timeout retry; honest index state; conflicting key rejected; original survives index fault |
| AC-32 | Journal without chat-first import | Accessible chat/evidence can compose directly; no extra full copy; citations do not add independent evidence |
| AC-33 | History/client limits/partial outcomes | No all-chat access claim; explicit fallback; report each memory/journal result and retry only failures |
| AC-34 | Manual chat archive (P2) | Real redacted format preview/selection/dedup/roles; no model-as-user facts; safe parsing/access/reimport-after-delete |

Actual Notion/Obsidian execution for AC-26/27/32/33 requires authorized tools/test destinations. Fixtures/contracts may pass without accounts, but real writes remain unverified; do not claim all-client integration.

### 21.2 Retrieval and model evaluation

Build 50–100 actual questions: Chinese/English, exact names/places, visual details, recordings, dates, cross-event queries, and no-answer cases. Measure Recall@K/nDCG, source correctness, permission/time constraints, P50/P95, cost, index size, batch throughput.

New default models must show reproducible value or sensible cost advantage against the current baseline, not only vendor benchmarks. Read APIs may return candidates without long generated answers. Evaluate retrieval separately from assistant writing.

### 21.3 Product success measures

| Dimension | Measurement/target |
|---|---|
| Daily active effort | Measure selection/confirmation separately from narration/waiting; aim for routine import around one minute, fix real thresholds after M0 |
| Memory correctness | Transcript/time/person errors/missing sources; corrections decrease and persist |
| Real retrieval | Two-week actual questions find correct photos/audio segments/events; report by query/evidence type |
| Independent spouse use | Login/upload/find/correct/share without on-site maintenance coaching |
| Cost/maintenance | Predictable per-user media growth, analysis cost, index size, backlog, maintenance time |
| External journal experience | Separately measure editing burden/human-text preservation/tool failures; not memory-service writing quality |
| Replaceability | Changing assistants or omitting text tools does not rebuild the archive or permissions |

Metrics aggregate locally by default. No automatic private-body analytics upload. Model count, page count, or graph-node count is not product success.

## 22. Release gates, risks, and open validation

### 22.1 Release stages

- **Alpha:** Security foundation, first user's phone ingestion/search, recovery, Tailscale, using development copies.
- **Family beta:** Both phones, share/revoke, narration, late uploads, corrections, disk failure, recoverable backups. Record at least two weeks of real usage where practical.
- **RC:** Existing-data upgrade/restore rehearsal, real dependencies/devices, cost/retrieval comparison, MCP matrix.
- **Release:** All P0/P1 acceptance, known external limits, migrations/rollback/docs/locked images. Tags/publication/production deployment are separately authorized actions.

### 22.2 Risks and controls

| Risk | Control |
|---|---|
| Memory service becomes an all-purpose app again | Sections 4/19.2.9 scope review; no external credentials in core |
| Several person profiles overwrite each other | One authoritative text location; sourced claims/current knowledge separated; no bidirectional sync |
| Generated content corroborates itself | Explicit derived lineage; never independent evidence |
| All-chat accumulation/history-coverage assumptions | Selective capture, accessible-range disclosure, optional separate archival |
| Capture becomes arbitrary write access | P1 bounded text, default read-only, independent scope, no model-selected owner |
| Missing graph/changes/summary authorization | Common checks on every path; two-user denials block release |
| Cloud assistant unavailable | Real client tests/support matrix/web/private-API fallback |
| Several AIs edit shared files/data | Worktrees/single owner/test namespaces/independent review |
| Jobs/backups resurrect forgotten content | Tombstones/cancellation/restore reconciliation |
| Auto-capture cost runaway | Local grouping/representative analysis/budgets/stage reruns |
| Legacy feature/data loss | Preservation/export/compatibility period; no automatic wipe |
| Private content copied across tools | Destination-audience checks; explain copies cannot be retracted by the memory service |

### 22.3 Confirm during implementation without blocking defaults

1. Actual Mac mini/RAM/disks/Docker paths/current code.
2. Daily/weekly media volume, long audio/video duration, acceptable processing wait.
3. Household sharing defaults and external text destination audiences.
4. Verify private Tailscale access from both household phones over cellular.
5. Processing budget/privacy and whether local inference is a hard requirement.
6. Notion, Obsidian, or explicit per-document responsibilities; no assumption both must synchronize.
7. Account/MCP/mobile/local-vault tool support in actual assistants.
8. Backup target/retention/offsite copy/recovery window.

Add local models, device adapters, health files, or specific synchronizers only for demonstrated needs and after evaluation; keep them optional and review boundaries again. Native apps, automatic video vlogs, health platform, and complete PKM are not v0.2.0 commitments.

## 23. References and evidence

### Repository baseline

- [Repository](https://github.com/gozhiyuan/omnimemory)
- [Reviewed commit](https://github.com/gozhiyuan/omnimemory/commit/58b4081fd02fb722185d7d0f821262ea89bd4564)
- [Storage routes](https://github.com/gozhiyuan/omnimemory/blob/58b4081fd02fb722185d7d0f821262ea89bd4564/services/api/app/routes/storage.py)
- [Authentication](https://github.com/gozhiyuan/omnimemory/blob/58b4081fd02fb722185d7d0f821262ea89bd4564/services/api/app/auth.py)
- [Data models](https://github.com/gozhiyuan/omnimemory/blob/58b4081fd02fb722185d7d0f821262ea89bd4564/services/api/app/db/models.py)
- [Upload interface](https://github.com/gozhiyuan/omnimemory/blob/58b4081fd02fb722185d7d0f821262ea89bd4564/apps/web/components/UploadManager.tsx)
- [Embedding implementation](https://github.com/gozhiyuan/omnimemory/blob/58b4081fd02fb722185d7d0f821262ea89bd4564/services/api/app/vectorstore.py)
- [Hybrid retrieval/reranking](https://github.com/gozhiyuan/omnimemory/blob/58b4081fd02fb722185d7d0f821262ea89bd4564/services/api/app/rag.py)
- [Compose baseline](https://github.com/gozhiyuan/omnimemory/blob/58b4081fd02fb722185d7d0f821262ea89bd4564/docker-compose.yml)
- [Historical CI run](https://github.com/gozhiyuan/omnimemory/actions/runs/21773418829)

### Official documentation and primary project materials

- [Google Photos API changes](https://developers.google.com/photos/support/updates)
- [Google Photos Picker media fields](https://developers.google.com/photos/picker/reference/rest/v1/mediaItems)
- [Google Photos downloads/metadata limitations](https://developers.google.com/photos/picker/guides/media-items)
- [Google face labels/account privacy](https://support.google.com/photos/answer/6128838)
- [Takeout parsing in immich-go](https://github.com/simulot/immich-go/blob/main/docs/technical.md)
- [Apple Photos picker](https://developer.apple.com/documentation/photokit/selecting-photos-and-videos-in-ios)
- [iCloud Photos deletion/mobile backup boundary reference](https://docs.immich.app/features/mobile-app/)
- [Gemini embeddings/Embedding 2 aggregation](https://ai.google.dev/gemini-api/docs/embeddings)
- [Gemini Embedding 2 model](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/gemini/embedding-2)
- [OpenAI embeddings](https://developers.openai.com/api/docs/guides/embeddings)
- [Local multimodal EmbeddingGemma](https://ai.google.dev/gemma/docs/embeddinggemma/multimodal-embeddinggemma-with-sentence-transformers)
- [Qwen3-VL Embedding/Reranker](https://github.com/QwenLM/Qwen3-VL-Embedding)
- [Qdrant hybrid/multistage queries](https://qdrant.tech/documentation/search/hybrid-queries/)
- [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve)
- [Tailscale access control](https://tailscale.com/docs/features/access-control)
- [Cloudflare Tunnel](https://developers.cloudflare.com/tunnel/)
- [Cloudflare Access for self-hosted apps](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/self-hosted-public-app/)
- [Cloudflare Workers limits](https://developers.cloudflare.com/workers/platform/limits/)
- [ChatGPT remote connections](https://learn.chatgpt.com/docs/remote-connections)
- [ChatGPT computer use](https://learn.chatgpt.com/docs/computer-use)
- [Custom MCP availability/setup](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt)
- [Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)
- [Notion authorization](https://developers.notion.com/docs/authorization)
- [Notion page updates](https://developers.notion.com/reference/patch-page)
- [Obsidian data storage](https://obsidian.md/help/data-storage)
- [Logseq](https://github.com/logseq/logseq)
- [Docker Compose production](https://docs.docker.com/compose/how-tos/production/)
- [Docker Compose secrets](https://docs.docker.com/compose/how-tos/use-secrets)
- [GitHub push protection](https://docs.github.com/en/code-security/how-tos/secure-your-secrets/prevent-future-leaks/enable-push-protection)

Service availability, model IDs, account plans, and client capabilities change. Verify official documentation and target accounts during implementation/release. Distinguish observed baseline behavior, target design, and unverified experiments.

### Boundary design and chat provenance

- [ChatGPT Memory limits](https://help.openai.com/en/articles/8590148-memory-in-chatgpt)
- [ChatGPT history/data export](https://help.openai.com/en/articles/7260999-exporting-your-chatgpt-history-and-data)
- [Notion MCP: assistants connect directly](https://developers.notion.com/docs/mcp)
- [Obsidian local storage/external edits](https://obsidian.md/help/data-storage)

These role/authority boundaries are project design decisions. References do not prove every account, phone, or connection has been tested.
