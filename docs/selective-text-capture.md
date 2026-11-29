# Selective text memory capture

OmniMemory stores a user-selected experience and its provenance. A text memory
may come from a typed note, a selected chat excerpt, or an explicitly labeled
assistant/tool response. It does not subscribe to the user's ChatGPT account,
read all past chats, or synchronize a Notion workspace or Obsidian vault.

This implementation is a bounded first release slice. Text records use
`text_memories` and `text_memory_revisions`, separate from existing media records.
They do not fabricate a `SourceItem.storage_key` or call an external model.
Existing media search/timeline routes continue to return their existing media
records; text search and changes are exposed through the endpoints below. A
unified media/text timeline, family grants, embeddings for these text records,
and full chat-export importing remain separate release work.

## Enable writes

Apply database migrations before using the new routes:

```bash
cd services/api
uv run python -m app.db.migrator
```

Set `text.capture_enabled: true` in `omnimemory.yaml` to permit text writes. The
default is false. `text.capture_max_chars` can lower the 20,000-character request ceiling.
All content-bearing fields, search ranges, page sizes, and provenance lists have
explicit bounds. Unknown request fields are rejected.

Normal authenticated users retain their own application permissions. Delegated
API keys need `memory:write` for capture, `memory:correct` for correction, and
`memory:delete` for deletion; reading requires `memory:read`. Historical `read`
and broad `write` capabilities remain compatible. A capture-only key cannot
correct or delete records. A read-only key cannot write when capture is enabled.
Turning writes off does not hide existing records.

The initial implementation only accepts `visibility: "private"`. It rejects
family visibility until the unified grant model is implemented. Mentioning a
spouse or another person does not confer access. The authenticated identity owns
the record; there is no caller-controlled `user_id` field.

## Save selected content

`POST /memory/ingest` accepts:

```json
{
  "idempotency_key": "capture-2026-11-28-example-1",
  "content": "Today I met Alice. I felt happy to see her.",
  "source_kind": "chat_excerpt",
  "content_form": "user_quote",
  "author_kind": "user",
  "source_app": "ChatGPT",
  "conversation_ref": "optional-platform-conversation-id",
  "message_ref": "optional-platform-message-id",
  "occurred_at": "2026-11-28T13:00:00-08:00",
  "occurred_timezone": "America/Los_Angeles",
  "time_precision": "minute",
  "visibility": "private"
}
```

Omit `occurred_at` when the event time is unknown; `time_precision` then defaults
to `unknown`. The server records `captured_at` separately. Known event timestamps
must include an explicit UTC offset and an explicit `day`, `minute`, or `second`
precision. The server does not infer what "today" means from raw prose.

`source_kind` is `user_text` or `chat_excerpt`. `content_form` distinguishes:

| Form | Author | Meaning |
| --- | --- | --- |
| `user_quote` | `user` | Submitted original user wording |
| `user_paraphrase` | `user` | A user-provided account, not a verbatim quote |
| `assistant_generated` | `assistant` | Generated or assistant-rephrased content |
| `tool_output` | `tool` | Content produced by a tool |

Assistant/tool content must be a `chat_excerpt`. The server checks that author
and form agree. It cannot independently verify that a caller truthfully labeled
the source, so clients must preserve original authorship. User approval to save
an assistant-generated paragraph does not turn that paragraph into a user quote
or independently verified fact.

Optional `source_url`, `conversation_ref`, and `message_ref` are provenance only.
Source URLs must be HTTP(S) and are never fetched. A link does not grant access to
the original conversation. `on_behalf_of` describes a speaker without changing
ownership. `derived_from` can reference up to 20 existing, undeleted text memories
owned by the caller. Other owners' source IDs are rejected without revealing
whether those sources exist.

The response includes `memory_id`, immutable `original_content`, current
`content`, `provenance`, event/capture/update timestamps, `revision`, `visibility`,
`status: "ready"`, and `replayed`. `ready` means the committed record can be read
and searched through this SQL text API; it does not claim media processing,
vector indexing, or model analysis has occurred.

