# Embedding profiles and index migration

An embedding profile is a provider, model, and vector dimension, set by
`EMBEDDING_PROVIDER` (`gemini`, `openai`, or `none`), `EMBEDDING_MODEL`, and
`EMBEDDING_DIMENSION`. Each profile has its own Qdrant collection, derived from
`QDRANT_COLLECTION`:

| Profile | Collection |
|---|---|
| `gemini` / `gemini-embedding-001` / 3072 (original) | `QDRANT_COLLECTION` unchanged |
| any other | `QDRANT_COLLECTION--<provider>-<model>-<dimension>` |

Because the collection follows the profile, queries are always embedded with
the same model as the index they search.

## Migrating

```bash
uv run python -m app.scripts.embedding_index build --provider openai \
  --model text-embedding-3-small --dimension 1536     # live index keeps serving
uv run python -m app.scripts.embedding_index status --provider openai \
  --model text-embedding-3-small --dimension 1536     # indexed vs contexts
```

- **Cutover**: set the three `EMBEDDING_*` values (and `OPENAI_API_KEY`), then
  restart the API and worker.
- **Rollback**: restore the previous values and restart. The old collection
  is kept. Rerun `build` for the old profile to add contexts created after the
  cutover.
- **Deletion** removes points from every profile's collection, so a rollback
  never brings forgotten content back.

`build` is idempotent and resumable. It upserts by context ID in ID order.

## OpenAI

`OPENAI_API_KEY` is required; `OPENAI_BASE_URL` defaults to
`https://api.openai.com/v1`. `text-embedding-3-*` models receive the
configured `dimensions`. The integration is tested against a mocked HTTP
transport; it has not been run against the real API in this repository.

## Not yet done

No retrieval-quality comparison between profiles has been run. Plan §21.2
calls for 50 to 100 real household questions before changing the default.
