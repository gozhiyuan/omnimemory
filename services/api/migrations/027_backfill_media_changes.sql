-- Media created before the change log (018) had no change rows, so an
-- assistant following the change cursor never saw the existing archive.
-- Give each such item the rows v0.2 writes: "created", then "processed" once
-- analysis finished. Rows are appended (oldest item first) so cursors already
-- handed out keep their meaning. Items that already have any change row are
-- left alone, and deleted items have no source row, so nothing is resurrected.
-- Safe to run again: a second run finds every item already covered.

INSERT INTO memory_changes (user_id, resource_type, resource_id, kind, changed_at)
SELECT backfill.user_id, 'source_item', backfill.id, backfill.kind, backfill.changed_at
FROM (
    SELECT item.user_id, item.id, step.kind, step.changed_at, item.created_at, step.position
    FROM source_items AS item
    CROSS JOIN LATERAL (
        VALUES ('created', item.created_at, 0),
               ('processed', COALESCE(item.updated_at, item.created_at), 1)
    ) AS step (kind, changed_at, position)
    WHERE (step.kind = 'created' OR item.processing_status = 'completed')
      AND NOT EXISTS (
          SELECT 1 FROM memory_changes AS existing
          WHERE existing.resource_type = 'source_item' AND existing.resource_id = item.id
      )
) AS backfill
ORDER BY backfill.created_at, backfill.id, backfill.position;
