from market_skew import auto, broker, scan, store


def _patch(monkeypatch, report, stale, enabled=False, synced=None):
    calls = []
    monkeypatch.setattr(store, "report", lambda conn: report)
    monkeypatch.setattr(scan, "is_stale", lambda r: stale)
    monkeypatch.setattr(scan, "run", lambda log=print: calls.append("scan"))
    monkeypatch.setattr(broker, "enabled", lambda: enabled)
    monkeypatch.setattr(broker, "synced_for", lambda conn: synced)
    monkeypatch.setattr(broker, "safe_sync", lambda conn, body, date, log=print: calls.append(("paper", date)))
    monkeypatch.setattr(store, "DB_PATH", store.DB_PATH)  # real connect, tmp status from conftest
    return calls


def test_scans_when_no_report_covers_the_latest_close(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "connect", _fake_connect)
    calls = _patch(monkeypatch, {"date": "2026-11-20"}, stale=True)
    assert auto.run() == "scanned" and calls == ["scan"]


def test_only_updates_the_paper_fund_when_the_report_is_current(monkeypatch):
    monkeypatch.setattr(store, "connect", _fake_connect)
    calls = _patch(monkeypatch, {"date": "2026-11-20"}, stale=False, enabled=True, synced="2026-11-19")
    assert auto.run() == "paper" and calls == [("paper", "2026-11-20")]
    calls = _patch(monkeypatch, {"date": "2026-11-20"}, stale=False, enabled=True, synced="2026-11-20")
    assert auto.run() == "nothing" and calls == []


def test_does_nothing_while_a_scan_runs(monkeypatch):
    monkeypatch.setattr(store, "connect", _fake_connect)
    calls = _patch(monkeypatch, None, stale=True)
    monkeypatch.setattr(scan, "read_status", lambda: {"state": "running"})
    assert auto.run() == "busy" and calls == []


def test_plist_runs_at_login_on_a_timer_and_after_the_close():
    p = auto.plist("/x/python")
    assert p["RunAtLoad"] and p["StartInterval"] == 1800
    assert p["StartCalendarInterval"] == [{"Hour": 22, "Minute": 20}, {"Hour": 23, "Minute": 20}]
    assert p["ProgramArguments"][0] == "/x/python" and p["ProgramArguments"][-1] == "auto"


from contextlib import contextmanager


@contextmanager
def _fake_connect(*_a, **_k):
    yield None
