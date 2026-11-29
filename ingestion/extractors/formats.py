"""Statement formats RandPath can read, and how one raw row becomes a standard transaction.

Formats are versioned. When a bank changes its export, add a new version
instead of editing an old one, so every file already in Bronze stays explainable.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Callable

CURRENCY = "ZAR"

# Plain digits, or digits with comma thousands separators; up to two decimals.
# "1,50" (comma as decimal) is rejected rather than silently read as R150.
_MONEY = re.compile(r"^-?(\d+|\d{1,3}(,\d{3})+)(\.\d{1,2})?$")


class ParseError(ValueError):
    """A value could not be read. `rule` becomes quarantine.rejected_record.rule_name."""

    def __init__(self, rule: str, detail: str):
        super().__init__(f"{rule}: {detail}")
        self.rule = rule
        self.detail = detail


@dataclass(frozen=True)
class StandardTransaction:
    posting_date: date
    transaction_date: date | None
    description: str
    amount_cents: int  # credits positive, debits negative
    balance_cents: int
    currency: str = CURRENCY


def parse_money(value: str, field: str, rule: str = "invalid_amount") -> int:
    cleaned = value.strip().replace("\xa0", "").replace(" ", "").replace("R", "")
    if not _MONEY.match(cleaned):
        raise ParseError(rule, f"{field}={value!r}")
    return int(Decimal(cleaned.replace(",", "")) * 100)


def parse_date(value: str, pattern: str, field: str) -> date:
    try:
        return datetime.strptime(value.strip(), pattern).date()
    except ValueError:
        raise ParseError("invalid_date", f"{field}={value!r}, expected {pattern}") from None


def _non_negative(value: str, field: str) -> int:
    cents = parse_money(value, field)
    if cents < 0:
        raise ParseError("unexpected_sign", f"{field}={value!r} should not be negative")
    return cents


def _parse_capitec_style_v1(row: dict[str, str]) -> StandardTransaction:
    debit, credit = row["Debit"].strip(), row["Credit"].strip()
    if not debit and not credit:
        raise ParseError("missing_amount", "Debit and Credit are both empty")
    if debit and credit:
        raise ParseError("ambiguous_amount", "Debit and Credit are both filled")
    return StandardTransaction(
        posting_date=parse_date(row["Posting Date"], "%Y-%m-%d", "Posting Date"),
        transaction_date=parse_date(row["Transaction Date"], "%Y-%m-%d", "Transaction Date"),
        description=row["Description"].strip(),
        amount_cents=_non_negative(credit, "Credit") if credit else -_non_negative(debit, "Debit"),
        balance_cents=parse_money(row["Balance"], "Balance", rule="invalid_balance"),
    )


def _parse_fnb_style_v1(row: dict[str, str]) -> StandardTransaction:
    amount = row["Amount"].strip()
    if not amount:
        raise ParseError("missing_amount", "Amount is empty")
    return StandardTransaction(
        posting_date=parse_date(row["Date"], "%d/%m/%Y", "Date"),
        transaction_date=None,
        description=row["Description"].strip(),
        amount_cents=parse_money(amount, "Amount"),
        balance_cents=parse_money(row["Balance"], "Balance", rule="invalid_balance"),
    )


@dataclass(frozen=True)
class StatementFormat:
    name: str
    version: str
    columns: tuple[str, ...]
    parse: Callable[[dict[str, str]], StandardTransaction]

    @property
    def schema_version(self) -> str:
        return f"{self.name}/{self.version}"


FORMATS = (
    StatementFormat(
        "capitec_style", "v1",
        ("Posting Date", "Transaction Date", "Description", "Debit", "Credit", "Balance"),
        _parse_capitec_style_v1,
    ),
    StatementFormat(
        "fnb_style", "v1",
        ("Date", "Amount", "Balance", "Description"),
        _parse_fnb_style_v1,
    ),
)


def _normalise(header) -> tuple[str, ...]:
    return tuple(h.strip().lower() for h in header)


def detect_format(header: list[str]) -> StatementFormat:
    for fmt in FORMATS:
        if _normalise(header) == _normalise(fmt.columns):
            return fmt
    raise ParseError("unknown_format", f"no format matches header {header!r}")