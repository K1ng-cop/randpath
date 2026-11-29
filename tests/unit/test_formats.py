import pytest

from ingestion.extractors.formats import FORMATS, ParseError, detect_format, parse_money

CAPITEC, FNB = FORMATS


@pytest.mark.parametrize("text, cents", [
    ("123.45", 12345), ("-0.50", -50), ("100", 10000), ("1.5", 150),
    ("1,234.56", 123456), ("R1 234.56", 123456), ("-R12.00", -1200), (" 7.00 ", 700),
])
def test_parse_money_accepts(text, cents):
    assert parse_money(text, "x") == cents


@pytest.mark.parametrize("text", ["", "abc", "1,50", "12.345", "1.2.3", "12,34.00", "--5"])
def test_parse_money_rejects(text):
    with pytest.raises(ParseError) as err:
        parse_money(text, "x")
    assert err.value.rule == "invalid_amount"


def capitec_row(**overrides):
    row = {"Posting Date": "2026-10-03", "Transaction Date": "2026-10-02",
           "Description": "POS PURCHASE SPAR", "Debit": "84.20", "Credit": "", "Balance": "1915.80"}
    return {**row, **overrides}


def test_capitec_debit_becomes_negative():
    t = CAPITEC.parse(capitec_row())
    assert (t.amount_cents, t.balance_cents, t.currency) == (-8420, 191580, "ZAR")


def test_capitec_credit_is_positive():
    assert CAPITEC.parse(capitec_row(Debit="", Credit="25000.00")).amount_cents == 2_500_000


@pytest.mark.parametrize("overrides, rule", [
    ({"Debit": "", "Credit": ""}, "missing_amount"),
    ({"Debit": "10.00", "Credit": "10.00"}, "ambiguous_amount"),
    ({"Debit": "-10.00"}, "unexpected_sign"),
    ({"Posting Date": "2026-13-45"}, "invalid_date"),
    ({"Balance": "n/a"}, "invalid_balance"),
])
def test_capitec_rejects(overrides, rule):
    with pytest.raises(ParseError) as err:
        CAPITEC.parse(capitec_row(**overrides))
    assert err.value.rule == rule


def test_fnb_signed_amount_and_day_first_date():
    t = FNB.parse({"Date": "03/10/2026", "Amount": "-84.20", "Balance": "1915.80", "Description": "POS PURCHASE SPAR"})
    assert (str(t.posting_date), t.transaction_date, t.amount_cents) == ("2026-10-03", None, -8420)


def test_detect_format_ignores_case_and_spaces():
    assert detect_format([" date", "AMOUNT ", "Balance", "description"]) is FNB


def test_detect_format_rejects_unknown_header():
    with pytest.raises(ParseError) as err:
        detect_format(["When", "How much"])
    assert err.value.rule == "unknown_format"