import datetime as dt
import threading
import time

import pandas as pd
import pytest

from market_skew import market

TODAY = dt.date(2026, 11, 18)


def test_price_download_passes_a_timeout(monkeypatch):
    seen = {}
    index = pd.date_range("2026-11-10", periods=2)
    frame = pd.concat({"Close": pd.DataFrame({"SPY": [1.0, 2.0]}, index=index), "Volume": pd.DataFrame({"SPY": [5, 6]}, index=index)}, axis=1)

    def download(batch, **kw):
        seen.update(kw)
        return frame
    monkeypatch.setattr(market.yf, "download", download)
    market.prices(["SPY"])
    assert seen["timeout"] == market.PRICE_TIMEOUT_SECONDS and 0 < seen["timeout"] <= 120


def test_within_returns_raises_and_times_out():
    assert market._within(1, lambda x: x + 1, 1) == 2
    with pytest.raises(ValueError):
        market._within(1, lambda: (_ for _ in ()).throw(ValueError("boom")))
    release = threading.Event()
    started = time.monotonic()
    with pytest.raises(TimeoutError, match="timed out"):
        market._within(0.05, release.wait, 5)
    release.set()
    assert time.monotonic() - started < 2


def test_chain_fetch_is_wrapped_in_a_thread_timeout_of_30_seconds(monkeypatch):
    assert market.CHAIN_TIMEOUT_SECONDS == 30
    monkeypatch.setattr(market, "_pace", lambda: None)
    monkeypatch.setattr(market, "CHAIN_TIMEOUT_SECONDS", 0.05)
    release = threading.Event()
    monkeypatch.setattr(market, "_options_json", lambda symbol, epoch=None: release.wait(5) and {})
    with pytest.raises(RuntimeError, match="timed out"):
        market.chain_skew("AAA", 100.0, TODAY, retries=1)
    release.set()


DEC18 = 1797552000  # 2026-12-18 00:00 UTC
JAN15 = 1799971200  # 2027-01-15


def _yahoo(calls_made, dates=(DEC18, JAN15)):
    def reply(symbol, epoch=None):
        calls_made.append(epoch)
        out = {"expirationDates": list(dates)}
        if epoch is not None and epoch in dates:
            out["options"] = [{"expirationDate": epoch, "calls": [{"strike": 100.0}], "puts": [{"strike": 100.0}, {"strike": 90.0}]}]
        elif epoch is not None:
            out["options"] = [{"expirationDate": epoch, "calls": [], "puts": []}]  # what Yahoo does for an unknown date
        return out
    return reply


def _reading(monkeypatch):
    monkeypatch.setattr(market, "_pace", lambda: None)
    monkeypatch.setattr(market, "read_chain", lambda calls, puts, spot, years: ("reading", len(calls), len(puts)))


def test_a_normal_chain_still_reads_with_two_requests_when_nothing_is_remembered(monkeypatch):
    _reading(monkeypatch)
    made = []
    monkeypatch.setattr(market, "_options_json", _yahoo(made))
    assert market.chain_skew("AAA", 100.0, TODAY, retries=1) == (("reading", 1, 2), "2026-12-18")
    assert made == [None, DEC18]


def test_remembered_expiry_dates_make_a_chain_one_request_and_refresh_themselves(monkeypatch, tmp_path):
    from market_skew.expiries import Book
    _reading(monkeypatch)
    made = []
    monkeypatch.setattr(market, "_options_json", _yahoo(made, dates=(DEC18, JAN15, JAN15 + 7 * 86400)))
    book = Book(tmp_path / "e.json")
    book.remember("AAA", [DEC18, JAN15])
    assert market.chain_skew("AAA", 100.0, TODAY, retries=1, book=book) == (("reading", 1, 2), "2026-12-18")
    assert made == [DEC18] and len(book.dates("AAA")) == 3
    book.save()
    assert Book(tmp_path / "e.json").dates("AAA") == book.dates("AAA")


def test_a_remembered_expiry_that_is_gone_falls_back_to_the_list(monkeypatch, tmp_path):
    from market_skew.expiries import Book
    _reading(monkeypatch)
    made = []
    monkeypatch.setattr(market, "_options_json", _yahoo(made, dates=(JAN15,)))
    book = Book(tmp_path / "e.json")
    book.remember("AAA", [DEC18])
    assert market.chain_skew("AAA", 100.0, TODAY, retries=1, book=book) == (("reading", 1, 2), "2027-01-15")
    assert made == [DEC18, None, JAN15]


def test_no_expiry_dates_is_an_error_so_it_is_retried(monkeypatch):
    _reading(monkeypatch)
    monkeypatch.setattr(market, "_options_json", lambda symbol, epoch=None: {})
    with pytest.raises(RuntimeError, match="no option expiries"):
        market.chain_skew("AAA", 100.0, TODAY, retries=1)


def test_stocks_without_options_are_skipped_for_a_week_then_tried_again(tmp_path):
    from market_skew.expiries import Book
    book = Book(tmp_path / "e.json")
    book.remember("NVR", [DEC18])
    book.no_options(["NVR"], TODAY)
    book.save()
    again = Book(tmp_path / "e.json")
    assert again.skip("NVR", TODAY + dt.timedelta(days=6)) and not again.skip("NVR", TODAY + dt.timedelta(days=7))
    assert again.dates("NVR") == [] and not again.skip("AAPL", TODAY)
    again.remember("NVR", [DEC18])  # options listed after all
    assert not again.skip("NVR", TODAY)


def test_price_download_uses_a_fixed_thread_count_not_one_per_core(monkeypatch):
    seen = {}
    index = pd.date_range("2026-11-10", periods=2)
    frame = pd.concat({"Close": pd.DataFrame({"SPY": [1.0, 2.0]}, index=index), "Volume": pd.DataFrame({"SPY": [5, 6]}, index=index)}, axis=1)
    monkeypatch.setattr(market.yf, "download", lambda batch, **kw: seen.update(kw) or frame)
    market.prices(["SPY"])
    assert seen["threads"] == market.PRICE_THREADS == 10


def test_week_labels_avoid_the_mac_only_day_format():
    index = pd.bdate_range("2026-10-01", "2026-11-20")
    close = pd.DataFrame({"SPY": range(len(index)), "XLK": range(len(index))}, index=index, dtype=float) + 100
    out = market.weekly_relative(close, {"Tech": "XLK"})
    assert out["weeks"][-1] == "Nov 16–Nov 20" and out["weeks"][0] == "Oct 26–Oct 30"
