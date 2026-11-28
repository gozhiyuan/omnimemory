-- Original text records are separate from media records: no fabricated object keys.
CREATE TABLE IF NOT EXISTS text_memories (
    id UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    idempotency_key VARCHAR(128) NOT NULL,
    request_fingerprint VARCHAR(64) NOT NULL,
    original_content TEXT NOT NULL,
    content TEXT NOT NULL,
    provenance JSONB NOT NULL,
    occurred_at TIMESTAMPTZ,
    captured_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    visibility VARCHAR(16) NOT NULL DEFAULT 'private',
    revision INTEGER NOT NULL DEFAULT 1,
    deleted_at TIMESTAMPTZ,
    CONSTRAINT text_memories_owner_operation_key UNIQUE (user_id, idempotency_key),
    CONSTRAINT text_memories_private_only CHECK (visibility = 'private'),
    CONSTRAINT text_memories_positive_revision CHECK (revision >= 1)
);
CREATE INDEX IF NOT EXISTS text_memories_owner_created_idx
    ON text_memories (user_id, captured_at, id);
CREATE INDEX IF NOT EXISTS text_memories_fts_idx
    ON text_memories USING GIN (to_tsvector('simple', content))
    WHERE deleted_at IS NULL;

CREATE TABLE IF NOT EXISTS text_memory_revisions (
    change_id BIGSERIAL PRIMARY KEY,
    memory_id UUID NOT NULL REFERENCES text_memories(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    revision INTEGER NOT NULL,
    kind VARCHAR(16) NOT NULL,
    snapshot JSONB NOT NULL,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT text_memory_revisions_memory_revision_key UNIQUE (memory_id, revision),
    CONSTRAINT text_memory_revisions_kind_check CHECK (kind IN ('created', 'corrected', 'deleted'))
);
CREATE INDEX IF NOT EXISTS text_memory_revisions_owner_cursor_idx
    ON text_memory_revisions (user_id, change_id);
