# Assistant recipes (APP-01 to APP-04)

These are workflows for an assistant (ChatGPT, Claude, or another MCP client)
that connects to OmniMemory and, separately, to your text tools. OmniMemory
supplies evidence; it never writes to Notion or Obsidian and holds no
credentials for them.

## 1. "Write today's journal" (APP-01)

1. Call `get_day_context(day, timezone_name)`. Read `sources`, `text`, and
   `coverage`; keep `change_cursor`.
2. If `coverage.unprocessed > 0`, say so in the draft ("3 recordings are
   still being analyzed"). Never describe a whole day from a few photos.
3. Write the journal in the user's chosen app, citing source IDs where the
   app allows. Machine descriptions are leads, not facts; prefer the user's
   own words (`content_form: user_quote`).
4. Later ("I uploaded the evening photos"), call `get_changes(after=cursor)`
   and propose additions. Never overwrite text the user edited by hand.

**Partial failure:** if the journal write fails, report it and retry only
the write. Reading evidence again is safe; saving text again is safe only
with the same `idempotency_key`.

## 2. "Update Mia's profile" (APP-02)

1. Search with the user's own name for the person (aliases from
   `/memory/people` are expanded automatically).
2. Present what was found with dates and sources, and what conflicts with the
   current profile (an old recording is history, not the current job).
3. Write only what the user confirms, to the profile in their text app.
   OmniMemory keeps the evidence; the profile stays the authority.

## 3. Health, calendar, and other sources (APP-03)

Connect those tools to the assistant directly. OmniMemory does not import or
store health data. When combining them, label which statement came from which
source, and do not save health details into OmniMemory unless the user asks.

## 4. "Remember this" from a chat (APP-04)

1. Save only what the user selected, with `ingest_memory` (needs
   `mcp.text_capture_enabled` and `text.capture_enabled` in `omnimemory.yaml`, and a key with
   `memory:write`).
2. Set `content_form` honestly: the user's words are `user_quote`; your
   summary is `assistant_generated` with `author_kind: assistant` and
   `source_kind: chat_excerpt`. Never present your paraphrase as a quote.
3. Use a new `idempotency_key` per selection, and the same key on retry. A
   409 means that key was used for different text; a 410 means the user
   deleted it, so do not re-save without asking.
4. Do not claim access to the user's full chat history; you only have this
   conversation.
5. Report each outcome separately: "Saved to memory: yes. Journal updated:
   failed, retrying." A save that returned `status: ready` is durable even if
   the journal write fails; retrying with the same `idempotency_key` returns
   `replayed: true` and the same `memory_id`, never a second memory.
