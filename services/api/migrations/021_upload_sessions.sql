-- Resumable multipart upload sessions. The object key is reserved for the
-- owner on completion through upload_objects, as with single-part uploads.
CREATE TABLE IF NOT EXISTS upload_sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    idempotency_key VARCHAR(128) NOT NULL,
    storage_key TEXT NOT NULL UNIQUE,
    provider_upload_id TEXT NOT NULL,
    filename VARCHAR(512) NOT NULL,
    content_type VARCHAR(128) NOT NULL,
    size_bytes BIGINT NOT NULL,
    part_size BIGINT NOT NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'active',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL,
    completed_at TIMESTAMPTZ,
    CONSTRAINT upload_sessions_owner_key UNIQUE (user_id, idempotency_key),
    CONSTRAINT upload_sessions_status_check CHECK (status IN ('active', 'completed', 'aborted', 'expired')),
    CONSTRAINT upload_sessions_size_check CHECK (size_bytes > 0 AND part_size > 0)
);
CREATE INDEX IF NOT EXISTS upload_sessions_expiry_idx ON upload_sessions (status, expires_at);
