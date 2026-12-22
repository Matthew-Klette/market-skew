"""One amount in, whole-rand lines out: the split behind the first screen."""
import datetime as dt

import pytest

from market_skew import allocation, money_rules, monthly

TODAY = dt.date(2026, 12, 16)
WAIT = {s: {"timing": "wait", "why": "x"} for s in ("QQQ", "SCHD", "VOO")}
VOO_ADD = {**WAIT, "VOO": {"timing": "add", "why": "It dipped."}}
PICKS = [dict(symbol=s, name=s, entry=10.0, stop=9.0, target=12.0, until="2027-01-12") for s in ("AAA", "BBB", "CCC")]


def split(amount, signals=WAIT, picks=(), money=None, **options):
    return monthly.split(amount, signals, list(picks), 17.5, money=money or {}, today=TODAY, **options)


def by(result):
    return {x["symbol"]: x["rand"] for x in result["lines"]}


@pytest.mark.parametrize("raw, want", [("5000", 5000), ("5 000", 5000), ("R5,000", 5000), ("r 5.000", 5000), ("5000,50", 5000.5), ("5000.50", 5000.5),
                                       (" R 1,234,567.89 ", 1234567.89), ("5\u00a0000", 5000), ("0", 0), ("", None), ("  ", None), (None, None), (5000, 5000), (750.4, 750.4)])
def test_amounts_are_read_the_way_people_type_them(raw, want):
    assert monthly.parse_amount(raw) == want


@pytest.mark.parametrize("raw", ["abc", "-5", "5k", "1e5", "nan", "inf", "5,00,0", "12.34.56", "<b>", "99999999999999", True, [], float("nan"), -1])
def test_nonsense_is_refused_with_a_plain_message(raw):
    with pytest.raises(ValueError):
        monthly.parse_amount(raw)


@pytest.mark.parametrize("amount", [1, 99, 499, 500, 501, 777, 3833, 3834, 4000, 4332, 4333, 4334, 5000, 7500, 8000, 12345, 46000, 250000])
@pytest.mark.parametrize("money", [{}, {"tfsa_year": 3000.0}, {"tfsa_year": 45700.0}, {"tfsa_year": 46000.0}, {"tfsa_year": 44000.0}])
@pytest.mark.parametrize("picks", [(), PICKS])
@pytest.mark.parametrize("cap", [None, 0, 3000])
def test_lines_always_add_up_stay_whole_and_are_never_crumbs(amount, money, picks, cap):
    r = split(amount, VOO_ADD, picks, money, tfsa_max=cap)
    rands = [x["rand"] for x in r["lines"]]
    assert sum(rands) == amount == r["total"] and all(isinstance(x, int) and x > 0 for x in rands)
    assert r["tfsa"] + r["usd"] == amount
    assert len(rands) == 1 or min(rands) >= allocation.MIN_LINE
    assert r["tfsa"] <= max(money_rules.TFSA_YEAR - money.get("tfsa_year", 0), 0)
    if cap is not None:
        assert r["tfsa"] <= cap


def test_five_thousand_fills_the_tfsa_month_and_puts_the_rest_in_one_fund():
    r = split(5000, VOO_ADD, PICKS, {"tfsa_year": 3000.0})
    assert by(r) == {"STX500": money_rules.TFSA_MONTH, "VOO": 5000 - money_rules.TFSA_MONTH}
    assert [x["account"] for x in r["lines"]] == ["tfsa", "usd"]


def test_small_amounts_are_one_line():
    assert by(split(500, picks=PICKS)) == {"STX500": 500}
    assert by(split(500, money={"tfsa_year": 46000.0}, picks=PICKS)) == {"VOO": 500}  # a tie goes to the broadest fund


def test_a_leftover_too_small_for_its_own_line_stays_in_the_tfsa_when_there_is_room():
    assert by(split(4000)) == {"STX500": 4000}


def test_bigger_amounts_use_the_same_rules_as_the_usd_plan():
    r = split(13833, VOO_ADD, PICKS)
    want = {x["symbol"]: x["rand"] for x in allocation.allocate(10000, VOO_ADD, PICKS, 17.5)}
    assert by(r) == {"STX500": 3833, **want}
    assert sum(x["rand"] for x in r["lines"] if x["kind"] == "stock") == 3000


def test_single_stocks_can_be_switched_off():
    r = split(13833, VOO_ADD, PICKS, stocks=False)
    assert {x["symbol"] for x in r["lines"]} == {"STX500", "QQQ", "SCHD", "VOO"}


def test_stock_slices_under_the_smallest_line_go_back_to_the_funds():
    lines = allocation.allocate_whole(3000, WAIT, PICKS, 17.5)  # 30% of 3,000 is 450 a pick
    assert [x["kind"] for x in lines] == ["fund"] * 3 and sum(x["rand"] for x in lines) == 3000


def test_tfsa_reason_says_what_limited_it():
    assert split(5000)["tfsa_why"] == "month"
    assert split(5000, money={"tfsa_year": 45000.0})["tfsa_why"] == "room"
    assert split(5000, tfsa_max=1000)["tfsa_why"] == "cap"
    assert split(1000)["tfsa_why"] == "fits"
    assert split(5000, money={"tfsa_year": 46000.0})["tfsa_why"] == "full"
    assert split(5000, money={"tfsa_life": 500000.0})["tfsa"] == 0


def test_zero_is_an_empty_split_and_decimals_round_to_whole_rand():
    assert split(0)["lines"] == [] and split(0)["total"] == 0
    assert split(999.6)["total"] == 1000


def test_no_scan_yet_still_splits():
    r = monthly.split(20000, {}, [], None, money={}, today=TODAY)
    assert sum(x["rand"] for x in r["lines"]) == 20000 and all(x["dollars"] is None for x in r["lines"] if x["account"] == "usd")


def test_lines_carry_the_fees_the_rest_of_the_app_uses():
    from market_skew import costs
    lines = {x["symbol"]: x for x in split(5000, VOO_ADD)["lines"]}
    assert lines["STX500"]["fee"] == costs.tfsa_line(3833)["fee"] and lines["VOO"]["fee"] == costs.usd_line(1167)["fee"]