Use one operation key for all retries of the same normalized request. A repeated
request returns the same memory and current revision with `replayed: true`.
Different content or provenance with the same owner/key returns HTTP 409. The
same key is independent across owners. A key belonging to a deleted record
returns HTTP 410, so an old retry cannot silently resurrect erased text.

## Read, search, correct, and delete

| Endpoint | Request | Result |
| --- | --- | --- |
| `GET /memory/items/{memory_id}` | Owned UUID | Current record and original text |
| `POST /memory/items/search` | `query`, `limit`, optional `cursor`, `occurred_after`, `occurred_before` | `memories`, `next_cursor` |
| `GET /memory/changes` | Integer `after`, bounded `limit` | Metadata-only `changes`, `next_cursor`, `has_more` |
| `GET /memory/items/{memory_id}/revisions` | Optional `after_revision`, bounded `limit` | Original/corrected snapshots and `next_after_revision` |
| `PATCH /memory/items/{memory_id}` | `expected_revision`, `content`, optional `reason` | Corrected current record |
| `DELETE /memory/items/{memory_id}` | Required `expected_revision` query parameter | `memory_id`, new `revision`, `status: "deleted"` |

Search defaults to the latest 20 records, with a maximum page size of 50. It uses
PostgreSQL full-text matching plus an escaped substring match for CJK names and
literal symbols. Empty query lists recent records. Event-time filters exclude
records with unknown event time. Search ordering is capture time and UUID;
opaque cursors implement keyset pagination. They are not snapshot isolation if
records are corrected/deleted between requests.

A correction preserves original wording and provenance, appends a revision, and
changes the searchable current content. Stale `expected_revision` returns HTTP
409 instead of overwriting another edit. Replaying an original ingest operation
after correction returns the corrected current record, without undoing the edit.

Deletion erases the original/current text, provenance, event time, and all stored
revision snapshots for that record. It retains minimal operation fingerprints,
IDs, revision numbers, and timestamps as tombstone/change metadata. Reads,
search, and revision bodies no longer expose it. Deletion is logical at the
application/database layer; earlier database backups and external copies need
their respective retention/deletion processes. Separately saved derived records
are independent records and are not automatically deleted by this endpoint.

Every operation filters by authenticated owner. Unknown, deleted, and other
owners' records return the same HTTP 404 on ordinary record endpoints. The change
feed contains no content bodies. Owner writes acquire a transaction-held user
row lock before allocating sequence IDs, preventing a per-owner cursor from
skipping an earlier uncommitted write.

## Assistant workflow

When asked "save this experience", submit only the selected material and report
the actual API result. If the tool is unavailable or saving fails, do not claim
that it was saved and do not silently substitute a Notion write.

When asked "write today's journal", combine accessible conversation content,
OmniMemory evidence, and existing notes, then save the formal journal in the
user's chosen text application. Saving all chats first is unnecessary, and the
finished journal does not automatically flow back into OmniMemory. If the user
requests both memory capture and journal saving, report their results separately
and retry only failed steps. Do not invent a memory ID when capture fails.

ChatGPT's own history/memory is not a guaranteed complete daily archive. A real
ChatGPT/Claude account, its tool permissions, and remote connectivity must be
verified separately from this API's tests.

## Validation

Unit/route checks:

```bash
PYTHONPATH=services/api pytest services/api/tests/test_text_memories.py
```

Real PostgreSQL checks require an explicitly selected disposable database:

```bash
OMNIMEMORY_TEST_DATABASE_URL='postgresql+asyncpg://test:test@localhost:5432/test' \
  PYTHONPATH=services/api pytest services/api/tests/integration/test_text_memories_postgres.py
```

Each integration test creates a unique schema, applies the actual text-memory
migration, and drops only that schema. Without the environment variable, these
checks are explicitly skipped. They cover concurrency, idempotency, source
roles, owner isolation, CJK/literal search, pagination, corrections, deletion,
and change-feed cursors. They do not prove a particular phone or cloud assistant
can connect to a home Mac.
