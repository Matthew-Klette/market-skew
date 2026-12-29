"""Insider trades from Yahoo Finance, which lists companies' Form 4 filings. Insider buying is one of the stronger bullish
signals: executives put their own money in. Insider selling is weaker (they sell for many reasons). Cached daily per symbol."""
import time

import yfinance as yf

from . import cache, yahoo_info

DIR = cache.DATA / "insiders"
MAX_AGE = 86400


def _insider_data_yahoo(symbol: str) -> dict:
    """Only open-market purchases and sales count. Stock grants, option exercises, gifts and blank rows are neither."""
    info = yahoo_info.get(symbol)
    result = {k: info[k] for k in ("heldPercentInsiders",) if info.get(k) is not None}
    try:
        rows = yf.Ticker(symbol).insider_transactions
    except Exception:
        rows = None
    if rows is not None and not rows.empty and "Text" in rows.columns:
        text = rows["Text"].fillna("").astype(str).str.strip().str.lower()
        result["recent_buys"] = int(text.str.startswith("purchase").sum())
        result["recent_sells"] = int(text.str.startswith("sale").sum())
    return result


def fetch(symbol: str) -> dict:
    path = DIR / f"{symbol}_.json"
    cached = cache.read(path)
    if cached and time.time() - cached.get("fetched_at", 0) < MAX_AGE:
        return cached
    data = _insider_data_yahoo(symbol)
    if not data:
        return cached or {}
    result = {**data, "fetched_at": time.time()}
    DIR.mkdir(parents=True, exist_ok=True)
    cache.write(path, result)
    return result


def signal(symbol: str) -> float:
    """Insider trading signal in [-1, +1].

    Strong positive: net insider buying in recent months.
    Weak negative: net insider selling (weaker because selling has many reasons).
    """
    data = fetch(symbol)
    if not data:
        return 0.0

    buys = data.get("recent_buys", 0)
    sells = data.get("recent_sells", 0)
    total = buys + sells

    if total == 0:
        held = data.get("heldPercentInsiders")
        if held is not None and held > 0.10:
            return 0.1  # high insider ownership is mildly bullish
        return 0.0

    buy_ratio = buys / total
    if buy_ratio > 0.6:
        return round(min(buy_ratio * 0.8, 0.8), 4)  # net buyers
    elif buy_ratio < 0.3:
        return round(max(-(1 - buy_ratio) * 0.3, -0.3), 4)  # net sellers (capped, selling is noisy)
    return 0.0


def batch_signals(symbols: list[str]) -> dict[str, float]:
    """A symbol Yahoo gave nothing for is left out. A real neutral answer stays in as 0."""
    return {symbol: signal(symbol) for symbol in symbols if fetch(symbol)}
