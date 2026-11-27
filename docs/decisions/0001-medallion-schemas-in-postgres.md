# ADR 0001: Medallion schemas in one Postgres database

**Status:** Accepted, 2026-11-27

## Context
RandPath ingests bank statement CSVs, manual entries and synthetic data.
We need to keep original records untouched, trace every reported number
back to its source, and reject bad records without losing them.

## Decision
- One Postgres 16 database with schemas `bronze`, `silver`, `gold`,
  `quarantine` and `ops`.
- Bronze and Quarantine tables are created by versioned SQL migrations
  (`infrastructure/postgres/migrations`), applied by `scripts/migrate.py`
  and tracked in `ops.schema_migrations`.
- Silver and Gold tables are owned by dbt.
- Bronze stores every source value as text inside JSONB, plus the original
  column order. Bronze is append-only, enforced by a trigger.
- Deletion (for example, a POPIA erasure request) is only possible inside a
  transaction that sets `randpath.allow_purge = 'on'`.
- A batch's content hash is unique per customer, so the same file cannot
  load twice.

## Consequences
- Re-running ingestion is safe at file level. Row-level duplicates across
  overlapping statements are handled in Silver.
- Fixing bad data means new records or Silver logic, never editing Bronze.
- Migrations are immutable once applied. A change needs a new migration.
