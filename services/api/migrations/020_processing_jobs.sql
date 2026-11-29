-- Database-owned processing jobs. Redis delivers messages, while this table decides
-- whether work exists, so a committed upload can never lose its processing.
CREATE TABLE IF NOT EXISTS processing_jobs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    source_item_id UUID NOT NULL REFERENCES source_items(id) ON DELETE CASCADE,
    job_type VARCHAR(32) NOT NULL DEFAULT 'process_item',
    status VARCHAR(16) NOT NULL DEFAULT 'queued',
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 5,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    checkpoint JSONB NOT NULL DEFAULT '{}'::jsonb,
    last_error TEXT,
    next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    dispatched_at TIMESTAMPTZ,
    started_at TIMESTAMPTZ,
    heartbeat_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT processing_jobs_status_check
        CHECK (status IN ('queued', 'dispatched', 'running', 'succeeded', 'failed', 'cancelled')),
    CONSTRAINT processing_jobs_attempts_check CHECK (attempts >= 0 AND max_attempts >= 1)
);
CREATE UNIQUE INDEX IF NOT EXISTS processing_jobs_one_active
    ON processing_jobs (source_item_id, job_type)
    WHERE status IN ('queued', 'dispatched', 'running');
CREATE INDEX IF NOT EXISTS processing_jobs_ready_idx
    ON processing_jobs (status, next_attempt_at);
CREATE INDEX IF NOT EXISTS processing_jobs_owner_idx
    ON processing_jobs (user_id, created_at);
