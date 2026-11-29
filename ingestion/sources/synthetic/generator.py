"""Generate synthetic South African bank statements for RandPath.

Same seed, same output, byte for byte.

Usage (from the repo root):
    python -m ingestion.sources.synthetic.generator --customers 50 --months 6 --seed 42

Output in data/synthetic/output/ (git-ignored):
    customers.csv
    statements/<customer_id>/<format>_<YYYY-MM>.csv
    manifest.json   ground truth: expected totals and injected issues per file
"""
from __future__ import annotations

import argparse
import calendar
import csv
import json
import random
import shutil
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from ingestion.sources.synthetic import catalog

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_OUT = REPO_ROOT / "data" / "synthetic" / "output"

MAX_FIXED_SHARE = 0.60  # debit orders never take more than 60% of income
VARIABLE_SPEND_RANGE = (0.70, 1.05)  # share of what's left after debit orders
POSTING_LAG_DAYS = (0, 0, 0, 1, 2)  # card purchases can post a day or two later
OVERLAP_PROBABILITY = 0.15  # chance a statement repeats the last days of the previous one
OVERLAP_DAYS = 3


@dataclass
class Txn:
    txn_date: date
    posting_date: date
    description: str
    category: str
    amount_cents: int  # credits positive, debits negative
    balance_cents: int = 0


@dataclass
class Customer:
    customer_id: str
    first_name: str
    last_name: str
    segment: catalog.Segment
    statement_format: str
    employer: str
    monthly_income_cents: int
    opening_balance_cents: int
    fixed_costs: list[tuple[catalog.FixedCost, int]]
    monthly_fee_cents: int


@dataclass(frozen=True)
class StatementFormat:
    columns: tuple[str, ...]
    date_column: int
    amount_columns: tuple[int, ...]


FORMATS = {
    "capitec_style": StatementFormat(
        ("Posting Date", "Transaction Date", "Description", "Debit", "Credit", "Balance"), 0, (3, 4)
    ),
    "fnb_style": StatementFormat(("Date", "Amount", "Balance", "Description"), 0, (1,)),
}
BAD_DATES = {"capitec_style": "2026-13-45", "fnb_style": "31/02/2026"}


def money(cents: int) -> str:
    """Format cents as a decimal string without going through floats."""
    sign = "-" if cents < 0 else ""
    whole, part = divmod(abs(cents), 100)
    return f"{sign}{whole}.{part:02d}"


def make_customer(rng: random.Random) -> Customer:
    segment = rng.choices(catalog.SEGMENTS, weights=[s.weight for s in catalog.SEGMENTS])[0]
    income = rng.randint(segment.income_min_cents, segment.income_max_cents)

    # Debit orders in priority order (rent first), capped at MAX_FIXED_SHARE of income.
    # Both random draws always happen, so the sequence stays deterministic.
    fixed: list[tuple[catalog.FixedCost, int]] = []
    committed = 0
    for cost in catalog.FIXED_COSTS:
        has_it = rng.random() < cost.probability
        amount = round(income * rng.uniform(cost.pct_min, cost.pct_max) / 100)
        if has_it and committed + amount <= income * MAX_FIXED_SHARE:
            fixed.append((cost, amount))
            committed += amount

    return Customer(
        customer_id=str(uuid.UUID(int=rng.getrandbits(128), version=4)),
        first_name=rng.choice(catalog.FIRST_NAMES),
        last_name=rng.choice(catalog.LAST_NAMES),
        segment=segment,
        statement_format=rng.choice(catalog.STATEMENT_FORMATS),
        employer=rng.choice(catalog.EMPLOYERS),
        monthly_income_cents=income,
        opening_balance_cents=rng.randint(0, income),
        fixed_costs=fixed,
        monthly_fee_cents=rng.choice(catalog.MONTHLY_FEES_CENTS),
    )


