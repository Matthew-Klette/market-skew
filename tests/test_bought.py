"""Ticking picks off: what is in stays put, and the rest always adds up."""
import itertools
import json

import pytest

from market_skew import allocation, bought, monthly
from market_skew.ui import routes, server

WAIT = {s: {"timing": "wait"} for s in ("QQQ", "SCHD", "VOO")}
ADD = {**WAIT, "QQQ": {"timing": "add"}}
PICKS = [dict(symbol=s, name=s, entry=10.0, stop=9.0, target=12.0, until="2027-01-12") for s in ("AAA", "BBB")]
NEXT = [dict(p, symbol=s, name=s) for p, s in zip(PICKS, ("CCC", "DDD"))]
OPTIONS = {"stocks": True, "tfsa_max": None}


def show(plan, amount, signals=WAIT, picks=PICKS, options=OPTIONS, money=None):
    fresh = monthly.split(amount, signals, picks, 17.5, money=money or {}, **options)
    return bought.apply(plan, fresh, options, lambda usd: allocation.allocate_whole(usd, signals, [], 17.5))


def tick(plan, shown, *symbols, options=OPTIONS, signals=WAIT, picks=PICKS):
    for symbol in symbols:
        x = next(x for x in shown["lines"] if x["symbol"] == symbol and not x.get("done"))
        found, plan = bought.mark(shown, options, x["account"], symbol, x["rand"], "2026-12-17")
        assert found
        shown = show(plan, shown["total"], signals, picks, options)
    return plan, shown


def by(r):
    return {(x["symbol"], bool(x.get("done"))): x["rand"] for x in r["lines"]}


def test_a_new_scan_does_not_change_the_list_once_something_is_ticked():
    plan, before = tick(None, show(None, 13833), "STX500")
    after = show(plan, 13833, ADD, NEXT)
    assert by(after) == by(before) and after["done"] == 3833
    assert {"AAA", "BBB"} <= {x["symbol"] for x in after["lines"]}


def test_unticking_the_last_one_follows_the_scan_again():
    plan, shown = tick(None, show(None, 13833), "VOO")
    voo = next(x["rand"] for x in shown["lines"] if x["symbol"] == "VOO")
    assert bought.mark(shown, OPTIONS, "usd", "VOO", voo, None) == (True, None)


def test_a_line_that_is_no_longer_on_screen_is_not_ticked():
    assert bought.mark(show(None, 13833), OPTIONS, "usd", "VOO", 1, "2026-12-17") == (False, None)


@pytest.mark.parametrize("second", [0, 1, 400, 3833, 5000, 9000, 13833, 14000, 14333, 20000, 100000])
@pytest.mark.parametrize("stocks, cap", [(True, None), (False, None), (True, 0), (True, 5000)])
def test_changing_the_amount_keeps_the_ticks_and_the_rest_adds_up(second, stocks, cap):
    symbols = [x["symbol"] for x in show(None, 13833)["lines"]]
    options = {"stocks": stocks, "tfsa_max": cap}
    for count in range(1, len(symbols) + 1):
        for chosen in itertools.combinations(symbols, count):
            plan, first = tick(None, show(None, 13833), *chosen)
            r = show(plan, second, ADD, NEXT, options)
            into = {k: v for k, v in by(first).items() if k[1]}
            assert {k: v for k, v in by(r).items() if k[1]} == into
            assert r["total"] == sum(x["rand"] for x in r["lines"]) == max(second, sum(into.values())) == r["tfsa"] + r["usd"]
            rest = [x for x in r["lines"] if not x.get("done")]
            assert len(rest) == 1 or all(x["rand"] >= allocation.MIN_LINE for x in rest)
            assert len({(x["account"], x["symbol"], bool(x.get("done"))) for x in r["lines"]}) == len(r["lines"])
            singles = [x for x in rest if x["kind"] == "stock"]
            if singles:
                held = [x for x in r["lines"] if x["kind"] == "stock"]
                assert stocks and len(held) <= 2 and sum(x["rand"] for x in held) <= 0.3 * r["usd"] + 1
            if any(x["account"] == "tfsa" for x in rest):
                assert r["tfsa"] <= (3833 + allocation.MIN_LINE if cap is None else cap)


def test_money_on_top_of_a_ticked_pick_joins_it_when_ticked_too():
    plan, shown = tick(None, show(None, 3833), "STX500")
    more = show(plan, 4833)
    assert by(more) == {("STX500", True): 3833, ("VOO", False): 500, ("SCHD", False): 500}
    plan, _ = tick(plan, more, "VOO", "SCHD")
    more = show(plan, 5333)
    assert by(more)[("QQQ", False)] == 500  # the fund not bought yet comes first
    plan, _ = tick(plan, more, "QQQ")
    more = show(plan, 5833)  # every fund is in, so this goes on top of one
    assert by(more)[("VOO", True)] == 500 and by(more)[("VOO", False)] == 500
    assert by(tick(plan, more, "VOO")[1])[("VOO", True)] == 1000
    options = {"stocks": True, "tfsa_max": 5000}
    plan, _ = tick(None, show(None, 3833), "STX500")
    more = show(plan, 5000, options=options)
    assert by(more) == {("STX500", True): 3833, ("STX500", False): 1167}
    plan, joined = tick(plan, more, "STX500", options=options)
    assert by(joined) == {("STX500", True): 5000}


