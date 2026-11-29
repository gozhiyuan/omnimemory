# v0.2.0 validation plan (QA-01, PROD-01)

Automated evidence comes from CI on each PR. This sheet covers what only
real hardware, accounts, and use can show. Record date, device, version, and
result for every row; a skipped row is not a pass.

## Before starting

For a clean installation and synthetic test, start with the [step-by-step
Mac mini setup](../../mac-mini-setup.md). If you are rehearsing an upgrade
with existing data, run these checks on a copy:

1. `python -m app.scripts.inventory > inventory-before.json` (REL-01)
2. `omni home backup` and `omni home verify <path>` (REL-02)
3. Restore that backup into a scratch environment (`omni home restore`) and
   confirm counts match the inventory.

## Acceptance checks needing real devices or accounts

| AC | Check | Result |
|---|---|---|
| AC-01 | Clean Mac install using the [step-by-step Mac mini setup](../../mac-mini-setup.md), followed by sign-in, upload, and search | |
| AC-02/03 | Two spouses on two phones: uploads, search, MCP, export never show the other's private records | |
| AC-04 | Share a photo, see it on the other phone; stop sharing; it disappears from timeline, search, and download | |
| AC-05 | iPhone HEIC, Live Photo, MOV, Voice Memo M4A: upload, times, playback, analysis | |
| AC-06 | Off-home over cellular with Tailscale: sign in, upload, play, Google Photos callback | |
| AC-07 | Large video over a switching connection resumes without a duplicate item | |
| AC-08 | Stop the worker or Redis mid-processing; restart; every job completes once | |
| AC-13 | Unplug the media SSD: startup and backups refuse; nothing is written to the internal disk | |
| AC-14 | Restore an older backup with newer tombstones: forgotten items stay forgotten | |
| AC-17 | Travel and DST: a photo at 23:30 local on the DST day lands on the right day | |
| AC-25 | At least one real assistant client lists tools and reads a day bundle | |
| AC-27/33 | Journal recipe with a forced text-tool failure: memory save and journal write reported separately | |

## One-day household walkthrough

Use an isolated home project, two test accounts, an empty media directory,
and a private Notion test page. Record the commit, device and app versions,
local date and timezone, and the result of each step.

1. **Phone to storage.** Follow the [home setup](../../home-runtime.md) and
   [Tailscale guide](../../remote-access.md). On the Pixel, turn off Wi-Fi and
   leave Tailscale connected. Upload a photo of a made-up receipt and a short
   voice memo that names a fictional restaurant. Record when upload starts,
   when the browser reports the batch queued, and when the items are
   searchable. The first interval measures transfer, the second processing.
   For AC-07, repeat with a multi-part video, switch from Wi-Fi to cellular
   mid-upload, resume if prompted, and verify exactly one playable item.
2. **Media to evidence.** In Processing, check that the items complete.
   Then check their analysis or transcript in the timeline. The worker can
   refresh timeline highlights as episodes are updated. Check that separately
   from the MCP day lookup, which returns source evidence and coverage.
   To isolate recall from media recognition, also save a private text memory
   with an explicit event date and a different test-only phrase.
3. **Evidence to local assistant.** Enable MCP in `omnimemory.yaml`,
   restart, and give local Codex or Claude Code a `memory:read` key from the
   first test account. Ask it to call `get_day_context` for the fixture date
   with `America/Los_Angeles` and answer “Where did I eat that day?” without
   supplying the restaurant name in the prompt. Expect the name, evidence
   IDs, and a coverage note. Try the same query as the second account and for
   an empty date. Expect no private evidence and no invented answer. See
   [client setup](../../mcp-clients.md).
4. **Evidence to journal.** Connect Notion separately in the local assistant
   and ask for a draft with the evidence IDs. After approving the draft, have
   it write to the one test page and verify the result in Notion. If you also
   test private text capture, enable its two feature switches and use a test
   credential with `memory:read` and `memory:write`. Reuse the memory
   operation key on retry and check the target Notion page before retrying
   an uncertain journal write. Verify that there is one journal entry and
   one selected memory. Record the memory save and journal write as
   separate outcomes. See [assistant recipes](../../recipes/assistant-recipes.md).

## Hosted ChatGPT pilot

The hosted ChatGPT path is a separate milestone ([D-25](DECISIONS.md)).
Record these outcomes separately from the household release checks.

| Test | Pass condition |
|---|---|
| ChatGPT Sites with fake data | Install a personal read-only plugin with one day lookup returning a fictional restaurant and a unique source marker. From a fresh regular Chat on Android, explicitly mention the plugin and ask for the date without including the marker. Pass when a tool call returns the marker. Record Chat and Work separately if both are tried. |
| Live read on Android | After the surface test passes, connect the plugin to an authenticated staging OmniMemory API with a read-only identity. Repeat with the uploaded fixture and the empty date. Verify isolation using a second independently authorized plugin connection, or record the second-account result at the API and leave hosted household validation open if the plugin is unavailable to that account. |
| Plugin selection | Once explicit invocation works, repeat “Where did I eat last night?” without the mention. Record whether Chat calls OmniMemory, uses another authorized source, or needs an explicit mention. |
| ChatGPT journal write | Test a write-capable Notion connection separately. Pass when an approved change lands on the named test page and replay creates no duplicate. OpenAI documents the built-in Notion connection for search and read. |

The phone's Tailscale session covers browser access to the Mac. The hosted
plugin needs its own authenticated route to staging. Start with the
[Sites plugin guide](https://help.openai.com/en/articles/20001547-hosting-a-plugin-with-chatgpt-sites)
and [Notion connection documentation](https://help.openai.com/en/articles/12532955-notion-app-and-setup-in-chatgpt).

## Two-week household trial (PROD-01)

Record weekly:

- Minutes spent selecting and confirming imports, separate from waiting.
- Questions asked and whether the right photo or recording was found
  (aim for 50 real questions in Chinese and English, including no-answer
  cases).
- Corrections made, and whether any came back after reprocessing.
- AI spend (`/settings/ai-budget`), index size, processing backlog.
- Minutes of maintenance, and anything the second spouse needed help with.

Release when every P0/P1 row above has a recorded pass or an accepted,
documented limit.
