# Corrections and forgetting

## Corrections survive and propagate

| Correction | Route (capability `memory:correct`) | Propagation |
|---|---|---|
| When an item happened | `PATCH /timeline/items/{id}` with a timezone-aware `event_time` | Item time becomes `manual`, which the pipeline preserves on reprocess. Single-item descriptions take the new time and are re-embedded. The episode and daily summary for the item are rebuilt. The change is recorded. |
| A description's title, summary, or keywords | `PATCH /timeline/contexts/{id}` | Marked `edited_by_user` and re-embedded. Reprocessing keeps the corrected context and does not generate another context of that type. The change is recorded. |
| Episodes and daily summaries | existing `PATCH /timeline/episodes/{id}`, `PATCH /timeline/daily-summaries/{id}` | Unchanged; now also recorded in the change log. |
| Text memories | `PATCH /memory/items/{id}` | Revisioned; original text retained. |

Before this change, reprocessing an item deleted and regenerated all of its
non-episode contexts, discarding human corrections.

## Forgetting does not come back

Deleting an item (`DELETE /timeline/items/{id}`) removes the original, derived
artifacts, single-item contexts, and their vectors, and records the deletion.
If the item came from a provider (Google Photos, a paired device), its
provider identifier is kept in `import_tombstones`:

- Re-selecting the same Google Photos media in the Picker skips it before
  any download.
- A device resending the same capture sequence gets `duplicate` and no item
  is created.
- Backups carry deletion tombstones; restoring an older backup re-applies
  them (see [backup and restore](backup-restore.md)).

`GET /memory/forgotten-imports` lists tombstones.
`DELETE /memory/forgotten-imports?provider=&external_id=` lifts one so the
owner can deliberately import it again. Lifting requires an interactive
session; API keys and assistants cannot undo a deletion.

Manually uploading the same file again is an explicit new import and is
allowed.

## Not covered yet

Copies already made in other systems (Notion, Obsidian, assistant chats) are
outside OmniMemory and are not retracted. Shared household summaries derived
from a deleted item are rebuilt with the episode rebuild.
