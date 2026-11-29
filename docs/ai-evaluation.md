# Evaluating AI quality, latency and cost

`app.scripts.ai_eval` sends six synthetic fixtures through the same analysis
calls and prompts the pipeline uses, and reports, per fixture:

- whether the call succeeded and returned valid JSON (the pipeline needs it);
- which expected facts appeared in the output (for example the café receipt
  total, the time in a voice memo, the child's name in Chinese);
- latency, input and output tokens, and estimated cost;
- per media type, the average cost and a projection per 1,000 items.

| Fixture | What it checks |
|---|---|
| `photo_market_en.jpg` | Scene and sign text (English) |
| `photo_birthday_zh.jpg` | Chinese text in an image: 生日快乐，米娅！6 岁 |
| `photo_receipt.jpg` | Reading a receipt: items and total |
| `video_picnic.mp4` | Video with on-screen text and spoken narration |
| `audio_voice_memo_en.m4a` | English voice memo with a day and time |
| `audio_voice_memo_zh.m4a` | Mandarin voice memo |

The fixtures are generated (`eval/make_fixtures.sh`, macOS `say` voices and
ffmpeg) and committed, so no personal media is involved.

## Running it

```bash
cd services/api
uv run python -m app.scripts.ai_eval --dry-run --max-usd 0.01     # no key: checks the harness
uv run python -m app.scripts.ai_eval --max-usd 0.50 --out eval-report.md --json eval-report.json
uv run python -m app.scripts.ai_eval --max-usd 0.50 --language zh --out eval-report-zh.md
```

In the home runtime: `docker compose -f compose.home.yml exec api /app/.venv/bin/python -m app.scripts.ai_eval --max-usd 0.50`.

On a clean checkout, settings validation still requires `REDIS_URL` and
`QDRANT_URL`. A dry run accepts loopback URLs with no servers running:

```bash
REDIS_URL=redis://127.0.0.1:6379/0 QDRANT_URL=http://127.0.0.1:6333 \
  uv run python -m app.scripts.ai_eval --dry-run --max-usd 0.01
```

- `--max-usd` is required. Spending is checked before every call and the run
  stops once the recorded estimate reaches the cap. The last call may exceed
  the estimate. Paid runs refuse models without prices and stop when a call
  has no usage or cost data.
- Use a dedicated key, and set a budget alert or cap on the Google account as
  a backstop.
- Models come from your configuration (`omnimemory.yaml`: `gemini.model`,
  `video.understanding_model`, `audio.understanding_model`), so the same
  command compares models.
- Nothing is written to the database and no usage counts toward anyone's
  monthly AI budget.

## Reading the cost

Costs are estimated from token counts and the pricing table in
`app/ai/usage.py`, the same table the monthly budget uses. The table was
checked against Google's and OpenAI's list prices on 2026-11-29; recheck it
when a model or price changes. Audio prompt tokens are priced at the audio
rate and thinking tokens at the output rate, as the providers bill them;
long-prompt tiers (over 200k tokens on Pro models) are not modeled. A call
without measured usage is flagged. Per-1,000 projections scale short
fixtures: real videos and recordings cost more per item because cost grows
with duration.
