"""What the scan remembers between runs about each stock's options, so a chain costs one Yahoo request instead of two.

- Expiry dates: every chain reply lists all of a stock's expiry dates, so the next scan can ask for the right expiry directly.
  The list refreshes itself on every read; an expiry that has gone falls back to asking for the list first.
- No options: stocks that returned no expiry dates in a healthy scan (NVR, BRK-A, preferred shares...) are skipped for a week
  instead of being retried three times every scan.
Saved in data/expiries.json. Losing the file only makes the next scan slower."""
import datetime as dt
import threading
from pathlib import Path

from . import cache

PATH = cache.DATA / "expiries.json"
NO_OPTIONS_DAYS = 7


def as_date(epoch: int) -> str:
    """Yahoo's expiry timestamps are midnight UTC of the expiry day (the same conversion yfinance uses)."""
    return dt.datetime.fromtimestamp(int(epoch), dt.timezone.utc).date().isoformat()


class Book:
    def __init__(self, path: Path = PATH):
        self.path = path
        saved = cache.read(path)
        self._dates: dict[str, list[int]] = {k: list(v) for k, v in (saved.get("dates") or {}).items() if isinstance(v, list)}
        self._none: dict[str, str] = dict(saved.get("none") or {})
        self._lock = threading.Lock()

    def dates(self, symbol: str) -> list[int]:
        with self._lock:
            return list(self._dates.get(symbol, []))

    def remember(self, symbol: str, epochs) -> None:
        if epochs:
            with self._lock:
                self._dates[symbol] = [int(e) for e in epochs]
                self._none.pop(symbol, None)

    def skip(self, symbol: str, today: dt.date) -> bool:
        """True while a healthy scan in the last week found no listed options for this stock."""
        seen = self._none.get(symbol)
        try:
            return seen is not None and (today - dt.date.fromisoformat(seen)).days < NO_OPTIONS_DAYS
        except ValueError:
            return False

    def no_options(self, symbols, today: dt.date) -> None:
        with self._lock:
            for symbol in symbols:
                self._none[symbol] = today.isoformat()
                self._dates.pop(symbol, None)

    def save(self) -> None:
        with self._lock:
            value = {"dates": dict(self._dates), "none": dict(self._none)}
        cache.write(self.path, value)
