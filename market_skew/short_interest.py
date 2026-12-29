"""Short interest data from Yahoo Finance. High short interest with bullish options skew
is a potential short squeeze setup. Fetched per-stock, cached daily."""
import time

from . import cache, yahoo_info

DIR = cache.DATA / "short_interest"
MAX_AGE = 86400


def _fetch_one(symbol: str) -> dict:
    try:
        info = yahoo_info.get(symbol)
        result = {}
        for key in ("shortPercentOfFloat", "sharesShort", "shortRatio",
                     "sharesShortPriorMonth", "sharesShortPreviousMonthDate"):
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
    """Short interest signal in [-1, +1].

    High short interest (>10% of float) = potential squeeze if sentiment is bullish = positive signal.
    But also = many people bearish on it = risk. The conviction layer combines this with skew direction.

    Positive: heavily shorted (squeeze potential).
    Negative: short interest is rising (shorts increasing their bets).
    """
    data = fetch(symbol)
    if not data:
        return 0.0

    pct = data.get("shortPercentOfFloat")
    if pct is None:
        return 0.0

    current = data.get("sharesShort", 0)
    prior = data.get("sharesShortPriorMonth", 0)

    if pct > 0.20:
        base = 0.6  # very heavily shorted, squeeze potential
    elif pct > 0.10:
        base = 0.3
    elif pct > 0.05:
        base = 0.1
    else:
        base = 0.0

    # Trend: shorts increasing = more bearish pressure
    if current and prior and prior > 0:
        change = (current - prior) / prior
        if change > 0.10:
            base -= 0.2  # shorts piling on
        elif change < -0.10:
            base += 0.2  # shorts covering (bullish)

    return round(max(min(base, 1.0), -1.0), 4)


def batch_signals(symbols: list[str]) -> dict[str, float]:
    """A symbol Yahoo gave nothing for is left out. A real neutral answer stays in as 0."""
    return {symbol: signal(symbol) for symbol in symbols if fetch(symbol)}