def payday_for(year: int, month: int, day: int) -> date:
    """A payday that falls on a weekend is usually paid on the Friday before."""
    d = date(year, month, min(day, calendar.monthrange(year, month)[1]))
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def month_transactions(rng: random.Random, c: Customer, year: int, month: int) -> list[Txn]:
    dim = calendar.monthrange(year, month)[1]
    txns: list[Txn] = []

    def add(d: date, description: str, category: str, amount_cents: int, lag: int = 0) -> None:
        txns.append(Txn(d, d + timedelta(days=lag), description, category, amount_cents))

    # Income
    seg = c.segment
    if seg.payday is None:
        # Irregular income: 1-4 payments totalling 40%-160% of the usual month.
        target = round(c.monthly_income_cents * rng.uniform(0.4, 1.6))
        n = rng.randint(1, 4)
        cuts = sorted(rng.sample(range(1, target), n - 1))
        for start, end in zip([0, *cuts], [*cuts, target]):
            add(date(year, month, rng.randint(1, dim)), seg.income_description, "income", end - start)
    else:
        description = seg.income_description.format(employer=c.employer)
        add(payday_for(year, month, seg.payday), description, "income", c.monthly_income_cents)

    # Debit orders
    for cost, amount in c.fixed_costs:
        add(date(year, month, min(cost.day, dim)), cost.description, cost.category, -amount)

    # Day-to-day spending: the catalog sets the mix, the budget sets the total.
    # The budget uses the customer's usual income, so irregular earners still have bad months.
    fixed_total = sum(amount for _, amount in c.fixed_costs)
    budget = max(c.monthly_income_cents - fixed_total, 0)
    target = round(budget * rng.uniform(*VARIABLE_SPEND_RANGE))

    purchases = []
    for spend in catalog.VARIABLE_SPEND:
        for _ in range(rng.randint(*spend.per_month)):
            purchases.append((spend, rng.choice(spend.merchants), rng.randint(*spend.amount_cents), rng.randint(1, dim)))

    raw_total = sum(raw for _, _, raw, _ in purchases) or 1
    for spend, merchant, raw, day in purchases:
        amount = max(round(raw * target / raw_total), 100)  # at least R1.00
        lag = rng.choice(POSTING_LAG_DAYS) if spend.prefix else 0
        add(date(year, month, day), f"{spend.prefix}{merchant}", spend.category, -amount, lag)

    # Bank fee
    if c.monthly_fee_cents:
        add(date(year, month, dim), "MONTHLY ACCOUNT FEE", "bank_fees", -c.monthly_fee_cents)
    return txns


def build_timeline(rng: random.Random, c: Customer, months: list[tuple[int, int]]) -> list[Txn]:
    """All transactions in posting order, with a running balance."""
    txns = [t for y, m in months for t in month_transactions(rng, c, y, m)]
    txns.sort(key=lambda t: (t.posting_date, t.txn_date, t.amount_cents < 0))  # credits first on a day
    balance = c.opening_balance_cents
    for t in txns:
        balance += t.amount_cents
        t.balance_cents = balance
    return txns


def to_row(fmt_name: str, t: Txn) -> list[str]:
    if fmt_name == "capitec_style":
        debit = money(-t.amount_cents) if t.amount_cents < 0 else ""
        credit = money(t.amount_cents) if t.amount_cents > 0 else ""
        return [t.posting_date.isoformat(), t.txn_date.isoformat(), t.description, debit, credit, money(t.balance_cents)]
    return [t.posting_date.strftime("%d/%m/%Y"), money(t.amount_cents), money(t.balance_cents), t.description]


def inject_issues(rng: random.Random, fmt_name: str, rows: list[list[str]], rate: float):
    """Corrupt a small share of rows. Row numbers are 1-based, header excluded."""
    fmt = FORMATS[fmt_name]
    out: list[list[str]] = []
    issues: list[dict] = []
    for row in rows:
        roll = rng.random()
        if roll < rate:
            row = row.copy()
            row[fmt.date_column] = BAD_DATES[fmt_name]
            out.append(row)
            issues.append({"row": len(out), "type": "bad_date"})
        elif roll < 2 * rate:
            row = row.copy()
            for col in fmt.amount_columns:
                row[col] = ""
            out.append(row)
            issues.append({"row": len(out), "type": "missing_amount"})
        elif roll < 3 * rate:
            out.append(row)
            out.append(row.copy())
            issues.append({"row": len(out), "type": "duplicate_line"})
        else:
            out.append(row)
    return out, issues


