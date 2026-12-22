import json

import pytest

from market_skew.ui import home_view, routes, server, views


@pytest.fixture
def app(tmp_path, monkeypatch):
    real = server.store.connect
    monkeypatch.setattr(server, "PREFS", tmp_path / "prefs.json")
    monkeypatch.setattr(server.store, "connect", lambda *a, **k: real(tmp_path / "t.db"))
    monkeypatch.setattr(server.holdings, "load", lambda *a: [])
    monkeypatch.setattr(server.holdings, "excluded", lambda *a: set())
    return server


def saved():
    return json.loads(server.PREFS.read_text())


def test_first_screen_is_one_amount_box_and_three_links(app):
    code, html = app.render("/", {})
    assert code == 200 and "How much this month?" in html and html.count("data-home-amount") == 1
    nav = html[html.index('class="tabs"'):html.index("</nav>")]
    assert nav.count("<a ") == 3 and all(x in nav for x in ("This month", "My money", "More"))
    assert "data-run" not in html and 'class="chat"' not in html


def test_every_page_is_still_reachable_from_more(app):
    html = app.render("/more", {})[1]
    for key, path, label in views.TABS:
        if key not in ("home", "money", "more"):
            assert f'href="{path}"' in html and label in html
            code, page = app.render(path, {})
            assert code == 200 and 'href="/more" aria-current=true' in page
    assert "data-run" in html
    assert app.render("/money", {})[0] == 200


def test_split_route_answers_and_saves_only_when_told(app):
    code, out = routes.dispatch("/split", {"amount": "5 000", "stocks": True}, app)
    assert code == 200 and "R3,833" in out["html"] and "STX500" in out["html"] and "Adds up to <b>R5,000</b>" in out["html"]
    assert not server.PREFS.exists()
    routes.dispatch("/split", {"amount": "5 000", "stocks": False, "save": True}, app)
    assert saved()["amounts"][app.month_key()] == {"tfsa": 3833.0, "usd": 1167.0} and saved()["invest"]["stocks"] is False
    assert 'value="5,000"' in app.render("/", {})[1]


def test_blank_and_nonsense_never_overwrite_the_saved_amount(app):
    routes.dispatch("/split", {"amount": "5000", "save": True}, app)
    for raw in ("", "abc", "-5", "<script>"):
        code, out = routes.dispatch("/split", {"amount": raw, "save": True}, app)
        assert code == 200 and "<script>" not in out["html"] and "R3,833" not in out["html"]
    assert saved()["amounts"][app.month_key()]["tfsa"] == 3833.0


def test_zero_is_saved_and_says_so(app):
    out = routes.dispatch("/split", {"amount": "0", "save": True}, app)[1]
    assert "Nothing to split" in out["html"] and app.month_total() == (0.0, False)


def test_last_months_amount_is_carried_over_and_labelled(app):
    server.save_prefs({"amounts": {"2020-01": {"tfsa": 3000.0, "usd": 5000.0}, "2020-02": {"tfsa": 0.0, "usd": 0.0}}})
    assert app.month_total() == (8000.0, True)
    html = app.render("/", {})[1]
    assert 'value="8,000"' in html and "Same as last time" in html
    assert app.month_amounts() == {"tfsa": 3833.0, "usd": 4167.0}


def test_tfsa_limit_is_optional_and_checked(app):
    out = routes.dispatch("/split", {"amount": "8000", "tfsa_max": "3 000", "save": True}, app)[1]
    assert "R3,000" in out["html"] and saved()["invest"]["tfsa_max"] == 3000.0
    assert "R3,833" in routes.dispatch("/split", {"amount": "8000", "tfsa_max": "", "save": True}, app)[1]["html"]
    assert saved()["invest"]["tfsa_max"] is None
    assert "TFSA" in routes.dispatch("/split", {"amount": "8000", "tfsa_max": "lots"}, app)[1]["html"]


def test_names_from_the_scan_are_escaped():
    from market_skew import monthly
    pick = dict(symbol="<b>", name="<i>x</i>", entry=1.0, stop=0.9, target=1.2, until="2027-01-01")
    html = home_view.result(monthly.split(20000, {}, [pick], 17.5, money={}))
    assert "<i>x" not in html and "&lt;i&gt;x" in html


def test_money_and_picks_use_the_same_split(app):
    routes.dispatch("/split", {"amount": "8000", "save": True}, app)
    assert "R8,000" in app.render("/money", {})[1]
    assert app.month_amounts() == {"tfsa": 3833.0, "usd": 4167.0}
