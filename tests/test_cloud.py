import datetime as dt
import io
import json
import sqlite3
import urllib.error

import pytest

from market_skew import broker, cloud

PICK = {"symbol": "PAYC", "entry": 241.64, "stop": 215.5, "target": 293.93, "until": "2026-12-18", "name": "Paycom"}


class Opener:
    def __init__(self, reply=None, error=None):
        self.seen, self.reply, self.error = [], reply or {}, error

    def __call__(self, req, timeout):
        self.seen.append((req.get_method(), req.full_url, dict(req.header_items()), req.data))
        if self.error:
            raise self.error
        return io.BytesIO(json.dumps(self.reply).encode())


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv(cloud.URL_ENV, "https://paper.example.workers.dev/")
    monkeypatch.setenv(cloud.TOKEN_ENV, "secret-token")


def test_off_without_both_settings(monkeypatch):
    monkeypatch.delenv(cloud.URL_ENV, raising=False)
    monkeypatch.setenv(cloud.TOKEN_ENV, "x")
    assert not cloud.enabled()


def test_only_https_addresses_are_used(monkeypatch):
    monkeypatch.setenv(cloud.URL_ENV, "http://paper.example.workers.dev")
    monkeypatch.setenv(cloud.TOKEN_ENV, "x")
    assert not cloud.enabled()


def test_push_sends_only_what_the_cloud_trades_on(on):
    opener = Opener({"saved": True, "bought": 1, "lines": ["buy 0.3 PAYC"]})
    out = cloud.push([PICK], "2026-12-07", 17.5, opener=opener)
    method, url, headers, data = opener.seen[0]
    assert (method, url) == ("POST", "https://paper.example.workers.dev/picks")
    assert headers["Authorization"] == "Bearer secret-token"
    sent = json.loads(data)
    assert sent == {"date": "2026-12-07", "rate": 17.5, "picks": [{k: PICK[k] for k in ("symbol", "entry", "stop", "target", "until")}]}
    assert out["bought"] == 1


def test_state_reads_the_record(on):
    opener = Opener({"trades": [], "log": [{"at": "2026-12-07T21:20:00", "line": "hold ACN"}], "start": None})
    assert cloud.state(opener=opener)["log"][0]["line"] == "hold ACN"
    assert opener.seen[0][:2] == ("GET", "https://paper.example.workers.dev/state")


def test_errors_become_cloud_errors_without_the_token(on):
    err = urllib.error.HTTPError("u", 401, "no", {}, io.BytesIO(b'{"error":"unauthorised"}'))
    with pytest.raises(cloud.CloudError, match="401") as caught:
        cloud.state(opener=Opener(error=err))
    assert "secret-token" not in str(caught.value)
    with pytest.raises(cloud.CloudError, match="reach"):
        cloud.state(opener=Opener(error=urllib.error.URLError("dns")))


def test_a_busy_push_is_still_a_success(on):
    assert cloud.push([PICK], "2026-12-07", 17.5, opener=Opener({"saved": True})) == {"saved": True}


def test_a_broken_pick_is_refused_before_sending(on):
    opener = Opener()
    with pytest.raises(cloud.CloudError, match="missing"):
        cloud.push([{"symbol": "PAYC"}], "2026-12-07", 17.5, opener=opener)
    assert opener.seen == []


def test_safe_sync_pushes_to_the_cloud_and_never_trades_here(on, monkeypatch):
    pushed = []
    monkeypatch.setattr(cloud, "push", lambda picks, date, rate: pushed.append((picks, date)) or {"lines": ["hold ACN"]})
    monkeypatch.setattr(broker, "sync", lambda *a, **k: pytest.fail("traded locally"))
    conn = sqlite3.connect(":memory:")
    lines = []
    broker.safe_sync(conn, {"swing": [PICK]}, "2026-12-07", log=lines.append)
    assert pushed == [([PICK], "2026-12-07")]
    assert broker.synced_for(conn) == "2026-12-07"  # so the auto-update doesn't push again every 30 minutes
    assert lines == ["paper (cloud): hold ACN"]


def test_a_failed_push_is_retried_by_the_next_auto_update(on, monkeypatch):
    def boom(*_):
        raise cloud.CloudError("Could not reach the cloud")
    monkeypatch.setattr(cloud, "push", boom)
    conn = sqlite3.connect(":memory:")
    lines = []
    broker.safe_sync(conn, {"swing": [PICK]}, "2026-12-07", log=lines.append)
    assert broker.synced_for(conn) is None
    assert "Could not reach the cloud" in lines[0]








def test_skew_paper_pushes_to_the_cloud(on, monkeypatch, capsys):
    from market_skew import cli, store
    monkeypatch.setattr(store, "report", lambda conn: {"date": "2026-12-07", "swing": [PICK]})
    monkeypatch.setattr(cloud, "push", lambda picks, date, rate: {"lines": [f"buy {picks[0]['symbol']} for {date}"]})
    assert cli.cmd_paper(None) == 0
    assert "paper (cloud): buy PAYC for 2026-12-07" in capsys.readouterr().out
