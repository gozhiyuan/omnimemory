# Assistant recipes (APP-01 to APP-04)

OmniMemory supplies source evidence. An assistant uses that evidence to draft or update text in a separate journal app. Keep the journal app authorization in the assistant and approve the journal destination before writing.

## Recommended first setup

For **Mac mini + Tailscale + Gemini + Codex + Notion**, follow the
[step-by-step setup](../mac-mini-setup.md). The steps below show the
Claude Code alternative. The [architecture diagram](../../README.md#architecture)
shows which component owns each part.

1. **Start the home stack.** Use an Apple Silicon Mac, Docker Desktop, and the [home setup guide](../home-runtime.md). Use the internal disk for a few synthetic files or configure the media SSD if it is ready. Use your existing OIDC provider, or set up Authentik separately with a public PKCE client. Give each person their own login. Test the web app on the phone over [private Tailscale HTTPS](../remote-access.md).
2. **Verify Gemini processing.** Put a dedicated Gemini API key in `.env.home`. In `omnimemory.yaml`, use a Gemini model that your API project can call for each of photo, audio, and video analysis. A working project can start with the repository's configured models. New projects can have restricted access to Gemini 2.5 models. Check availability before importing personal media. If you use a replacement, verify the spend table and run the [synthetic evaluation](../ai-evaluation.md) before relying on estimated budgets. Keep the existing embedding profile if it works. Use the [index migration guide](../embedding-profiles.md) if you change it.
3. **Connect Claude Code.** Run the client on the Mac or another computer on your tailnet. Set `mcp.enabled: true` in `omnimemory.yaml`, restart the home stack, and use a key with `memory:read` from your own account. Follow [MCP client setup](../mcp-clients.md) and use `/mcp` in Claude Code to check the connection. If testing "remember this", separately enable text capture in the app and MCP, then use a key with the additional `memory:write` scope.
4. **Choose one journal destination.** Start with a private Notion test page. Add Notion to Claude Code, then use `/mcp` in Claude Code to complete Notion OAuth. Use a test workspace or an account whose accessible content matches the intended test. OmniMemory does not receive the Notion credentials. [Notion MCP setup](https://developers.notion.com/guides/mcp/get-started-with-mcp)

   ```bash
   claude mcp add --transport http notion https://mcp.notion.com/mcp
   ```

5. **Run one test day.** Upload a test photo and voice memo from the phone. Confirm they finish processing and are searchable. Ask Claude Code to read that day from OmniMemory, draft a short journal with source IDs and coverage notes, then write it to the named Notion test page after you approve it. Check the finished page. Repeat the read with a key from the second household account to verify that private evidence is excluded. Record your results in the [validation checklist](../release/v0.2.0/VALIDATION.md).

**Obsidian alternative.** Choose Obsidian if you want a local Markdown journal. Have Claude Code write the approved draft to one test folder in the vault. The same Gemini, OmniMemory, and MCP setup applies. Pick one authoritative destination for each journal.

**ChatGPT option.** Use your ChatGPT conversation for drafting by manually pasting the OmniMemory evidence you want to share. You can paste the finished draft into Notion or Obsidian. Direct hosted access to OmniMemory is a separate milestone, as described in the [MCP client matrix](../mcp-clients.md). The manual workflow also lets you copy a selected ChatGPT excerpt into OmniMemory when you want to preserve it as original memory.

Provider reference for new projects: [Google's Gemini 2.5 access note](https://discuss.ai.google.dev/t/subject-gemini-api-all-models-return-no-longer-available-to-new-users-404-despite-active-billing/178572/2) and the [Gemini model catalog](https://ai.google.dev/gemini-api/docs/models).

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
