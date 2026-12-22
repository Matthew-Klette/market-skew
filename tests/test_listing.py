import datetime as dt

import pandas as pd
import pytest

from market_skew import listing, market, store

TODAY = dt.date(2026, 12, 21)
SHIPPED = listing.SEED  # read before conftest points it at an empty folder


def frame(count=1200, **over):
    return pd.DataFrame([{"symbol": f"S{i}", "name": f"Company {i}", "sector": "Info Tech", "dvol_1d": float(i), "market_cap": 1e9, **over}
                         for i in range(count)])


def refuse():
    raise TimeoutError("timed out")


def test_a_good_answer_is_used_busiest_first_and_kept():
    got = listing.load(frame, TODAY)
    assert got["symbol"].iloc[0] == "S1199" and list(got.columns) == listing.COLUMNS
    assert listing.PATH.exists()


def test_when_nasdaq_is_quiet_the_last_good_list_is_used():
    listing.load(frame, TODAY)
    said = []
    got = listing.load(refuse, TODAY + dt.timedelta(days=3), log=said.append)
    assert len(got) == 1200 and got["symbol"].iloc[0] == "S1199"
    assert "timed out" in said[0] and "2026-12-21" in said[0]


def test_a_handful_of_stocks_counts_as_a_broken_answer_and_never_replaces_the_kept_one():
    listing.load(frame, TODAY)
    assert len(listing.load(lambda: frame(5), TODAY, log=lambda _: None)) == 1200


def _scanned(conn, date, count, dvol):
    conn.executemany("INSERT INTO stocks (date, symbol, sector, dvol_21) VALUES (?, ?, ?, ?)",
                     [(date, f"S{i}", "Energy", dvol + i) for i in range(count)])


def test_with_nothing_kept_the_list_is_rebuilt_from_earlier_scans(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "connect", lambda real=store.connect: real(tmp_path / "skew.db"))
    with store.connect() as conn:
        _scanned(conn, "2026-12-15", 1500, 1.0)
        _scanned(conn, "2026-12-16", 1100, 1e6)  # the newest reading wins
        _scanned(conn, "2026-09-01", 1600, 1e9)  # too old to count
        conn.execute("INSERT INTO sentinel VALUES ('2026-12-16', 'S7', ?)", ('{"symbol":"S7","name":"Seven Inc.","market_cap":5e9,"rank":1}',))
    got = listing.load(refuse, TODAY, log=lambda _: None).set_index("symbol")
    assert len(got) == 1500 and got.index[0] == "S1099"
    assert got.loc["S7", "name"] == "Seven Inc." and got.loc["S7", "market_cap"] == 5e9 and got.loc["S8", "name"] == "S8"


def _no_scans(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "connect", lambda real=store.connect: real(tmp_path / "empty.db"))


def test_a_new_install_starts_from_the_list_that_ships_with_the_app(tmp_path, monkeypatch):
    _no_scans(tmp_path, monkeypatch)
    monkeypatch.setattr(listing, "SEED", SHIPPED)
    said = []
    got = listing.load(refuse, TODAY, log=said.append)
    assert len(got) > 3000 and {"AAPL", "MSFT"} <= set(got["symbol"]) and "came with the app" in said[0]
    assert not listing.PATH.exists()  # the shipped list is never mistaken for a fresh one


def test_nothing_anywhere_says_so(tmp_path, monkeypatch):
    _no_scans(tmp_path, monkeypatch)
    with pytest.raises(RuntimeError, match="no saved one yet"):
        listing.load(refuse, TODAY, log=lambda _: None)


def test_the_scan_gives_nasdaq_seconds_not_a_minute(tmp_path, monkeypatch):
    _no_scans(tmp_path, monkeypatch)
    seen = {}

    def slow(request, timeout):
        seen["timeout"] = timeout
        raise TimeoutError("timed out")
    monkeypatch.setattr(market.urllib.request, "urlopen", slow)
    with pytest.raises(RuntimeError):
        market.listings(log=lambda _: None)
    assert seen["timeout"] == market.SCREENER_TIMEOUT_SECONDS <= 30
