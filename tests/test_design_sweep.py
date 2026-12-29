"""Faults found in the 2026-12-29 design sweep, each pinned so it can't come back quietly."""
import re
from pathlib import Path

import pandas as pd
import pytest

from market_skew import allocation, bought, picks
from market_skew.ui import fmt, holdings_view, plain, server, value_view, views

UI = Path(server.__file__).parent
FUNDS = {s: {"timing": "wait", "price": 1.0, "label": "OK", "why": "w"} for s in ("QQQ", "SCHD", "VOO")}


@pytest.mark.parametrize("strategy", list(allocation.STRATEGIES))
def test_picks_plan_is_the_first_screens_split(monkeypatch, strategy):
    saved = {"amounts": {server.month_key(): {"tfsa": 0.0, "usd": 20000.0}}, "invest": {"tfsa_max": 0.0, "strategy": strategy}}
    monkeypatch.setattr(server, "prefs", lambda: saved)
    monkeypatch.setattr(server.holdings, "load", lambda: [])
    seen = {}
    monkeypatch.setattr(server.views, "picks_page", lambda shown, *_: seen.update(shown) or "")
    server._picks({"funds": FUNDS, "swing": [], "stocks": []})
    home = server.month_plan(20000.0, {"funds": FUNDS, "swing": []}, saved)["lines"]
    assert [(x["symbol"], x["rand"]) for x in seen["plan_lines"]] == [(x["symbol"], x["rand"]) for x in home]
    assert {x["symbol"] for x in home} == set(allocation.STRATEGIES[strategy]["funds"])


def test_every_strategy_splits_the_whole_amount_and_a_better_signal_never_gets_less():
    stock = {"symbol": "A", "entry": 1.0, "stop": 1.0, "target": 1.0, "until": "2027-01-01"}
    for name, chosen in allocation.STRATEGIES.items():
        lines = allocation.allocate(100000, {"VOO": {"timing": "add"}}, [stock], strategy=name)
        by = {x["symbol"]: x["rand"] for x in lines}
        assert sum(by.values()) == 100000 and by["A"] == 30000
        assert by["VOO"] == max(by[s] for s in chosen["funds"])


def test_a_holding_with_no_name_in_the_scan_shows_its_ticker():
    day = pd.DataFrame([{"symbol": "ZZZ", "name": float("nan"), "bucket": "Chase", "close": 1.0, "ret_1m": 0.0}])
    assert picks.holdings_check(day, {"ZZZ"})[0]["name"] == "ZZZ"


def test_the_editor_keeps_a_holdings_kind():
    assert 'data-kind="core"' in holdings_view.holding_row({"symbol": "ZZZ", "account": "usd", "kind": "core"})
    assert "kind: tr.dataset.kind" in (UI / "app.js").read_text()


def test_market_answers_only_talk_about_funds_in_the_plan():
    assert set(plain.plan_funds({"funds": FUNDS, "plan_funds": ("QQQ", "VGT", "VOO")})) == {"QQQ", "VOO"}
    assert set(plain.plan_funds({"funds": FUNDS})) == set(FUNDS)


def test_cheap_is_green_and_expensive_is_red():
    assert value_view.TAG["below bear"][1] == "up" and value_view.TAG["above bull"][1] == "down"


def test_a_dead_page_still_has_the_menu(monkeypatch):
    monkeypatch.setattr(server, "prefs", lambda: {})
    for path in ("/nothing", "/research/not a ticker"):
        code, html = server.render(path, {})
        assert code == 404 and 'href="/money"' in html and "That page isn&#x27;t here" in html.replace("isn't", "isn&#x27;t")


def test_a_company_card_steps_through_its_own_dates():
    assert 'href="/research/MU?date=2026-12-24"' in views._date_nav("research", {"date": "2026-12-28"}, ["2026-12-28", "2026-12-24"], "/research/MU")


def test_dates_read_as_words_and_odd_values_pass_through():
    assert fmt.day("2026-12-28") == "28 December 2026" and fmt.day("soon") == "soon" and fmt.day(None) == ""


def test_every_css_colour_used_is_defined():
    css = (UI / "app.css").read_text()
    inline = {"--w", "--side"}
    assert set(re.findall(r"var\((--[\w-]+)", css)) - inline <= set(re.findall(r"(--[\w-]+):", css))


def test_sortable_tables_keep_their_heading_out_of_the_rows():
    """A heading outside <thead> becomes the browser's first body: sorting did nothing and the search box crashed on it."""
    for name in ("views.py", "research_view.py"):
        text = (UI / name).read_text()
        assert text.count("sortable") == len(re.findall(r'sortable[^"]*"><thead>', text)) > 0


@pytest.mark.parametrize("strategy", list(allocation.STRATEGIES))
def test_a_tick_sticks_for_every_fund_in_every_strategy(strategy):
    options = {"stocks": False, "tfsa_max": 0.0, "strategy": strategy}
    shown = server.month_split(20000.0, {"funds": FUNDS, "swing": []}, {}, **options)
    for line in shown["lines"]:
        found, plan = bought.mark(shown, options, line["account"], line["symbol"], line["rand"], "2026-12-29")
        assert found and bought.read({"bought": {"2026-12": plan}}, "2026-12") == plan


