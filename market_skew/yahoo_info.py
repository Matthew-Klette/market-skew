"""One company's Yahoo facts, fetched once per scan and shared by every conviction source that needs them."""
from functools import lru_cache

import yfinance as yf


@lru_cache(maxsize=512)
def get(symbol: str) -> dict:
    """Empty when Yahoo has nothing or refuses, so one refusal isn't asked again by the next source."""
    try:
        return yf.Ticker(symbol).info or {}
    except Exception:
        return {}


def forget() -> None:
    """Called at the start of a scan, so a long-running app never reuses yesterday's facts."""
    get.cache_clear()
