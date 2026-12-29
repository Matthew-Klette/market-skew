"""The rand/dollar switch changes what is shown and typed, never what is saved."""
import json

import pytest

from market_skew.ui import fmt, goal_view, home_view, plan_view, routes, server, views


@pytest.fixture
def dollars():
    token = fmt.DOLLAR_RATE.set(20.0)
    yield
    fmt.DOLLAR_RATE.reset(token)


def test_rand_is_the_default():
    assert fmt.rand(10000) == "R10,000" and not fmt.in_dollars() and goal_view.compact(2_000_000) == "R2.0m"


def test_amounts_show_in_dollars_and_legal_limits_stay_in_rand(dollars):
    assert (fmt.rand(10000), fmt.rand(500), fmt.rand(0), fmt.zar(46000)) == ("$500", "$25.00", "$0", "R46,000")
    assert goal_view.compact(2_000_000) == "$100k" and "R46,000" in home_view._tfsa_reason("month")


def test_the_amount_box_shows_dollars_with_the_exact_rand_behind_it(dollars):
    split = {"total": 10010.0, "lines": [], "tfsa_why": "", "tfsa": 0, "usd": 0}
    html = home_view.page(split, False, True, 3000.0, 0, 0, None)
    assert 'data-currency="usd"' in html and 'value="500" data-exact="10010"' in html and 'value="150" data-exact="3000"' in html
    assert "R20.00 each; you still pay in rand" in html


def test_a_typed_dollar_amount_is_saved_as_rand_and_an_untouched_one_exactly(dollars):
    assert routes._typed({"currency": "usd", "amount": "500"})[0] == 10000
    assert routes._typed({"currency": "usd", "amount": "500", "amount_rand": "10010", "tfsa_max": "150", "tfsa_max_rand": "3001"})[0] == 10010
    assert routes._typed({"currency": "usd", "amount": "500", "tfsa_max": "150"})[1]["tfsa_max"] == 3000
    assert routes._typed({"currency": "zar", "amount": "500"})[0] == 500 and routes._typed({"amount": "500"})[0] == 500


def test_dollars_without_a_rate_are_refused_not_taken_for_rand():
    with pytest.raises(ValueError, match="exchange rate"):
        routes._typed({"currency": "usd", "amount": "500"})


def test_the_switch_is_saved_and_needs_a_rate(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "PREFS", tmp_path / "prefs.json")
    monkeypatch.setattr(server, "dollar_rate", lambda: None)
    assert "error" in routes.dispatch("/currency", {"currency": "usd"}, server)[1] and not server.PREFS.exists()
    monkeypatch.setattr(server, "dollar_rate", lambda: 20.0)
    assert routes.dispatch("/currency", {"currency": "usd"}, server) == (200, {"currency": "usd"})
    assert json.loads(server.PREFS.read_text())["currency"] == "usd"
    assert routes.dispatch("/currency", {"currency": "junk"}, server)[1] == {"currency": "zar"}


def test_the_plan_table_drops_the_second_dollar_column(dollars):
    html = plan_view.plan({"tfsa": 3000, "usd": 5000}, {}, 20.0, {})
    assert "In dollars, before costs" not in html and "$250" in html


def test_the_switch_marks_the_currency_in_use(dollars):
    html = views.shell("home", "This month", "", None, [], "t", "dark", {})
    assert 'data-show-in="usd" aria-label="Dollars" aria-pressed="true"' in html
