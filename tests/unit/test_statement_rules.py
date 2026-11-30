from datetime import date

import pytest

from ingestion.extractors.statement import extract_statement
from ingestion.validators.statement_rules import validate_statement

FNB_HEADER = "Date,Amount,Balance,Description\n"
CAPITEC_HEADER = "Posting Date,Transaction Date,Description,Debit,Credit,Balance\n"
TODAY = date(2026, 11, 29)


def validate(tmp_path, *lines, header=FNB_HEADER):
    path = tmp_path / "statement.csv"
    path.write_text(header + "".join(f"{line}\n" for line in lines), encoding="utf-8")
    return validate_statement(extract_statement(path), today=TODAY)


def rules(report):
    return [(r.row_number, r.rule) for r in report.rejections]


def test_two_identical_purchases_are_both_kept(tmp_path):
    # Same day, same shop, same amount, but the balance moves: two real coffees.
    report = validate(tmp_path, "01/10/2026,-35.00,965.00,COFFEE", "01/10/2026,-35.00,930.00,COFFEE")
    assert rules(report) == [] and len(report.accepted) == 2 and report.passed


def test_exact_duplicate_line_is_rejected(tmp_path):
    report = validate(
        tmp_path,
        "01/10/2026,-35.00,965.00,COFFEE",
        "01/10/2026,-35.00,965.00,COFFEE",
        "02/10/2026,-10.00,955.00,BREAD",
    )
    assert rules(report) == [(2, "duplicate_line")]
    assert len(report.accepted) == 2  # the chain carries on from row 1, so row 3 still checks


def test_balance_break(tmp_path):
    report = validate(
        tmp_path,
        "01/10/2026,-35.00,965.00,COFFEE",
        "02/10/2026,-10.00,900.00,BREAD",
        "03/10/2026,-5.00,895.00,GUM",
    )
    assert rules(report) == [(2, "balance_break")]


def test_chain_resyncs_after_a_malformed_line(tmp_path):
    # Without the resync, row 3 would be blamed for row 2's missing amount.
    report = validate(
        tmp_path,
        "01/10/2026,-35.00,965.00,COFFEE",
        "02/10/2026,-10.00",
        "03/10/2026,-5.00,950.00,GUM",
    )
    assert rules(report) == [(2, "wrong_column_count")]
    assert report.rejections[0].raw_line == "02/10/2026,-10.00"


@pytest.mark.parametrize("line, rule", [
    ("01/10/2026,-35.00,965.00,", "missing_description"),
    ("01/10/1999,-35.00,965.00,COFFEE", "date_out_of_range"),
    ("01/12/2026,-35.00,965.00,COFFEE", "date_out_of_range"),
    ("01/10/2026,-20000000.00,965.00,COFFEE", "amount_out_of_range"),
    ("31/02/2026,-35.00,965.00,COFFEE", "invalid_date"),
])
def test_single_row_rules(tmp_path, line, rule):
    assert rules(validate(tmp_path, line)) == [(1, rule)]


def test_posted_before_transaction(tmp_path):
    report = validate(tmp_path, "2026-10-01,2026-10-03,COFFEE,35.00,,965.00", header=CAPITEC_HEADER)
    assert rules(report) == [(1, "posted_before_transaction")]


def test_too_many_rejections_fails_the_whole_file(tmp_path):
    report = validate(tmp_path, "31/02/2026,-35.00,965.00,COFFEE", "01/10/2026,-10.00,955.00,BREAD")
    assert report.file_rule == "rejection_rate_exceeded" and not report.passed


def test_header_only_file_fails(tmp_path):
    report = validate(tmp_path)
    assert report.file_rule == "no_rows" and not report.passed