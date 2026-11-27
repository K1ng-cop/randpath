"""Apply SQL migrations in order. Each file runs once, in its own transaction."""
import hashlib
import sys
from pathlib import Path

from ingestion.db import connect

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "infrastructure" / "postgres" / "migrations"

BOOTSTRAP = """
CREATE SCHEMA IF NOT EXISTS ops;
CREATE TABLE IF NOT EXISTS ops.schema_migrations (
    version    TEXT        PRIMARY KEY,
    checksum   CHAR(64)    NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""


def main() -> int:
    files = sorted(MIGRATIONS_DIR.glob("V*.sql"))
    if not files:
        print(f"No migrations found in {MIGRATIONS_DIR}")
        return 1

    with connect(autocommit=True) as conn:
        conn.execute(BOOTSTRAP)
        applied = dict(conn.execute("SELECT version, checksum FROM ops.schema_migrations").fetchall())

        for path in files:
            version = path.stem
            sql = path.read_text()
            checksum = hashlib.sha256(sql.encode()).hexdigest()

            if version in applied:
                if applied[version] != checksum:
                    print(f"ERROR: {path.name} changed after it was applied. Write a new migration instead.")
                    return 1
                print(f"skip   {path.name}")
                continue

            with conn.transaction():
                conn.execute(sql)
                conn.execute(
                    "INSERT INTO ops.schema_migrations (version, checksum) VALUES (%s, %s)",
                    (version, checksum),
                )
            print(f"apply  {path.name}")

    return 0


if __name__ == "__main__":
    sys.exit(main())