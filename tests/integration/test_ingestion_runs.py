"""Run tracking tests. They need Postgres running and roll back everything they write."""
import uuid
from datetime import date

import pytest
from psycopg.rows import dict_row

from ingestion.loaders.bronze import load_statement
from ingestion.runs import ingestion_run

TODAY = date(2026, 12, 12)


def quality(db, run_id):
    with db.cursor(row_factory=dict_row) as cur:
        return cur.execute("SELECT * FROM ops.v_ingestion_quality WHERE run_id = %s", (run_id,)).fetchone()


def load_in_one_run(db, synthetic, customer, entries):
    out, _ = synthetic
    with ingestion_run(db, source="synthetic", triggered_by="test") as run:
        for e in entries:
            run.record(load_statement(db, out / e["path"], customer, "synthetic", TODAY, run_id=run.run_id))
    return run


def test_a_run_records_what_it_loaded(db, synthetic):
    _, manifest = synthetic
    entries = manifest["files"][:3]
    run = load_in_one_run(db, synthetic, str(uuid.uuid4()), entries)

    q = quality(db, run.run_id)
    assert q["status"] == "succeeded"
    assert (q["files_seen"], q["files_loaded"], q["files_skipped"]) == (3, 3, 0)
    assert q["rows_loaded"] == sum(e["rows_written"] for e in entries)
    assert q["rows_rejected"] == sum(len(e["issues"]) for e in entries)
    assert q["file_success_pct"] == 100
    batches = db.execute("SELECT count(*) FROM bronze.ingestion_batch WHERE run_id = %s", (run.run_id,)).fetchone()[0]
    assert batches == 3  # every batch remembers its run


def test_a_rerun_is_recorded_as_all_skipped(db, synthetic):
    _, manifest = synthetic
    customer = str(uuid.uuid4())
    load_in_one_run(db, synthetic, customer, manifest["files"][:3])
    second = load_in_one_run(db, synthetic, customer, manifest["files"][:3])

    q = quality(db, second.run_id)
    assert (q["status"], q["files_loaded"], q["files_skipped"], q["rows_loaded"]) == ("succeeded", 0, 3, 0)


def test_duplicate_rate_counts_duplicate_lines(db, synthetic):
    _, manifest = synthetic
    entry = next(e for e in manifest["files"] if any(i["type"] == "duplicate_line" for i in e["issues"]))
    run = load_in_one_run(db, synthetic, str(uuid.uuid4()), [entry])

    duplicates = sum(1 for i in entry["issues"] if i["type"] == "duplicate_line")
    q = quality(db, run.run_id)
    assert float(q["duplicate_row_pct"]) == pytest.approx(100 * duplicates / entry["rows_written"], abs=0.01)


def test_a_failed_file_makes_the_run_partial(db, tmp_path):
    path = tmp_path / "mystery.csv"
    path.write_text("When,How much\n1,2\n", encoding="utf-8")
    with ingestion_run(db, source="csv_upload", triggered_by="test") as run:
        run.record(load_statement(db, path, str(uuid.uuid4()), today=TODAY, run_id=run.run_id))

    q = quality(db, run.run_id)
    assert (q["status"], q["files_failed"], q["file_success_pct"]) == ("partial", 1, 0)


def test_a_crash_marks_the_run_failed_with_the_error(db):
    with pytest.raises(RuntimeError):
        with ingestion_run(db, source="csv_upload", triggered_by="test") as run:
            raise RuntimeError("disk full")

    status, error = db.execute(
        "SELECT status, error_message FROM ops.ingestion_run WHERE run_id = %s", (run.run_id,)
    ).fetchone()
    assert (status, error) == ("failed", "RuntimeError: disk full")