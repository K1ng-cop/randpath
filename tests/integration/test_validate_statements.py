"""Validate every synthetic statement: rejections must match the injected issues exactly."""
from datetime import date

from ingestion.extractors.statement import extract_statement
from ingestion.validators.statement_rules import validate_statement

ISSUE_TO_RULE = {"bad_date": "invalid_date", "missing_amount": "missing_amount", "duplicate_line": "duplicate_line"}
TODAY = date(2026, 11, 29)


def test_rejections_match_injected_issues_exactly(synthetic):
    out, manifest = synthetic
    for e in manifest["files"]:
        report = validate_statement(extract_statement(out / e["path"]), today=TODAY)
        expected = {(i["row"], ISSUE_TO_RULE[i["type"]]) for i in e["issues"]}
        actual = {(r.row_number, r.rule) for r in report.rejections}
        assert actual == expected, e["path"]  # nothing missed, nothing extra
        assert report.total_rows == e["rows_written"], e["path"]  # every row accounted for
        assert report.passed, e["path"]