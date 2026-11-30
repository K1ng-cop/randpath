"""Validation rules for extracted statements.

Every rejection carries a rule name that matches docs/business_rules/validation_rules.md
and becomes quarantine.rejected_record.rule_name. Nothing is silently dropped: every
data row ends up either accepted or rejected, never both and never neither.

Usage:
    python -m ingestion.validators.statement_rules <file-or-folder> [...]
"""
from __future__ import annotations

import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from ingestion.extractors.formats import ParseError, StandardTransaction
from ingestion.extractors.statement import ExtractedStatement, MalformedLine, RawRow, extract_statement

EARLIEST_DATE = date(2000, 1, 1)
FUTURE_TOLERANCE = timedelta(days=1)
MAX_ABS_AMOUNT_CENTS = 1_000_000_000  # R10 million: anything bigger is almost certainly a parsing problem
MAX_REJECTION_RATE = 0.20  # above this, the file is probably a format we misread


@dataclass(frozen=True)
class Accepted:
    row: RawRow
    transaction: StandardTransaction


@dataclass(frozen=True)
class Rejection:
    row_number: int
    rule: str
    detail: str
    row: RawRow | None = None  # set when the line could be split into columns (it goes to Bronze)
    raw_line: str | None = None  # set when it could not (it goes to quarantine.raw_line)


@dataclass
class ValidationReport:
    statement: ExtractedStatement
    accepted: list[Accepted] = field(default_factory=list)
    rejections: list[Rejection] = field(default_factory=list)
    file_rule: str | None = None
    file_detail: str | None = None

    @property
    def total_rows(self) -> int:
        return len(self.accepted) + len(self.rejections)

    @property
    def rejection_rate(self) -> float:
        return len(self.rejections) / self.total_rows if self.total_rows else 0.0

    @property
    def passed(self) -> bool:
        return self.file_rule is None
    

def check_transaction(t: StandardTransaction, today: date) -> tuple[str, str] | None:
    """Business rules for a single, already parsed transaction."""
    if not t.description:
        return "missing_description", "Description is empty"
    if t.transaction_date and t.transaction_date > t.posting_date:
        return "posted_before_transaction", f"transaction {t.transaction_date} is after posting {t.posting_date}"
    latest = today + FUTURE_TOLERANCE
    for name, d in (("posting_date", t.posting_date), ("transaction_date", t.transaction_date)):
        if d and not (EARLIEST_DATE <= d <= latest):
            return "date_out_of_range", f"{name}={d}, allowed {EARLIEST_DATE} to {latest}"
    if abs(t.amount_cents) > MAX_ABS_AMOUNT_CENTS:
        return "amount_out_of_range", f"amount_cents={t.amount_cents}"
    return None


def validate_statement(st: ExtractedStatement, today: date | None = None) -> ValidationReport:
    today = today or date.today()
    report = ValidationReport(st)

    # Walk every data line in file order, so a malformed line also breaks the balance chain.
    lines: list[RawRow | MalformedLine] = sorted([*st.rows, *st.malformed], key=lambda x: x.row_number)

    previous: Accepted | None = None  # last accepted row, while the balance chain is unbroken
    for line in lines:
        if isinstance(line, MalformedLine):
            report.rejections.append(
                Rejection(line.row_number, "wrong_column_count", line.reason, raw_line=",".join(line.cells))
            )
            previous = None
            continue

        try:
            t = st.statement_format.parse(line.values)
        except ParseError as err:
            report.rejections.append(Rejection(line.row_number, err.rule, err.detail, row=line))
            previous = None
            continue

        problem = check_transaction(t, today)
        if problem is None and previous is not None:
            expected = previous.transaction.balance_cents + t.amount_cents
            if expected != t.balance_cents:
                if line.row_sha256 == previous.row.row_sha256:
                    problem = ("duplicate_line", f"identical to row {previous.row.row_number}; the balance does not move")
                else:
                    problem = ("balance_break", f"expected balance {expected}, file says {t.balance_cents}")

        if problem:
            report.rejections.append(Rejection(line.row_number, *problem, row=line))
            if problem[0] != "duplicate_line":
                previous = None  # we no longer know the true balance; pick the chain up at the next good row
        else:
            previous = Accepted(line, t)
            report.accepted.append(previous)

    if report.total_rows == 0:
        report.file_rule, report.file_detail = "no_rows", "the file has a header but no data rows"
    elif report.rejection_rate > MAX_REJECTION_RATE:
        report.file_rule = "rejection_rate_exceeded"
        report.file_detail = f"{report.rejection_rate:.0%} of rows rejected (limit {MAX_REJECTION_RATE:.0%})"
    return report

def main(argv: list[str]) -> int:
    paths = [Path(a) for a in argv[1:]]
    if not paths:
        print(__doc__)
        return 2
    files = sorted(f for p in paths for f in ([p] if p.is_file() else p.rglob("*.csv")))

    accepted = 0
    row_rules: Counter[str] = Counter()
    file_rules: Counter[str] = Counter()
    for f in files:
        try:
            report = validate_statement(extract_statement(f))
        except ParseError as err:
            file_rules[err.rule] += 1
            continue
        accepted += len(report.accepted)
        row_rules.update(r.rule for r in report.rejections)
        if not report.passed:
            file_rules[report.file_rule] += 1

    print(f"files            {len(files)}  (failed {sum(file_rules.values())})")
    for rule, count in sorted(file_rules.items()):
        print(f"  {rule:<26}{count}")
    print(f"rows accepted    {accepted}")
    print(f"rows rejected    {sum(row_rules.values())}")
    for rule, count in sorted(row_rules.items()):
        print(f"  {rule:<26}{count}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
    
