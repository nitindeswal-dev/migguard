-- Flyway V1: Example migration containing common zero-downtime hazards.

-- MG001: Blocking index creation and drop without CONCURRENTLY
CREATE INDEX idx_orders_customer_id ON orders (customer_id);
DROP INDEX idx_orders_legacy;

-- MG002: NOT NULL column added without a DEFAULT
ALTER TABLE customers ADD COLUMN phone_number VARCHAR(32) NOT NULL;

-- MG003: Column type change triggers full table rewrite and ACCESS EXCLUSIVE lock
ALTER TABLE orders ALTER COLUMN total_cents TYPE BIGINT;

-- MG004: Constraints added without NOT VALID scan the entire table under a lock
ALTER TABLE orders ADD CONSTRAINT fk_orders_customer
    FOREIGN KEY (customer_id) REFERENCES customers (id);

-- MG005: Destructive drop can break running app instances
ALTER TABLE customers DROP COLUMN legacy_tier;

-- MG006: Renaming columns breaks older application code during rolling deploys
ALTER TABLE customers RENAME COLUMN full_name TO display_name;

-- MG007: Explicit table lock blocks all concurrent traffic
LOCK TABLE orders IN ACCESS EXCLUSIVE MODE;

-- MG008: Volatile default forces table rewrite on existing rows
ALTER TABLE customers ADD COLUMN tracking_id UUID DEFAULT uuid_generate_v4();