@pytest.mark.parametrize("entry", [None, [], {"total": 5}, {"total": 5, "options": {}, "lines": [{"account": "usd"}]}, {"total": 1, "options": {}, "lines": []},
                                   {"total": 9, "options": {}, "lines": [dict(account="tfsa", symbol="A", name="A", kind="fund", rand=5, done="2026-12-17")]}])
def test_a_damaged_entry_counts_as_nothing_ticked(entry):
    assert bought.read({"bought": {"2026-12": entry}}, "2026-12") is None and bought.read({"bought": 3}, "2026-12") is None


@pytest.fixture
def app(tmp_path, monkeypatch):
    real = server.store.connect
    monkeypatch.setattr(server, "PREFS", tmp_path / "prefs.json")
    monkeypatch.setattr(server.store, "connect", lambda *a, **k: real(tmp_path / "t.db"))
    monkeypatch.setattr(server.holdings, "load", lambda *a: [])
    monkeypatch.setattr(server.holdings, "excluded", lambda *a: set())
    server.save_prefs({"accepted_terms": "2026-12-01"})
    return server


def post(app, **body):
    return routes.dispatch("/bought", {"amount": "5 000", "stocks": True, "tfsa_max": "", **body}, app)


def test_ticking_is_saved_shown_again_and_undone(app):
    stx = dict(account="tfsa", symbol="STX500", rand=3833)
    code, out = post(app, **stx, on=True)
    assert code == 200 and not out["stale"] and "R3,833 is in, R1,167 to go" in out["html"] and out["html"].count(" checked") == 1
    html = app.render("/", {})[1]
    assert html.count("data-bought ") == 3 and "R3,833 is in" in html and 'value="5,000"' in html
    assert app.month_amounts() == {"tfsa": 3833.0, "usd": 1167.0}
    assert app.render("/picks", {})[0] == 200 and app.render("/money", {})[0] == 200
    saved = json.loads(server.PREFS.read_text())
    assert saved["amounts"][app.month_key()] == {"tfsa": 3833.0, "usd": 1167.0}
    out = post(app, **stx, on=False)[1]
    assert " checked" not in out["html"] and json.loads(server.PREFS.read_text())["bought"] == {}


def test_a_ticked_month_cannot_go_below_what_is_in(app):
    post(app, account="tfsa", symbol="STX500", rand=3833, on=True)
    out = routes.dispatch("/split", {"amount": "100", "save": True}, app)[1]
    assert "already ticked off R3,833" in out["html"] and app.month_total() == (3833.0, False)
    out = routes.dispatch("/split", {"amount": "5000", "save": True}, app)[1]
    assert "R3,833 is in, R1,167 to go" in out["html"]


def test_a_new_month_starts_unticked(app, monkeypatch):
    post(app, account="tfsa", symbol="STX500", rand=3833, on=True)
    monkeypatch.setattr(server, "month_key", lambda today=None: "2999-01")
    html = app.render("/", {})[1]
    assert 'value="5,000"' in html and " is in, " not in html and "Put in" not in html


def test_a_stale_or_odd_tick_saves_nothing(app):
    code, out = post(app, account="usd", symbol="VOO", rand=7, on=True)
    assert code == 200 and out["stale"] and "bought" not in json.loads(server.PREFS.read_text())
    for bad in ({"account": "x"}, {"rand": "3833"}, {"rand": True}, {"on": 1}, {"symbol": "<b>"}, {"amount": "abc"}, {"amount": ""}):
        assert post(app, **{**dict(account="tfsa", symbol="STX500", rand=3833, on=True), **bad})[0] == 400


def test_an_unticked_tfsa_line_follows_the_room_when_it_shrinks():
    plan, shown = tick(None, show(None, 6000), "VOO")
    assert by(shown)[("STX500", False)] == 3833
    r = show(plan, 6000, money={"tfsa_year": 45000.0})
    assert r["tfsa"] == 1000 and r["total"] == 6000 and by(r)[("VOO", True)] == by(shown)[("VOO", True)]


def test_updating_the_tfsa_figure_after_ticking_changes_nothing():
    plan, shown = tick(None, show(None, 6000), "STX500")
    assert by(show(plan, 6000, money={"tfsa_year": 46000.0})) == by(shown)


def test_unticking_a_held_up_month_saves_what_the_screen_shows(app):
    post(app, account="tfsa", symbol="STX500", rand=3833, on=True)
    fund = next(x for x in server.month_plan(5000.0, None, server.prefs())["lines"] if x["account"] == "usd")
    line = dict(account="usd", symbol=fund["symbol"], rand=fund["rand"])
    post(app, **line, on=True)
    routes.dispatch("/split", {"amount": "3000", "save": True}, app)
    assert app.month_total()[0] == 3833 + fund["rand"]
    out = post(app, amount="3000", **line, on=False)[1]
    assert "already ticked off R3,833" in out["html"] and app.month_total()[0] == 3833


@pytest.mark.parametrize("change", [{"tfsa_why": "x"}, {"tfsa_why": None}, {"symbol": "ZZZ"}])
def test_an_unknown_fund_or_reason_never_breaks_the_page(app, change):
    post(app, account="tfsa", symbol="STX500", rand=3833, on=True)
    saved = json.loads(server.PREFS.read_text())
    plan = saved["bought"][app.month_key()]
    if "symbol" in change:
        plan["lines"][1].update(change)
    else:
        plan.update(change)
    server.PREFS.write_text(json.dumps(saved))
    assert app.render("/", {})[0] == 200 and app.render("/picks", {})[0] == 200
