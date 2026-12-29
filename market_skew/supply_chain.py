"""Supply chain and customer concentration signals. Without a dedicated API, this uses
Yahoo Finance sector classification and basic financial ratios as proxies.

Customer concentration (revenue from top customers) is disclosed in SEC 10-K filings
but requires parsing the full text, which is too slow for a scan. This module uses the
company's sector, size, and diversification indicators as a proxy.

The key insight: a company with high customer concentration in a weakening sector is riskier
than one with diversified revenue. This is captured through sector momentum (already in signals.py)
combined with margin stability from EDGAR data (already in sentinel.py)."""
import time

from . import cache, yahoo_info

DIR = cache.DATA / "supply_chain"
MAX_AGE = 86400 * 3  # less volatile, refresh every 3 days


def _fetch_one(symbol: str) -> dict:
    try:
        info = yahoo_info.get(symbol)
        result = {}
        for key in ("sector", "industry", "fullTimeEmployees", "grossMargins",
                     "operatingMargins", "profitMargins", "revenuePerShare",
                     "totalRevenue", "debtToEquity"):
            if key in info and info[key] is not None:
                result[key] = info[key]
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
    """Supply chain risk signal in [-1, +1].

    Positive (low risk): high margins, large employee base (diversified), low debt.
    Negative (high risk): thin margins, high debt, small workforce (concentrated).

    This is a rough proxy. The real signal is in the EDGAR filings parsed by sentinel.py.
    """
    data = fetch(symbol)
    if not data:
        return 0.0

    factors = []

    gross = data.get("grossMargins")
    if gross is not None:
        if gross > 0.60:
            factors.append(0.2)  # pricing power
        elif gross < 0.20:
            factors.append(-0.2)  # commodity business

    operating = data.get("operatingMargins")
    if operating is not None:
        if operating > 0.25:
            factors.append(0.15)
        elif operating < 0.05:
            factors.append(-0.15)

    dte = data.get("debtToEquity")
    if dte is not None:
        if dte > 200:
            factors.append(-0.3)  # very leveraged
        elif dte > 100:
            factors.append(-0.1)
        elif dte < 30:
            factors.append(0.1)  # conservative

    employees = data.get("fullTimeEmployees")
    if employees is not None:
        if employees < 100:
            factors.append(-0.1)  # tiny, concentrated risk
        elif employees > 10000:
            factors.append(0.1)  # diversified operations

    if not factors:
        return 0.0
    return round(sum(factors) / len(factors), 4)


def batch_signals(symbols: list[str]) -> dict[str, float]:
    """A symbol Yahoo gave nothing for is left out. A real neutral answer stays in as 0."""
    return {symbol: signal(symbol) for symbol in symbols if fetch(symbol)}
