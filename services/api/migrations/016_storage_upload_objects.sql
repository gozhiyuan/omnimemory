-- Reserve every newly signed browser upload for its authenticated owner.
-- Existing source items and derived artifacts remain readable in place.
CREATE TABLE IF NOT EXISTS upload_objects (
    storage_key TEXT PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    purpose VARCHAR(32) NOT NULL CHECK (purpose IN ('uploads', 'avatars')),
    content_type VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS upload_objects_user_created_idx
    ON upload_objects(user_id, created_at);
