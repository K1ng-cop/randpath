"""Load statement files into Bronze, with every rejection recorded in Quarantine.

One file = one database transaction. The batch, all of its raw rows and all of
its rejections are written together, or nothing is written at all.

Usage:
    python -m ingestion.loaders.bronze --synthetic data/synthetic/output
    python -m ingestion.loaders.bronze --customer-id <uuid> path/to/statement.csv [...]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from psycopg.rows import dict_row
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

from ingestion.db import connect
from ingestion.extractors.formats import ParseError
from ingestion.extractors.statement import extract_statement
from ingestion.logging_config import setup_logging
from ingestion.runs import ingestion_run
from ingestion.validators.statement_rules import ValidationReport, validate_statement


@dataclass(frozen=True)
class LoadResult:
    path: Path
    status: str  # loaded | failed | skipped_duplicate_file
    batch_id: int
    rows: int = 0
    rejected: int = 0
    file_rule: str | None = None


INSERT_BATCH = """
INSERT INTO bronze.ingestion_batch (
    customer_id, source_system, batch_type, original_filename, source_columns,
    content_sha256, file_size_bytes, source_schema_version, row_count, status, loaded_at, run_id
) VALUES (
    %(customer_id)s, %(source_system)s, %(batch_type)s, %(original_filename)s, %(source_columns)s,
    %(content_sha256)s, %(file_size_bytes)s, %(source_schema_version)s, %(row_count)s, %(status)s, now(), %(run_id)s
)
RETURNING batch_id
"""

INSERT_RAW_ROW = """
INSERT INTO bronze.raw_transaction (batch_id, source_row_number, raw_record, row_sha256)
VALUES (%s, %s, %s, %s)
"""

INSERT_REJECTION = """
INSERT INTO quarantine.rejected_record (
    batch_id, raw_transaction_id, source_row_number, raw_line, rule_name, error_detail
) VALUES (%s, %s, %s, %s, %s, %s)
"""

def find_existing_batch(conn: psycopg.Connection, customer_id: str, content_sha256: str) -> int | None:
    row = conn.execute(
        "SELECT batch_id FROM bronze.ingestion_batch WHERE customer_id = %s AND content_sha256 = %s",
        (customer_id, content_sha256),
    ).fetchone()
    return row[0] if row else None


def insert_raw_rows(conn: psycopg.Connection, batch_id: int, report: ValidationReport) -> dict[int, int]:
    """Write every row that split into columns, accepted or not. Returns row number -> raw_transaction_id."""
    rows = [a.row for a in report.accepted] + [r.row for r in report.rejections if r.row is not None]
    with conn.cursor() as cur:
        cur.executemany(
            INSERT_RAW_ROW,
            [(batch_id, row.row_number, Jsonb(row.values), row.row_sha256) for row in rows],
        )
    return dict(conn.execute(
        "SELECT source_row_number, raw_transaction_id FROM bronze.raw_transaction WHERE batch_id = %s",
        (batch_id,),
    ).fetchall())


def insert_rejections(
    conn: psycopg.Connection,
    batch_id: int,
    report: ValidationReport | None,
    raw_ids: dict[int, int],
    file_rule: str | None,
    file_detail: str | None,
) -> None:
    records = []
    if report:
        for r in report.rejections:
            raw_id = raw_ids[r.row_number] if r.row is not None else None
            records.append((batch_id, raw_id, r.row_number, r.raw_line, r.rule, r.detail))
    if file_rule:
        records.append((batch_id, None, None, None, file_rule, file_detail))
    if records:
        with conn.cursor() as cur:
            cur.executemany(INSERT_REJECTION, records)

def load_statement(
    conn: psycopg.Connection,
    path: Path,
    customer_id: str,
    batch_type: str = "csv_upload",
    today: date | None = None,
    run_id: int | None = None,
) -> LoadResult:
    data = path.read_bytes()
    content_sha256 = hashlib.sha256(data).hexdigest()

    # 1. Same file for the same customer already loaded? Then do nothing.
    existing = find_existing_batch(conn, customer_id, content_sha256)
    if existing is not None:
        return LoadResult(path, "skipped_duplicate_file", existing)

    # 2. Extract and validate (no database work yet).
    batch = {
        "customer_id": customer_id,
        "batch_type": batch_type,
        "original_filename": path.name,
        "content_sha256": content_sha256,
        "file_size_bytes": len(data),
        "run_id": run_id,
    }
    report: ValidationReport | None
    try:
        report = validate_statement(extract_statement(path), today=today)
    except ParseError as err:
        # The file can't be read at all: still record that it arrived and why it failed.
        report = None
        file_rule, file_detail = err.rule, err.detail
        batch |= {
            "source_system": "unknown",
            "source_schema_version": "unknown",
            "source_columns": None,
            "row_count": None,
            "status": "failed",
        }
    else:
        fmt = report.statement.statement_format
        file_rule, file_detail = report.file_rule, report.file_detail
        batch |= {
            "source_system": fmt.name,
            "source_schema_version": fmt.schema_version,
            "source_columns": list(report.statement.header),
            "row_count": report.total_rows,
            "status": "loaded" if report.passed else "failed",
        }

    # 3. Write everything in one transaction.
    try:
        with conn.transaction():
            batch_id = conn.execute(INSERT_BATCH, batch).fetchone()[0]
            raw_ids = insert_raw_rows(conn, batch_id, report) if report else {}
            insert_rejections(conn, batch_id, report, raw_ids, file_rule, file_detail)
    except psycopg.errors.UniqueViolation:
        # Another process loaded the same file between our check and our insert.
        return LoadResult(path, "skipped_duplicate_file", find_existing_batch(conn, customer_id, content_sha256))

    return LoadResult(
        path=path,
        status=batch["status"],
        batch_id=batch_id,
        rows=len(raw_ids),
        rejected=len(report.rejections) if report else 0,
        file_rule=file_rule,
    )
def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--synthetic", type=Path, help="generator output folder (reads manifest.json)")
    source.add_argument("--customer-id", help="customer the files belong to")
    parser.add_argument("files", nargs="*", type=Path)
    parser.add_argument("--log-level", default="INFO", help="DEBUG shows one line per loaded file")
    args = parser.parse_args()
    setup_logging(args.log_level)

    if args.synthetic:
        manifest = json.loads((args.synthetic / "manifest.json").read_text())
        jobs = [(args.synthetic / f["path"], f["customer_id"], "synthetic") for f in manifest["files"]]
    else:
        if not args.files:
            parser.error("give at least one file with --customer-id")
        jobs = [(path, args.customer_id, "csv_upload") for path in args.files]
    run_source = "synthetic" if args.synthetic else "csv_upload"

    with connect(autocommit=True) as conn:  # each file then gets its own real transaction
        with ingestion_run(conn, source=run_source, triggered_by="cli") as run:
            for path, customer_id, batch_type in jobs:
                run.record(load_statement(conn, path, customer_id, batch_type, run_id=run.run_id))
        with conn.cursor(row_factory=dict_row) as cur:
            q = cur.execute("SELECT * FROM ops.v_ingestion_quality WHERE run_id = %s", (run.run_id,)).fetchone()

    def pct(value) -> str:
        return "n/a" if value is None else f"{value}%"

    print(f"run {q['run_id']}  {q['status']}  in {q['duration_seconds']}s")
    print(f"  files    seen {q['files_seen']}  loaded {q['files_loaded']}  "
          f"failed {q['files_failed']}  skipped {q['files_skipped']}")
    print(f"  rows     loaded {q['rows_loaded']}  rejected {q['rows_rejected']}")
    print(f"  quality  file success {pct(q['file_success_pct'])}  invalid rows {pct(q['invalid_row_pct'])}  "
          f"duplicates {pct(q['duplicate_row_pct'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())