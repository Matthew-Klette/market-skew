import json

from market_skew.ui import server


def test_defaults_when_unset_and_per_month_persistence(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "PREFS", tmp_path / "prefs.json")
    assert server.amounts_for("2026-11") == {"tfsa": 0.0, "usd": 0.0}
    server.save_amounts("2026-11", {"usd": 7000.0})
    server.save_amounts("2026-12", {"tfsa": 1000.0})
    assert server.amounts_for("2026-11") == {"tfsa": 0.0, "usd": 7000.0}
    assert server.amounts_for("2026-12") == {"tfsa": 1000.0, "usd": 0.0}
    assert json.loads((tmp_path / "prefs.json").read_text())["amounts"]["2026-11"]["usd"] == 7000.0


def test_saving_amounts_keeps_other_prefs(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "PREFS", tmp_path / "prefs.json")
    server.save_prefs({"theme": "dark"})
    server.save_amounts("2026-11", {"tfsa": 10.0})
    assert server.prefs()["theme"] == "dark"


def test_fresh_install_asks_for_the_amount_and_assumes_nothing(tmp_path, monkeypatch):
    real_connect = server.store.connect
    monkeypatch.setattr(server, "PREFS", tmp_path / "prefs.json")
    monkeypatch.setattr(server.store, "connect", lambda *a, **k: real_connect(tmp_path / "t.db"))
    assert server.month_total() == (None, False)
    code, html = server.render("/", {})
    assert code == 200 and "How much this month?" in html and 'value=""' in html and "No market scan yet" in html
    assert "No report yet" in server.render("/picks", {})[1]
    server.save_amounts(server.month_key(), {"usd": 1000.0})
    assert 'value="1,000"' in server.render("/", {})[1]


def test_an_unreadable_settings_file_is_set_aside_not_overwritten(tmp_path, monkeypatch):
    path = tmp_path / "prefs.json"
    path.write_text('{"accepted_terms": true, "money"')
    monkeypatch.setattr(server, "PREFS", path)
    server.save_prefs({"invest": {"total": 500}})
    assert server.prefs()["invest"] == {"total": 500}
    [kept] = tmp_path.glob("prefs.json.unreadable-*")
    assert "accepted_terms" in kept.read_text()
