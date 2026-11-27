"""Reference data for the synthetic statement generator.

Everything here is invented test data. Merchant names only appear as
statement descriptions. All amounts are in cents (R1.00 = 100).
"""
from __future__ import annotations

from dataclasses import dataclass

STATEMENT_FORMATS = ("capitec_style", "fnb_style")

FIRST_NAMES = (
    "Thabo", "Lerato", "Sipho", "Naledi", "Ayanda", "Pieter", "Anele", "Zanele",
    "Johan", "Fatima", "Themba", "Keabetswe", "Ruan", "Nomsa", "Ahmed", "Lindiwe",
    "Mpho", "Chantal", "Bongani", "Precious",
)
LAST_NAMES = (
    "Nkosi", "Mokoena", "van der Merwe", "Naidoo", "Botha", "Khumalo", "Mahlangu",
    "Pillay", "Smith", "Ndlovu", "Jacobs", "Molefe", "Adams", "Pretorius", "Zulu",
)
EMPLOYERS = (
    "FYNBOS FOODS", "HIGHVELD ENGINEERING", "MZANSI CALL CENTRE",
    "DRAKENSBERG CONSULTING", "KAROO LOGISTICS", "TABLE BAY SOFTWARE",
)


@dataclass(frozen=True)
class Segment:
    name: str
    income_type: str
    income_description: str
    income_min_cents: int
    income_max_cents: int
    payday: int | None  # day of month; None = irregular income
    weight: int  # relative share of customers


SEGMENTS = (
    Segment("student", "allowance", "ALLOWANCE TRANSFER", 150_000, 400_000, 1, 15),
    Segment("first_job", "salary", "SALARY {employer}", 900_000, 1_800_000, 25, 20),
    Segment("professional", "salary", "SALARY {employer}", 2_500_000, 6_000_000, 25, 25),
    Segment("family", "salary", "SALARY {employer}", 2_000_000, 4_500_000, 25, 20),
    Segment("self_employed", "irregular", "EFT CREDIT CLIENT PAYMENT", 800_000, 4_000_000, None, 12),
    Segment("retiree", "pension", "PENSION PAYMENT", 600_000, 2_000_000, 1, 8),
)


@dataclass(frozen=True)
class FixedCost:
    description: str
    category: str
    day: int
    pct_min: float  # share of monthly income
    pct_max: float
    probability: float  # chance a customer has this debit order


FIXED_COSTS = (
    FixedCost("DEBIT ORDER RENT", "housing", 1, 25, 35, 0.75),
    FixedCost("DEBIT ORDER MEDICAL AID", "medical_aid", 1, 5, 9, 0.40),
    FixedCost("DEBIT ORDER CELLPHONE CONTRACT", "telecoms", 3, 2, 4, 0.60),
    FixedCost("DEBIT ORDER DSTV", "entertainment", 5, 2, 4, 0.30),
    FixedCost("DEBIT ORDER VEHICLE FINANCE", "debt_repayment", 7, 8, 15, 0.35),
    FixedCost("DEBIT ORDER FUNERAL COVER", "insurance", 1, 1, 2, 0.35),
    FixedCost("TRANSFER TO SAVINGS", "savings", 26, 3, 10, 0.40),
)


@dataclass(frozen=True)
class VariableSpend:
    category: str
    prefix: str  # "" means no card posting delay
    merchants: tuple[str, ...]
    per_month: tuple[int, int]  # min and max transactions per month
    amount_cents: tuple[int, int]  # per transaction, for a R24,000 earner


VARIABLE_SPEND = (
    VariableSpend("groceries", "POS PURCHASE ", ("CHECKERS", "PICK N PAY", "SHOPRITE", "WOOLWORTHS FOOD", "SPAR"), (4, 10), (8_000, 120_000)),
    VariableSpend("takeaways", "POS PURCHASE ", ("KFC", "NANDOS", "STEERS", "MR D FOOD", "UBER EATS"), (1, 8), (6_000, 35_000)),
    VariableSpend("transport", "POS PURCHASE ", ("ENGEN", "SHELL", "SASOL", "UBER TRIP", "BOLT"), (2, 8), (5_000, 90_000)),
    VariableSpend("airtime_data", "PREPAID ", ("MTN AIRTIME", "VODACOM DATA", "TELKOM DATA"), (1, 4), (2_900, 30_000)),
    VariableSpend("electricity", "PREPAID ", ("ELECTRICITY",), (1, 3), (20_000, 100_000)),
    VariableSpend("shopping", "POS PURCHASE ", ("TAKEALOT", "MR PRICE", "CLICKS", "DIS-CHEM", "PEP"), (0, 5), (5_000, 150_000)),
    VariableSpend("subscriptions", "CARD PURCHASE ", ("NETFLIX", "SPOTIFY", "SHOWMAX"), (0, 2), (6_000, 20_000)),
    VariableSpend("cash", "", ("ATM WITHDRAWAL",), (0, 3), (20_000, 150_000)),
)

MONTHLY_FEES_CENTS = (0, 750, 1_500, 5_900, 7_500)