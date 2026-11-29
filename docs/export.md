# Export

`GET /memory/export?timezone=America/Los_Angeles` (requires `memory:read`)
returns a zip of the caller's own library:

| File | Contents |
|---|---|
| `export.json` | `omnimemory-export/1`: source items, contexts (with `edited_by_user` / `generated`), live text memories with full provenance, and legacy daily summaries and chats |
| `days/YYYY-MM-DD.md` | Per local day: descriptions labeled machine-generated or corrected by you, saved text labeled by content form and app, legacy summaries labeled generated; every line cites IDs |
| `attachments.json` | Media object keys, types, and item IDs; media bytes are not embedded |
| `README.md` | What the files mean |

Only records the caller owns are exported. Records shared by other household
members and forgotten (deleted) text memories are excluded. Media bytes come
from `/storage/download-url` per key, or from a [backup](backup-restore.md).

The format needs no Notion or Obsidian access. A vault can import the `days/`
folder directly.
