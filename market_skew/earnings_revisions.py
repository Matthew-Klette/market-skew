"""Earnings estimate revisions from Yahoo Finance. Upward revisions are strongly bullish:
when analysts raise their numbers, the stock tends to follow. Cached daily per symbol."""
import time

from . import cache, yahoo_info

DIR = cache.DATA / "estimates"
MAX_AGE = 86400


def _fetch_one(symbol: str) -> dict:
    try:
        info = yahoo_info.get(symbol)
        result = {}
        for key in ("earningsGrowth", "revenueGrowth", "earningsQuarterlyGrowth",
                     "trailingEps", "forwardEps", "trailingPE", "forwardPE"):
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
    """Earnings momentum signal in [-1, +1].

    Positive: forward EPS > trailing (analysts expect growth), low forward PE relative to trailing.
    Negative: estimates declining, forward PE higher than trailing (deteriorating outlook).
    """
    data = fetch(symbol)
    if not data:
        return 0.0

    factors = []

    trailing_eps = data.get("trailingEps")
    forward_eps = data.get("forwardEps")
    if trailing_eps and forward_eps and trailing_eps > 0:
        eps_growth = (forward_eps - trailing_eps) / abs(trailing_eps)
        factors.append(max(min(eps_growth, 1.0), -1.0))

    trailing_pe = data.get("trailingPE")
    forward_pe = data.get("forwardPE")
    if trailing_pe and forward_pe and trailing_pe > 0 and forward_pe > 0:
        pe_compression = (trailing_pe - forward_pe) / trailing_pe  # positive = getting cheaper
        factors.append(max(min(pe_compression * 2, 1.0), -1.0))

    growth = data.get("earningsGrowth")
    if growth is not None:
        factors.append(max(min(growth, 1.0), -1.0))

    if not factors:
        return 0.0
    return round(sum(factors) / len(factors), 4)


def batch_signals(symbols: list[str]) -> dict[str, float]:
    """A symbol Yahoo gave nothing for is left out. A real neutral answer stays in as 0."""
    return {symbol: signal(symbol) for symbol in symbols if fetch(symbol)}
