"""Social sentiment from public sources. Currently uses a simple proxy: Yahoo Finance's recommendation
trends and the stock's own trading characteristics as a proxy for retail interest.

A proper Reddit/StockTwits integration would need API keys or scraping, which breaks the
no-account-signup constraint. This module uses what's freely available from Yahoo's data."""
import time

import pandas as pd
import yfinance as yf

from . import cache, yahoo_info

DIR = cache.DATA / "sentiment"
MAX_AGE = 86400
RECENT_DAYS = 90


def _fetch_one(symbol: str) -> dict:
    try:
        ticker = yf.Ticker(symbol)
        info = yahoo_info.get(symbol)
        result = {}

        for key in ("recommendationMean", "numberOfAnalystOpinions", "averageVolume",
                     "averageVolume10days", "fiftyDayAverage", "twoHundredDayAverage",
                     "currentPrice", "regularMarketPrice"):
            if key in info and info[key] is not None:
                result[key] = info[key]

        try:
            grades = ticker.upgrades_downgrades
            if grades is not None and not grades.empty and "Action" in grades.columns:
                recent = grades[grades.index >= pd.Timestamp.now(tz=grades.index.tz) - pd.Timedelta(days=RECENT_DAYS)]
                result["recent_upgrades"] = int((recent["Action"] == "up").sum())
                result["recent_downgrades"] = int((recent["Action"] == "down").sum())
        except Exception:
            pass

        return result
    except Exception:
        return {}


def fetch(symbol: str) -> dict:
    path = DIR / f"{symbol}_.json"
    cached = cache.read(path)
    if cached and time.time() - cached.get("fetched_at", 0) < MAX_AGE:
        return cached
    data = _fetch_one(symbol)
    if not data:
        return cached or {}
    result = {**data, "fetched_at": time.time()}
    DIR.mkdir(parents=True, exist_ok=True)
    cache.write(path, result)
    return result


def signal(symbol: str) -> float:
    """Sentiment signal in [-1, +1] based on available proxies.

    Volume surge (10-day avg >> normal avg) = heightened interest.
    Price above 200-day MA = positive sentiment trend.
    Recent analyst upgrades vs downgrades.
    """
    data = fetch(symbol)
    if not data:
        return 0.0

    factors = []

    avg_vol = data.get("averageVolume")
    avg_vol_10 = data.get("averageVolume10days")
    if avg_vol and avg_vol_10 and avg_vol > 0:
        vol_surge = (avg_vol_10 - avg_vol) / avg_vol
        if vol_surge > 0.5:
            factors.append(0.3)  # unusual interest
        elif vol_surge > 0.2:
            factors.append(0.1)
        elif vol_surge < -0.3:
            factors.append(-0.1)  # fading interest

    price = data.get("currentPrice") or data.get("regularMarketPrice")
    sma200 = data.get("twoHundredDayAverage")
    sma50 = data.get("fiftyDayAverage")
    if price and sma200 and sma200 > 0:
        above200 = (price - sma200) / sma200
        factors.append(max(min(above200, 0.5), -0.5))
    if price and sma50 and sma50 > 0:
        above50 = (price - sma50) / sma50
        factors.append(max(min(above50 * 2, 0.3), -0.3))

    ups = data.get("recent_upgrades", 0)
    downs = data.get("recent_downgrades", 0)
    if ups + downs > 0:
        factors.append((ups - downs) / (ups + downs) * 0.3)

    if not factors:
        return 0.0
    return round(sum(factors) / len(factors), 4)


def batch_signals(symbols: list[str]) -> dict[str, float]:
    """A symbol Yahoo gave nothing for is left out. A real neutral answer stays in as 0."""
    return {symbol: signal(symbol) for symbol in symbols if fetch(symbol)}
