# AI budgets and supported formats

## Monthly AI budget

Set a personal limit in Settings with `PUT /settings/ai-budget` and
`{"budget_usd": 5}`. `AI_MONTHLY_BUDGET_USD` sets the default
for everyone; leaving it unset means unlimited. Spend is the sum of recorded
model costs (`ai_usage_events.cost_usd`) in the current UTC month.

When the limit is reached:

- New uploads are still stored, deduplicated, previewed, and dated. Only paid
  analysis (VLM, OCR, transcription, chunk understanding, embeddings) is
  skipped.
- The item's status becomes `paused` with an explanation. It is not failed.
- Providers are never switched silently and originals are never deleted.
- The daily `budgets.resume_paused` task re-queues paused items once you are
  under budget again (a new month or a higher limit). `POST
  /timeline/items/{id}/reprocess` resumes one item immediately.

`GET /settings/ai-budget` returns `budget_usd`, `spent_usd`, `paused`, and
`paused_items`. Costs are estimates from provider token counts and the
built-in price table (list prices checked 2026-11-29; audio input and thinking
tokens priced as billed), and may differ from the provider's invoice. OpenAI
embeddings count toward the budget like Gemini calls.

## Supported input formats

Checked at ingest; anything else returns HTTP 415 listing the supported
types. A missing content type is accepted and identified during processing.

| Item type | Formats |
|---|---|
| photo | JPEG, PNG, HEIC/HEIF (iPhone), WebP, GIF, TIFF, BMP, AVIF |
| video | MOV (iPhone), MP4, M4V, MPEG, WebM, 3GP, AVI |
| audio | M4A/AAC (iPhone Voice Memos), MP3, WAV, OGG, FLAC, WebM, 3GP, AMR |
| document | PDF, plain text, Markdown |

Video and audio are decoded with ffmpeg, and audio is re-encoded into
segments before any model sees it.

## Not verified

Live Photos are two files (HEIC plus MOV) and are ingested as separate items.
Real iPhone exports and the Photos and Files share sheets have not been
tested.
