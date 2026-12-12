"""Bronze loader tests. They need Postgres running and roll back everything they write."""
import csv
import uuid
from datetime import date

import pytest

from ingestion.loaders import bronze
from ingestion.loaders.bronze import load_statement

TODAY = date(2026, 12, 12)
ISSUE_TO_RULE = {"bad_date": "invalid_date", "missing_amount": "missing_amount", "duplicate_line": "duplicate_line"}
FNB_HEADER = "Date,Amount,Balance,Description\n"


def scalar(db, sql, *params):
    return db.execute(sql, params).fetchone()[0]


def write(tmp_path, text):
    path = tmp_path / "statement.csv"
    path.write_text(text, encoding="utf-8")
    return path


def test_loads_every_row_and_quarantines_exactly_the_bad_ones(db, synthetic):
    out, manifest = synthetic
    entry = next(e for e in manifest["files"] if e["issues"])
    result = load_statement(db, out / entry["path"], str(uuid.uuid4()), "synthetic", TODAY)

    assert result.status == "loaded"
    raw_count = scalar(db, "SELECT count(*) FROM bronze.raw_transaction WHERE batch_id = %s", result.batch_id)
    assert raw_count == entry["rows_written"]  # Bronze keeps every row, good or bad

    rejected = db.execute(
        "SELECT source_row_number, rule_name, raw_transaction_id FROM quarantine.rejected_record WHERE batch_id = %s",
        (result.batch_id,),
    ).fetchall()
    assert {(n, rule) for n, rule, _ in rejected} == {(i["row"], ISSUE_TO_RULE[i["type"]]) for i in entry["issues"]}
    assert all(raw_id is not None for *_, raw_id in rejected)  # each rejection points at its Bronze row


def test_raw_values_are_stored_exactly_as_in_the_file(db, synthetic):
    out, manifest = synthetic
    path = out / manifest["files"][0]["path"]
    result = load_statement(db, path, str(uuid.uuid4()), "synthetic", TODAY)

    with path.open(newline="", encoding="utf-8") as f:
        header, first_row, *_ = list(csv.reader(f))
    stored = scalar(
        db,
        "SELECT raw_record FROM bronze.raw_transaction WHERE batch_id = %s AND source_row_number = 1",
        result.batch_id,
    )
    assert stored == dict(zip(header, first_row))


def test_loading_the_same_file_twice_adds_nothing(db, synthetic):
    out, manifest = synthetic
    path = out / manifest["files"][0]["path"]
    customer = str(uuid.uuid4())

    first = load_statement(db, path, customer, "synthetic", TODAY)
    second = load_statement(db, path, customer, "synthetic", TODAY)

    assert second.status == "skipped_duplicate_file"
    assert second.batch_id == first.batch_id
    assert scalar(db, "SELECT count(*) FROM bronze.ingestion_batch WHERE customer_id = %s", customer) == 1


def test_unreadable_file_is_recorded_as_a_failed_batch(db, tmp_path):
    result = load_statement(db, write(tmp_path, "When,How much\n1,2\n"), str(uuid.uuid4()), today=TODAY)

    assert (result.status, result.file_rule) == ("failed", "unknown_format")
    assert scalar(db, "SELECT count(*) FROM bronze.raw_transaction WHERE batch_id = %s", result.batch_id) == 0
    assert scalar(db, "SELECT rule_name FROM quarantine.rejected_record WHERE batch_id = %s", result.batch_id) == "unknown_format"


def test_malformed_line_is_quarantined_as_raw_text(db, tmp_path):
    path = write(tmp_path, FNB_HEADER + (
        "01/10/2026,-35.00,965.00,COFFEE\n"
        "02/10/2026,-10.00,955.00,BREAD\n"
        "03/10/2026,-10.00\n"
        "04/10/2026,-5.00,940.00,GUM\n"
        "05/10/2026,-20.00,920.00,TAXI\n"
        "06/10/2026,-20.00,900.00,TAXI\n"
    ))
    result = load_statement(db, path, str(uuid.uuid4()), today=TODAY)

    assert (result.status, result.rows, result.rejected) == ("loaded", 5, 1)
    rule, raw_line, raw_id = db.execute(
        "SELECT rule_name, raw_line, raw_transaction_id FROM quarantine.rejected_record WHERE batch_id = %s",
        (result.batch_id,),
    ).fetchone()
    assert (rule, raw_line, raw_id) == ("wrong_column_count", "03/10/2026,-10.00", None)


def test_too_many_rejections_keeps_the_rows_but_fails_the_batch(db, tmp_path):
    path = write(tmp_path, FNB_HEADER + "31/02/2026,-35.00,965.00,COFFEE\n01/10/2026,-10.00,955.00,BREAD\n")
    result = load_statement(db, path, str(uuid.uuid4()), today=TODAY)

    assert result.status == "failed"
    assert scalar(db, "SELECT count(*) FROM bronze.raw_transaction WHERE batch_id = %s", result.batch_id) == 2
    rules = {r for (r,) in db.execute(
        "SELECT rule_name FROM quarantine.rejected_record WHERE batch_id = %s", (result.batch_id,)
    ).fetchall()}
    assert rules == {"invalid_date", "rejection_rate_exceeded"}


def test_a_crash_halfway_leaves_nothing_behind(db, synthetic, monkeypatch):
    out, manifest = synthetic
    customer = str(uuid.uuid4())

    def crash(*args, **kwargs):
        raise RuntimeError("simulated crash after the raw rows were written")

    monkeypatch.setattr(bronze, "insert_rejections", crash)
    with pytest.raises(RuntimeError):
        load_statement(db, out / manifest["files"][0]["path"], customer, "synthetic", TODAY)

    assert scalar(db, "SELECT count(*) FROM bronze.ingestion_batch WHERE customer_id = %s", customer) == 0