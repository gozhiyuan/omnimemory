-- Allow "paused" for items whose paid analysis waits for AI budget.
ALTER TABLE source_items DROP CONSTRAINT IF EXISTS source_items_processing_status_check;
ALTER TABLE source_items ADD CONSTRAINT source_items_processing_status_check
    CHECK (processing_status IN ('pending', 'processing', 'completed', 'failed', 'paused'));
