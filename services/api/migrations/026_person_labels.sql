-- Retrieval labels for people, interpreted only in the context of their owner.
-- "Mom" for one person never resolves for another, and labels never merge
-- across owners.
CREATE TABLE IF NOT EXISTS person_labels (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    label VARCHAR(200) NOT NULL,
    aliases JSONB NOT NULL DEFAULT '[]'::jsonb,
    note TEXT,
    external_ref TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS person_labels_owner_idx ON person_labels (user_id);
