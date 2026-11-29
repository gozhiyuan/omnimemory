-- Who changed what, through which credential, with what outcome. No request
-- bodies or memory content are stored here.
CREATE TABLE IF NOT EXISTS audit_events (
    id BIGSERIAL PRIMARY KEY,
    -- No foreign key: an audit trail must not be cascaded away with its subject.
    actor_user_id UUID,
    credential_type VARCHAR(16) NOT NULL,
    api_key_id VARCHAR(64),
    action VARCHAR(255) NOT NULL,
    target JSONB NOT NULL DEFAULT '{}'::jsonb,
    status_code INTEGER NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS audit_events_actor_idx ON audit_events (actor_user_id, created_at);
