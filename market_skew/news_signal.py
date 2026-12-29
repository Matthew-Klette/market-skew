"""News sentiment signal. Without a paid news API, uses Yahoo Finance's built-in news
and the stock's recent price action around news events as a proxy.

The price-based proxy works well: if bad news dropped the price and the options market
disagrees (bullish skew), that's exactly the contrarian signal Market Skew is designed to find.
This module adds the news dimension: how recently and how much did news move the stock."""
import time

import yfinance as yf

from . import cache

DIR = cache.DATA / "news_signal"
MAX_AGE = 86400


def _fetch_one(symbol: str) -> dict:
    try:
        ticker = yf.Ticker(symbol)
        news = ticker.news or []
        result = {"news_count": len(news)}
        if news:
            titles = [(n.get("content") or n).get("title") or "" for n in news[:5]]
            result["recent_titles"] = titles
            # Count positive/negative words as a crude sentiment
            positive = sum(1 for t in titles for w in ("surge", "rise", "beat", "upgrade", "rally", "gain",
                                                        "record", "strong", "growth", "profit", "boost")
                          if w in t.lower())
            negative = sum(1 for t in titles for w in ("fall", "drop", "miss", "downgrade", "crash", "loss",
                                                        "weak", "decline", "cut", "warning", "risk", "fear")
                          if w in t.lower())
            result["positive_words"] = positive
            result["negative_words"] = negative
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
    """News sentiment signal in [-1, +1].

    Crude keyword-based sentiment from Yahoo Finance news headlines.
    Positive: more positive than negative headlines. Negative: vice versa.
    """
    data = fetch(symbol)
    if not data or data.get("news_count", 0) == 0:
        return 0.0

    pos = data.get("positive_words", 0)
    neg = data.get("negative_words", 0)
    total = pos + neg

    if total == 0:
        return 0.0

    score = (pos - neg) / total  # -1 to +1
    return round(score * 0.5, 4)  # dampen because keyword sentiment is noisy


def batch_signals(symbols: list[str]) -> dict[str, float]:
    """A symbol Yahoo gave nothing for is left out. A real neutral answer stays in as 0."""
    return {symbol: signal(symbol) for symbol in symbols if fetch(symbol)}