def month_range(end: str, count: int) -> list[tuple[int, int]]:
    year, month = map(int, end.split("-"))
    months = []
    for _ in range(count):
        months.append((year, month))
        year, month = (year, month - 1) if month > 1 else (year - 1, 12)
    return months[::-1]


def generate(customers: int, months: int, end: str, seed: int, issue_rate: float, out: Path) -> dict:
    if out.exists():
        if any(out.iterdir()) and not (out / "manifest.json").exists():
            raise SystemExit(f"Refusing to delete {out}: it doesn't look like generator output.")
        shutil.rmtree(out)
    (out / "statements").mkdir(parents=True)

    month_list = month_range(end, months)
    manifest: dict = {
        "seed": seed,
        "months": [f"{y}-{m:02d}" for y, m in month_list],
        "issue_rate": issue_rate,
        "files": [],
    }
    customer_rows = []

    for i in range(customers):
        rng = random.Random(f"{seed}-{i}")
        c = make_customer(rng)
        timeline = build_timeline(rng, c, month_list)
        customer_rows.append([
            c.customer_id, c.first_name, c.last_name, c.segment.name,
            c.segment.income_type, money(c.monthly_income_cents), c.statement_format,
        ])

        folder = out / "statements" / c.customer_id
        folder.mkdir()
        for y, m in month_list:
            first, last = date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])
            overlap = (y, m) != month_list[0] and rng.random() < OVERLAP_PROBABILITY
            start = first - timedelta(days=OVERLAP_DAYS) if overlap else first

            lines = [t for t in timeline if start <= t.posting_date <= last]
            earlier = [t for t in timeline if t.posting_date < start]
            opening = earlier[-1].balance_cents if earlier else c.opening_balance_cents
            closing = lines[-1].balance_cents if lines else opening

            rows = [to_row(c.statement_format, t) for t in lines]
            rows, issues = inject_issues(rng, c.statement_format, rows, issue_rate)

            path = folder / f"{c.statement_format}_{y}-{m:02d}.csv"
            with path.open("w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(FORMATS[c.statement_format].columns)
                writer.writerows(rows)

            manifest["files"].append({
                "path": path.relative_to(out).as_posix(),
                "customer_id": c.customer_id,
                "statement_format": c.statement_format,
                "period_start": start.isoformat(),
                "period_end": last.isoformat(),
                "overlap_days": (first - start).days,
                "transactions": len(lines),
                "rows_written": len(rows),
                "opening_balance_cents": opening,
                "closing_balance_cents": closing,
                "credits_cents": sum(t.amount_cents for t in lines if t.amount_cents > 0),
                "debits_cents": sum(-t.amount_cents for t in lines if t.amount_cents < 0),
                "issues": issues,
            })

    with (out / "customers.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["customer_id", "first_name", "last_name", "segment",
                         "income_type", "monthly_income", "statement_format"])
        writer.writerows(customer_rows)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    issue_counts = Counter(i["type"] for f in manifest["files"] for i in f["issues"])
    print(f"customers        {customers}")
    print(f"statement files  {len(manifest['files'])}")
    print(f"rows written     {sum(f['rows_written'] for f in manifest['files'])}")
    print(f"overlap files    {sum(1 for f in manifest['files'] if f['overlap_days'])}")
    for name, count in sorted(issue_counts.items()):
        print(f"  {name:<15}{count}")
    print(f"output           {out}")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--customers", type=int, default=50)
    parser.add_argument("--months", type=int, default=6)
    parser.add_argument("--end", default="2026-10", help="last statement month, YYYY-MM")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--issue-rate", type=float, default=0.01, help="chance per row of each issue type")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    generate(args.customers, args.months, args.end, args.seed, args.issue_rate, args.out)


if __name__ == "__main__":
    main()