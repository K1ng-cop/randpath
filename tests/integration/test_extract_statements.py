"""Extract every synthetic statement and check it against the manifest."""
import hashlib

import pytest

from ingestion.extractors.formats import ParseError
from ingestion.extractors.statement import extract_statement

EXPECTED_RULE = {"bad_date": "invalid_date", "missing_amount": "missing_amount"}


def test_every_synthetic_statement_extracts_as_the_manifest_says(synthetic):
    out, manifest = synthetic
    for e in manifest["files"]:
        path = out / e["path"]
        st = extract_statement(path)
        assert st.statement_format.name == e["statement_format"]
        assert st.content_sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
        assert len(st.rows) == e["rows_written"]
        assert not st.malformed and st.blank_lines == 0

        issues = {i["row"]: i["type"] for i in e["issues"]}
        for i, row in enumerate(st.rows):
            kind = issues.get(row.row_number)
            if kind in EXPECTED_RULE:
                with pytest.raises(ParseError) as err:
                    st.statement_format.parse(row.values)
                assert err.value.rule == EXPECTED_RULE[kind], f"{e['path']} row {row.row_number}"
            else:
                st.statement_format.parse(row.values)  # must not raise
            if kind == "duplicate_line":
                assert row.row_sha256 == st.rows[i - 1].row_sha256


def test_tolerates_bom_crlf_header_case_blank_lines_and_cp1252(tmp_path):
    path = tmp_path / "export.csv"
    text = "\ufeffdate,amount,balance,description\r\n03/10/2026,-45.00,955.00,CAFÉ ROMA\r\n\r\n"

    path.write_bytes(text.encode("utf-8"))
    st = extract_statement(path)
    assert (st.statement_format.name, st.encoding, len(st.rows), st.blank_lines) == ("fnb_style", "utf-8", 1, 1)

    path.write_bytes(text.replace("\ufeff", "").encode("cp1252"))
    st = extract_statement(path)
    assert st.encoding == "cp1252"
    assert st.rows[0].values["Description"] == "CAFÉ ROMA"


def test_wrong_column_count_is_reported_not_dropped(tmp_path):
    path = tmp_path / "short.csv"
    path.write_text("Date,Amount,Balance,Description\n03/10/2026,-45.00,955.00\n", encoding="utf-8")
    st = extract_statement(path)
    assert st.rows == ()
    assert st.malformed[0].row_number == 1


@pytest.mark.parametrize("content, rule", [("", "empty_file"), ("When,How much\n1,2\n", "unknown_format")])
def test_file_level_rejections(tmp_path, content, rule):
    path = tmp_path / "f.csv"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ParseError) as err:
        extract_statement(path)
    assert err.value.rule == rule