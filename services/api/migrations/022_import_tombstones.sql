-- Remember which provider records an owner forgot, so a later sync, picker
-- selection, or device retry cannot silently re-import them. Identifiers only.
CREATE TABLE IF NOT EXISTS import_tombstones (
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    provider VARCHAR(64) NOT NULL,
    external_id TEXT NOT NULL,
    deleted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (user_id, provider, external_id)
);
