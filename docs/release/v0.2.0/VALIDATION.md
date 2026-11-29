# v0.2.0 validation plan (QA-01, PROD-01)

Automated evidence comes from CI on each PR. This sheet covers what only
real hardware, accounts, and use can show. Record date, device, version, and
result for every row; a skipped row is not a pass.

## Before starting

1. `python -m app.scripts.inventory > inventory-before.json` (REL-01)
2. `omni home backup` and `omni home verify <path>` (REL-02)
3. Restore that backup into a scratch environment (`omni home restore`) and
   confirm counts match the inventory.

## Acceptance checks needing real devices or accounts

| AC | Check | Result |
|---|---|---|
| AC-01 | Clean Mac install with `omni setup` and `omni home upgrade`; sign in; upload; search | |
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
