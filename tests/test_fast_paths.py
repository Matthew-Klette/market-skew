import datetime as dt
import types

import pandas as pd

from market_skew import alpaca_data, broker, market, prediction

NOW = dt.datetime(2026, 11, 24, 3, 0, tzinfo=dt.timezone.utc)


def _bar(day, close, volume):
    return {"t": f"{day}T05:00:00Z", "c": close, "v": volume}


def test_alpaca_bars_follow_pages_and_keep_yahoo_spellings():
    calls = []

    def fetch(url, params):
        calls.append(params)
        if params["page_token"] is None:
            return {"bars": {"BRK.B": [_bar("2026-11-20", 500.0, 10)]}, "next_page_token": "p2"}
        return {"bars": {"BRK.B": [_bar("2026-11-23", 505.0, 12)], "AAPL": [_bar("2026-11-23", 270.0, 99)]}}
    close, volume = alpaca_data.bars(["BRK-B", "AAPL", "^VIX"], "4mo", now=NOW, fetch=fetch)
    assert calls[0]["symbols"] == "BRK.B,AAPL" and calls[0]["adjustment"] == "all" and calls[0]["feed"] == "sip"
    assert calls[0]["end"] == "2026-11-24T02:44:00Z"  # 16 minutes back: the free plan's full-market delay
    assert list(close["BRK-B"]) == [500.0, 505.0] and volume.loc[pd.Timestamp("2026-11-23"), "AAPL"] == 99
    assert "^VIX" not in close


def test_prices_use_alpaca_and_fill_only_the_gaps_from_yahoo(monkeypatch):
    index = pd.to_datetime(["2026-11-20", "2026-11-23"])
    monkeypatch.setattr(alpaca_data, "enabled", lambda: True)
    monkeypatch.setattr(alpaca_data, "bars", lambda symbols, period: (pd.DataFrame({"SPY": [1.0, 2.0]}, index=index),
                                                                     pd.DataFrame({"SPY": [5.0, 6.0]}, index=index)))
    asked = []
    monkeypatch.setattr(market, "yahoo_prices", lambda symbols, period: asked.append(symbols) or (
        pd.DataFrame({"^VIX": [20.0, 21.0]}, index=index), pd.DataFrame({"^VIX": [0.0, 0.0]}, index=index)))
    close, volume = market.prices(["SPY", "^VIX"])
    assert asked == [["^VIX"]] and list(close.columns) == ["SPY", "^VIX"] and close["^VIX"].iloc[-1] == 21.0


def test_prices_fall_back_to_yahoo_when_alpaca_fails(monkeypatch):
    monkeypatch.setattr(alpaca_data, "enabled", lambda: True)
    monkeypatch.setattr(alpaca_data, "bars", lambda symbols, period: (_ for _ in ()).throw(OSError("down")))
    monkeypatch.setattr(market, "yahoo_prices", lambda symbols, period: ("yahoo", symbols))
    assert market.prices(["SPY"]) == ("yahoo", ["SPY"])


def test_data_only_keys_never_turn_on_the_paper_fund(monkeypatch):
    for name in ("ALPACA_PAPER_KEY", "ALPACA_PAPER_SECRET"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ALPACA_DATA_KEY", "k")
    monkeypatch.setenv("ALPACA_DATA_SECRET", "s")
    assert alpaca_data.enabled() and alpaca_data.keys() == ("k", "s") and not broker.enabled()


def test_one_model_load_gives_the_same_answers_as_one_name_at_a_time():
    loads = []

    def run_timesfm(contexts, horizon, positive):
        loads.append(len(contexts))
        return [[[c[-1] * 0.9, c[-1], c[-1] * 1.1]] * horizon for c in contexts]

    def forecast(dates, values, horizon, season, origins, predict):
        path = predict([values], horizon)[0]
        back = predict([values[:-horizon], values[:-2 * horizon]], horizon)
        return {"forecast": [{"q10": p[0], "q50": p[1], "q90": p[2]} for p in path],
                "backtest": {"mae": {"model": abs(back[0][0][1] - values[-horizon]), "naive": 1.0, "seasonal_naive": 1.0},
                             "coverage_10_90": 0.8}}
    module = types.SimpleNamespace(forecast=forecast, run_timesfm=run_timesfm)
    index = pd.bdate_range("2025-01-01", periods=300)
    closes = pd.DataFrame({"AAA": range(100, 400), "BBB": range(200, 500), "SHORT": [None] * 250 + list(range(50))}, index=index, dtype=float)
    batch = prediction.forecast_batch(["AAA", "BBB", "SHORT", "MISSING"], closes, module=module)
    single = {s: prediction.forecast(s, closes[s], runner=lambda path, s=s: __import__("json").dumps(
        forecast(None, list(closes[s].dropna()), prediction.HORIZON, 0, 0, lambda c, h: run_timesfm(c, h, True))))
        for s in ("AAA", "BBB")}
    assert loads[0] == 6 and set(batch) == {"AAA", "BBB"} and batch == single
