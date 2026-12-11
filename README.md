# migguard

**Zero-downtime database migration static analyzer and GitHub Action.**

Database migrations fail silently in staging and take down production under real traffic. A missing `CONCURRENTLY`, a blocking `ALTER COLUMN ... TYPE`, or a `NOT NULL` addition without a default can acquire an `ACCESS EXCLUSIVE` lock, queue application queries, and exhaust connection pools during a rolling deploy.

`migguard` parses SQL migrations into real ASTs using [`sqlglot`](https://github.com/tobymao/sqlglot) and catches locking and destructive hazards before they merge.

## Supported Ecosystems

- **Dialects:** PostgreSQL (`postgres`), MySQL (`mysql`)
- **Migration Tools:** Raw SQL directories, Flyway (`V*__*.sql`), Alembic Python migrations (`.py` via Python `ast`), or any `.sql` file tree
- **Integrations:** CLI, GitHub Actions, `pre-commit` hook, `.migguard.yml` / `pyproject.toml` config
- **Output Formats:** Human-readable `text`, `json`, and `sarif` (v2.1.0 for GitHub Code Scanning)

## Quickstart

```bash
pip install migguard
migguard check ./migrations
```

Additional CLI options:

```bash
# Analyze MySQL migrations as JSON
migguard check ./migrations --dialect mysql --format json

# Ignore specific rules
migguard check ./migrations --ignore MG005,MG006

# Emit SARIF for GitHub Code Scanning
migguard check ./migrations --format sarif > migguard.sarif

# Analyze Python Alembic migrations
migguard check ./alembic/versions

# Only fail CI on ERROR-level hazards (allow WARNINGs)
migguard check ./migrations --fail-on error
```

### Configuration (`.migguard.yml` or `pyproject.toml`)

```yaml
# .migguard.yml
dialect: postgres
fail_on: warning
ignore:
  - MG005
```

Or in `pyproject.toml`:

```toml
[tool.migguard]
dialect = "postgres"
fail_on = "warning"
ignore = ["MG005"]
```

### `pre-commit` Hook

```yaml
- repo: https://github.com/nitindeswal-dev/migguard
  rev: v0.1.1
  hooks:
    - id: migguard
```

Exit codes: `0` when no active violations are found, `1` when violations are detected.

## Sample Output

Running `migguard check examples/flyway`:

```text
$ migguard check examples/flyway
examples/flyway/V1__unsafe_migration.sql:4: [ERROR] MG001: CREATE INDEX 'idx_orders_customer_id' without CONCURRENTLY acquires a SHARE lock that blocks writes.
  Suggestion: Use CREATE INDEX CONCURRENTLY to build the index online.
examples/flyway/V1__unsafe_migration.sql:5: [ERROR] MG001: DROP INDEX 'idx_orders_legacy' without CONCURRENTLY acquires an ACCESS EXCLUSIVE lock.
  Suggestion: Use DROP INDEX CONCURRENTLY to drop the index online.
examples/flyway/V1__unsafe_migration.sql:8: [ERROR] MG002: ADD COLUMN 'phone_number' with NOT NULL and no DEFAULT on 'customers' can fail or rewrite the table.
  Suggestion: Add the column as nullable first, backfill values in batches, then add a CHECK (... IS NOT NULL) NOT VALID constraint and validate it.
examples/flyway/V1__unsafe_migration.sql:11: [ERROR] MG003: ALTER COLUMN 'total_cents' TYPE on 'orders' triggers a full table rewrite and ACCESS EXCLUSIVE lock.
  Suggestion: Use expand-and-contract: add a new column with the target type, dual-write, backfill existing rows, and swap columns.
examples/flyway/V1__unsafe_migration.sql:14: [WARNING] MG004: ADD CONSTRAINT (FOREIGN KEY) on 'orders' without NOT VALID validates all existing rows under a table lock.
  Suggestion: Add the constraint with NOT VALID first, then run ALTER TABLE ... VALIDATE CONSTRAINT in a separate statement.
examples/flyway/V1__unsafe_migration.sql:18: [WARNING] MG005: Destructive DROP COLUMN 'legacy_tier' on 'customers'.
  Suggestion: Decouple application code from this column and deploy the change before dropping it.
examples/flyway/V1__unsafe_migration.sql:21: [WARNING] MG006: RENAME COLUMN 'full_name' to 'display_name' on 'customers' breaks running app instances.
  Suggestion: Use expand-and-contract: add the new column, dual-write, backfill, switch reads, then drop the old column.
examples/flyway/V1__unsafe_migration.sql:24: [ERROR] MG007: Explicit LOCK TABLE statement blocks concurrent queries.
  Suggestion: Remove explicit LOCK TABLE statements and use lock_timeout with online DDL patterns instead.
examples/flyway/V1__unsafe_migration.sql:27: [WARNING] MG008: ADD COLUMN 'tracking_id' on 'customers' uses volatile default 'uuid_generate_v4()', forcing a full table rewrite.
  Suggestion: Add the column as nullable without the volatile default, backfill existing rows in batches, then set the default.

Found 5 error(s), 4 warning(s) across 1 file(s).
```

## GitHub Actions

Add `migguard` to your pull request workflow in 5 lines:

```yaml
- uses: nitindeswal-dev/migguard@v0.1.1
  with:
    path: ./migrations
    dialect: postgres
    format: text
```

Available inputs: `path` (default `.`), `dialect` (`postgres` or `mysql`), `format` (`text`, `json`, `sarif`), and `ignore` (comma-separated rule IDs).

## Rule Reference (`MG001`–`MG008`)

| Rule ID | Severity | Hazard | Safe Alternative |
| --- | --- | --- | --- |
| `MG001` | `ERROR` | `CREATE INDEX` or `DROP INDEX` without `CONCURRENTLY` (PostgreSQL) | Add `CONCURRENTLY` to avoid write-blocking locks |
| `MG002` | `ERROR` | `ALTER TABLE ... ADD COLUMN ... NOT NULL` without `DEFAULT` | Add nullable, backfill, add `CHECK (... IS NOT NULL) NOT VALID`, then validate |
| `MG003` | `ERROR` | `ALTER TABLE ... ALTER COLUMN ... TYPE` (or MySQL `MODIFY`/`CHANGE`) | Expand-and-contract: new column, dual-write, backfill, swap |
| `MG004` | `WARNING` | `ADD CONSTRAINT` (`FOREIGN KEY` or `CHECK`) without `NOT VALID` | Add with `NOT VALID`, then run `VALIDATE CONSTRAINT` separately |
| `MG005` | `WARNING` | Destructive `DROP TABLE` or `DROP COLUMN` | Decouple application reads/writes before dropping |
| `MG006` | `WARNING` | `RENAME TABLE` or `RENAME COLUMN` | Expand-and-contract across rolling deployments |
| `MG007` | `ERROR` | Explicit `LOCK TABLE` statement | Remove explicit locks and use online DDL with `lock_timeout` |
| `MG008` | `WARNING` | `ADD COLUMN` with volatile `DEFAULT` (`random()`, `clock_timestamp()`, `uuid_generate_v4()`) or `SERIAL` | Add nullable column without volatile default and backfill in batches |

## Roadmap (v0.2.0)

- Flyway and Liquibase XML changelog support
- `--fix` expand-and-contract migration generator
- Full regression test suite

## License

MIT — see [LICENSE](LICENSE).
