-- One ordered change log for every memory resource (text and media).
-- Rows hold identifiers and kinds only, never bodies, so forgetting a
-- resource leaves no content behind here.
CREATE TABLE IF NOT EXISTS memory_changes (
    change_id BIGSERIAL PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    resource_type VARCHAR(32) NOT NULL,
    resource_id UUID NOT NULL,
    revision INTEGER,
    kind VARCHAR(16) NOT NULL,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT memory_changes_resource_type_check
        CHECK (resource_type IN ('text_memory', 'source_item', 'processed_context')),
    CONSTRAINT memory_changes_kind_check
        CHECK (kind IN ('created', 'corrected', 'processed', 'deleted'))
);
CREATE INDEX IF NOT EXISTS memory_changes_owner_cursor_idx
    ON memory_changes (user_id, change_id);

-- Carry existing text revisions over with their original IDs so cursors
-- already handed to clients keep their meaning.
INSERT INTO memory_changes (change_id, user_id, resource_type, resource_id, revision, kind, changed_at)
SELECT change_id, user_id, 'text_memory', memory_id, revision, kind, changed_at
FROM text_memory_revisions
ON CONFLICT (change_id) DO NOTHING;

SELECT setval(
    pg_get_serial_sequence('memory_changes', 'change_id'),
    GREATEST(
        (SELECT COALESCE(MAX(change_id), 0) FROM memory_changes),
        (SELECT COALESCE(MAX(change_id), 0) FROM text_memory_revisions),
        1
    )
);
