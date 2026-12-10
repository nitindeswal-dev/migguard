-- Safe zero-downtime migration example (expand-and-contract + online DDL).

-- New table creation is safe for online deployments
CREATE TABLE IF NOT EXISTS audit_events (
    id BIGSERIAL PRIMARY KEY,
    actor_id BIGINT NOT NULL,
    event_type TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Online index build using CONCURRENTLY
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_audit_events_actor_id
    ON audit_events (actor_id);

-- Adding a nullable column first (no rewrite, fast metadata update)
ALTER TABLE orders ADD COLUMN IF NOT EXISTS notes TEXT NULL;

-- Adding a NOT NULL column with a constant DEFAULT (safe in PostgreSQL 11+)
ALTER TABLE orders ADD COLUMN IF NOT EXISTS currency CHAR(3) NOT NULL DEFAULT 'USD';

-- Adding a constraint safely with NOT VALID, then validating separately
ALTER TABLE orders ADD CONSTRAINT chk_orders_currency_len
    CHECK (char_length(currency) = 3) NOT VALID;

ALTER TABLE orders VALIDATE CONSTRAINT chk_orders_currency_len;
