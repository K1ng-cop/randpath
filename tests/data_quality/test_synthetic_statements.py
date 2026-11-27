"""Data-quality tests for the synthetic statement generator.

The generator's manifest is the ground truth. These tests check that every
file agrees with it, so later pipeline tests can rely on both.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from ingestion.sources.synthetic.generator import FORMATS, generate

MONEY = re.compile(r"^-?\d+\.\d{2}$")
DATE_FORMATS = {"capitec_style": "%Y-%m-%d", "fnb_style": "%d/%m/%Y"}
BALANCE_COLUMN = {"capitec_style": 5, "fnb_style": 2}


# ---------- helpers ----------

def cents(value: str) -> int:
    assert MONEY.match(value), f"bad money value {value!r}"
    return int(Decimal(value) * 100)


def row_amount(fmt: str, row: list[str]) -> int:
    if fmt == "capitec_style":
        debit, credit = row[3], row[4]
        assert bool(debit) != bool(credit), f"expected exactly one of debit/credit: {row}"
        return cents(credit) if credit else -cents(debit)
    return cents(row[1])


def parse_date(fmt: str, value: str) -> date | None:
    try:
        return datetime.strptime(value, DATE_FORMATS[fmt]).date()
    except ValueError:
        return None


def read_rows(path: Path) -> tuple[list[str], list[list[str]]]:
    with path.open(newline="", encoding="utf-8") as f:
        header, *rows = list(csv.reader(f))
    return header, rows


def output_digest(out: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(out.rglob("*")):
        if p.is_file():
            h.update(p.relative_to(out).as_posix().encode())
            h.update(p.read_bytes())
    return h.hexdigest()


def run(tmp_path_factory, seed: int = 42) -> Path:
    out = tmp_path_factory.mktemp(f"synthetic-{seed}") / "output"
    generate(customers=20, months=6, end="2026-10", seed=seed, issue_rate=0.02, out=out)
    return out


# ---------- fixtures ----------

@pytest.fixture(scope="session")
def output(tmp_path_factory) -> Path:
    return run(tmp_path_factory)


@pytest.fixture(scope="session")
def manifest(output) -> dict:
    return json.loads((output / "manifest.json").read_text())


# ---------- tests ----------

def test_every_manifest_file_exists_with_expected_shape(output, manifest):
    assert manifest["files"], "manifest lists no files"
    for e in manifest["files"]:
        header, rows = read_rows(output / e["path"])
        duplicates = sum(1 for i in e["issues"] if i["type"] == "duplicate_line")
        assert tuple(header) == FORMATS[e["statement_format"]].columns, e["path"]
        assert len(rows) == e["rows_written"] == e["transactions"] + duplicates, e["path"]


def test_manifest_totals_roll_forward(manifest):
    for e in manifest["files"]:
        expected = e["opening_balance_cents"] + e["credits_cents"] - e["debits_cents"]
        assert expected == e["closing_balance_cents"], e["path"]


def test_balances_roll_forward_row_by_row(output, manifest):
    for e in manifest["files"]:
        fmt = e["statement_format"]
        issues = {i["row"]: i["type"] for i in e["issues"]}
        _, rows = read_rows(output / e["path"])
        balance = e["opening_balance_cents"]
        for n, row in enumerate(rows, start=1):
            kind = issues.get(n)
            if kind == "duplicate_line":
                assert row == rows[n - 2], f"{e['path']} row {n}: duplicate differs from the row above"
                continue
            row_balance = cents(row[BALANCE_COLUMN[fmt]])
            if kind == "missing_amount":
                balance = row_balance  # amount unknown, so pick the chain up from the stated balance
                continue
            assert balance + row_amount(fmt, row) == row_balance, f"{e['path']} row {n}: balance break"
            balance = row_balance
        assert balance == e["closing_balance_cents"], f"{e['path']}: closing balance mismatch"


def test_dates_parse_and_fall_inside_the_period(output, manifest):
    for e in manifest["files"]:
        fmt = e["statement_format"]
        bad = {i["row"] for i in e["issues"] if i["type"] == "bad_date"}
        start, end = date.fromisoformat(e["period_start"]), date.fromisoformat(e["period_end"])
        _, rows = read_rows(output / e["path"])
        for n, row in enumerate(rows, start=1):
            posted = parse_date(fmt, row[0])
            if n in bad:
                assert posted is None, f"{e['path']} row {n}: expected an invalid date"
                continue
            assert posted is not None and start <= posted <= end, f"{e['path']} row {n}: {row[0]}"
            if fmt == "capitec_style":
                assert parse_date(fmt, row[1]) <= posted, f"{e['path']} row {n}: posted before transaction"


def test_injected_missing_amounts_are_empty(output, manifest):
    for e in manifest["files"]:
        columns = FORMATS[e["statement_format"]].amount_columns
        _, rows = read_rows(output / e["path"])
        for i in e["issues"]:
            if i["type"] == "missing_amount":
                assert all(rows[i["row"] - 1][c] == "" for c in columns), f"{e['path']} row {i['row']}"


def test_every_issue_type_and_an_overlap_are_present(manifest):
    kinds = {i["type"] for e in manifest["files"] for i in e["issues"]}
    assert kinds == {"bad_date", "missing_amount", "duplicate_line"}
    assert any(e["overlap_days"] for e in manifest["files"])


def test_consecutive_statements_chain(manifest):
    by_customer: dict[str, list[dict]] = {}
    for e in manifest["files"]:
        by_customer.setdefault(e["customer_id"], []).append(e)
    for files in by_customer.values():
        for prev, cur in zip(files, files[1:]):
            if cur["overlap_days"] == 0:
                assert cur["opening_balance_cents"] == prev["closing_balance_cents"], cur["path"]


def test_customers_are_unique_and_match_folders(output, manifest):
    _, rows = read_rows(output / "customers.csv")
    ids = [r[0] for r in rows]
    assert len(ids) == len(set(ids)) == 20
    assert {p.name for p in (output / "statements").iterdir()} == set(ids)
    assert {e["customer_id"] for e in manifest["files"]} == set(ids)


def test_same_seed_gives_identical_output(output, tmp_path_factory):
    assert output_digest(run(tmp_path_factory, seed=42)) == output_digest(output)


def test_different_seed_gives_different_output(output, tmp_path_factory):
    assert output_digest(run(tmp_path_factory, seed=7)) != output_digest(output)