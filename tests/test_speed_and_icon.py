import datetime as dt
import threading
import urllib.error
import urllib.request

from market_skew import market, scan
from market_skew.ui import server

TODAY = dt.date(2026, 11, 23)


def test_the_app_window_gets_the_app_icon_as_its_favicon(monkeypatch):
    monkeypatch.setattr(server, "_scan_if_stale", lambda: None)
    httpd, address = server.make_server(0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        with urllib.request.urlopen(address.rstrip("/") + "/favicon.ico", timeout=5) as reply:
            body, kind = reply.read(), reply.headers["Content-Type"]
    finally:
        httpd.shutdown()
    assert kind == "image/x-icon" and body == (server.ROOT / "app" / "AppIcon.ico").read_bytes()
    assert '<link rel="icon" href="/favicon.ico">' in server.views.shell("plan", "Plan", "", None, [], "t", "system", {})


def test_fetch_sorts_no_expiry_failures_from_other_failures(monkeypatch):
    monkeypatch.setattr(scan, "write_status", lambda **k: None)

    def chain(symbol, spot, today, retries, book):
        if symbol == "NVR":
            raise RuntimeError("NVR: NVR: no option expiries returned (throttled, or no listed options)")
        if symbol == "SLOW":
            raise RuntimeError("SLOW: timed out after 30s")
        return ("reading", "2026-12-18")
    monkeypatch.setattr(market, "chain_skew", chain)
    readings, empty = {}, set()
    failed = scan._fetch(["AAPL", "NVR", "SLOW"], {"AAPL": 1, "NVR": 1, "SLOW": 1}, TODAY, readings, 2, "x", lambda *a: None,
                         empty=empty)
    assert sorted(failed) == ["NVR", "SLOW"] and empty == {"NVR"} and set(readings) == {"AAPL"}


def test_a_rejected_post_still_answers_cleanly_after_its_body(monkeypatch):
    """Windows resets the connection when the server answers before reading the body; the page then saw no answer at all."""
    import json
    monkeypatch.setattr(server, "_scan_if_stale", lambda: None)
    httpd, address = server.make_server(0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        request = urllib.request.Request(address + "run", data=json.dumps({"pad": "x" * 20_000}).encode(),
                                         headers={"X-Skew-Token": "wrong", "Content-Type": "application/json"})
        try:
            urllib.request.urlopen(request, timeout=5)
            raise AssertionError("expected 403")
        except urllib.error.HTTPError as error:
            assert error.code == 403 and "restarted" in json.loads(error.read())["error"]
    finally:
        httpd.shutdown()
