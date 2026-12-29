"""Analyst ratings and price targets from Yahoo Finance. Fetched per-stock, so only called on
names that survive the initial skew filter (Contrarian Bid bucket + watchlist). Cached per symbol per day.

Signal: consensus target vs current price, plus upgrade/downgrade trend."""
import time
from pathlib import Path

from . import cache, yahoo_info

DIR = cache.DATA / "analyst"
MAX_AGE = 86400  # daily


def _fetch_one(symbol: str) -> dict:
    """Analyst data for one stock. Returns {} on failure."""
    try:
        info = yahoo_info.get(symbol)
        targets = {}
        for key in ("targetMeanPrice", "targetMedianPrice", "targetHighPrice", "targetLowPrice",
                     "numberOfAnalystOpinions", "recommendationKey", "recommendationMean"):
            if key in info and info[key] is not None:
                targets[key] = info[key]
        current = info.get("currentPrice") or info.get("regularMarketPrice")
        if current:
            targets["currentPrice"] = current
        return targets
    except Exception:
        return {}


def _cache_path(symbol: str) -> Path:
    return DIR / f"{symbol}_.json"


def fetch(symbol: str) -> dict:
    """Cached analyst data for one symbol."""
    path = _cache_path(symbol)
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


def signal(symbol: str, current_price: float | None = None) -> float:
    """Analyst consensus as a signal in [-1, +1].

    Positive: target price above current (analysts expect upside).
    Negative: target below current, or strong sell recommendation.
    """
    data = fetch(symbol)
    if not data:
        return 0.0

    factors = []

    target = data.get("targetMeanPrice") or data.get("targetMedianPrice")
    price = current_price or data.get("currentPrice")
    if target and price and price > 0:
        upside = (target - price) / price  # e.g. 0.15 = 15% upside
        factors.append(max(min(upside, 1.0), -1.0))

    rec = data.get("recommendationMean")
    if rec is not None:
        # Yahoo scale: 1 = strong buy, 3 = hold, 5 = sell
        mapped = (3 - rec) / 2  # 1->1, 2->0.5, 3->0, 4->-0.5, 5->-1
        factors.append(max(min(mapped, 1.0), -1.0))

    if not factors:
        return 0.0
    return round(sum(factors) / len(factors), 4)


def batch_signals(symbols: list[str], spots: dict[str, float] | None = None) -> dict[str, float]:
    """A symbol Yahoo gave nothing for is left out. A real neutral answer stays in as 0."""
    return {symbol: signal(symbol, spots.get(symbol) if spots else None) for symbol in symbols if fetch(symbol)}
