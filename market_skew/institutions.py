"""Institutional ownership signals from Yahoo Finance. Rising institutional ownership is bullish:
smart money is accumulating. Dropping ownership = institutions exiting. Cached daily per symbol."""
import time

import yfinance as yf

from . import cache, yahoo_info

DIR = cache.DATA / "institutions"
MAX_AGE = 86400


def _fetch_one(symbol: str) -> dict:
    try:
        ticker = yf.Ticker(symbol)
        info = yahoo_info.get(symbol)
        result = {}
        for key in ("heldPercentInstitutions", "floatShares", "sharesOutstanding"):
            if key in info and info[key] is not None:
                result[key] = info[key]

        holders = None
        try:
            holders = ticker.institutional_holders
        except Exception:
            pass
        if holders is not None and not holders.empty:
            result["top_holders"] = len(holders)
            if "pctHeld" in holders.columns:
                result["top10_pct"] = float(holders["pctHeld"].head(10).sum())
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
    """Institutional ownership signal in [-1, +1].

    High institutional ownership (>60%) = well-covered, consensus name.
    Very high (>90%) = crowded, less upside potential.
    Low (<20%) = under-owned, potential for discovery (mildly bullish for contrarian plays).
    """
    data = fetch(symbol)
    if not data:
        return 0.0

    pct = data.get("heldPercentInstitutions")
    if pct is None:
        return 0.0

    if pct > 0.90:
        return -0.2  # crowded
    elif pct > 0.70:
        return 0.1  # well-covered, stable
    elif pct > 0.40:
        return 0.0  # neutral
    elif pct > 0.20:
        return 0.15  # under-owned, room for accumulation
    else:
        return 0.2  # very under-owned, discovery potential


def batch_signals(symbols: list[str]) -> dict[str, float]:
    """A symbol Yahoo gave nothing for is left out. A real neutral answer stays in as 0."""
    return {symbol: signal(symbol) for symbol in symbols if fetch(symbol)}