def test_close_chart_labels_are_moved_apart_and_stay_inside():
    from market_skew.ui.levels_view import _spread
    for ys in ([30, 31, 32, 33], [5, 6], [60, 61, 62], [20], [10, 50]):
        got = _spread(ys, 12, 10, 61)
        ordered = sorted(got)
        assert all(b - a >= 11.99 for a, b in zip(ordered, ordered[1:])), got
        assert ordered[0] >= 10 and ordered[-1] <= 61, got
    assert _spread([10, 50], 12, 10, 61) == [10, 50]


def test_system_theme_leaves_the_window_colour_to_the_mac():
    from market_skew.ui import views
    page = lambda theme: views.shell("how", "How", "", None, [], "t", theme, {"state": "idle"})
    assert 'name="theme-color" content=""' in page("system")
    assert 'name="theme-color" content="#' in page("dark")


def test_a_small_amount_on_a_tie_goes_to_the_broadest_fund():
    from market_skew import allocation
    for key, plan in allocation.STRATEGIES.items():
        if "VOO" in plan["funds"]:
            lines = allocation.allocate_whole(allocation.MIN_LINE, {}, [], strategy=key)
            assert [x["symbol"] for x in lines] == ["VOO"], key


def test_equal_pieces_do_not_claim_a_bigger_share():
    from market_skew.ui import home_view
    fund = lambda s, r, t: {"symbol": s, "rand": r, "timing": t, "account": "usd", "kind": "fund"}
    equal = [fund("VOO", 2800, "add"), fund("SCHD", 2800, "wait"), fund("BND", 2800, "wait")]
    tilted = [fund("VOO", 3800, "add"), *equal[1:]]
    assert "bigger share" not in home_view._reason(equal[0], {"lines": equal})
    assert "bigger share" in home_view._reason(tilted[0], {"lines": tilted})


def test_one_source_is_not_conviction_and_a_neutral_answer_counts():
    from market_skew import conviction
    assert conviction.batch_scores({"A": {"analyst": 0.6}}) == {}
    four = {"analyst": 0.6, "news": 0.0, "insiders": 0.0, "institutions": 0.0}
    assert 0 < conviction.batch_scores({"A": four})["A"] < 25


def _yahoo(monkeypatch, module, **tables):
    fake = type("Ticker", (), tables)()
    monkeypatch.setattr(module.yf, "Ticker", lambda symbol: fake)


def test_grants_and_gifts_are_not_insider_sales(monkeypatch):
    from market_skew import insiders, yahoo_info
    monkeypatch.setattr(yahoo_info, "get", lambda symbol: {})
    text = ["Sale at price 10.00 per share.", "Stock Gift at price 0.00 per share.", "", None, "Purchase at price 9.00 per share."]
    _yahoo(monkeypatch, insiders, insider_transactions=pd.DataFrame({"Text": text}))
    assert insiders._insider_data_yahoo("A") == {"recent_buys": 1, "recent_sells": 1}


def test_headlines_and_recent_grade_changes_are_read(monkeypatch):
    from market_skew import news_signal, sentiment, yahoo_info
    monkeypatch.setattr(yahoo_info, "get", lambda symbol: {})
    _yahoo(monkeypatch, news_signal, news=[{"id": "1", "content": {"title": "Profit beat"}}])
    assert news_signal._fetch_one("A")["positive_words"] == 2
    now = pd.Timestamp.now()
    grades = pd.DataFrame({"Action": ["up", "main", "down"]}, index=[now, now, now - pd.Timedelta(days=400)])
    _yahoo(monkeypatch, sentiment, upgrades_downgrades=grades)
    assert sentiment._fetch_one("A") == {"recent_upgrades": 1, "recent_downgrades": 0}


def test_conviction_stops_when_yahoo_refuses_or_time_runs_out(monkeypatch):
    from market_skew import conviction_run as run
    asked = []
    names = ("analyst", "earnings_revisions", "insiders", "short_interest", "institutions", "sentiment", "news_signal", "supply_chain")
    for name in names:
        monkeypatch.setattr(getattr(run, name), "batch_signals", lambda syms, *a: asked.append(syms[0]) or {})
    run._fetch_yahoo_signals([f"S{i}" for i in range(50)], {})
    assert len(set(asked)) == run.MAX_REFUSED
    asked.clear()
    ticks = iter([0, 0, run.MAX_SECONDS + 1])
    run._fetch_yahoo_signals(["A", "B", "C"], {}, clock=lambda: next(ticks))
    assert set(asked) == {"A"}


def test_a_badly_saved_radar_file_does_not_break_the_page(monkeypatch, tmp_path):
    from market_skew import radar
    monkeypatch.setattr(radar, "_FILE", tmp_path / "radar.json")
    for raw in (b'[{"symbol": "A", "thesis": "it\x92s"}]', b"{}", b"nope"):
        radar._FILE.write_bytes(raw)
        assert radar.load() == []


def test_a_holding_counted_at_cost_says_so():
    from market_skew import rebalance
    mine = [{"symbol": "ZZZ", "account": "usd", "units": 2, "avg_price": 10.0}]
    vals = rebalance.values(mine, {}, {}, 18.0)
    assert vals[0]["rand"] == 360 and "ZZZ: no price in the last scan" in holdings_view.panels(mine, vals)
    assert "no price in the last scan" not in holdings_view.panels(mine, rebalance.values(mine, {"ZZZ": 11.0}, {}, 18.0))
