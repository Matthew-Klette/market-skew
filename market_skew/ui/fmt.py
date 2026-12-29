"""Small, pure formatting helpers shared by the views and the export."""
import datetime as dt
from contextvars import ContextVar
from html import escape

DOLLAR_RATE: ContextVar[float | None] = ContextVar("dollar_rate", default=None)  # rand per dollar while showing dollars; set per request

BUCKET_CLASS = {"Contrarian Bid": "fresh", "Chase": "crowded", "Hedged Rally": "tighten", "Fear": "fear"}


def e(value) -> str:
    return escape("" if value is None else str(value), quote=True)


def pct(value, signed: bool = True, digits: int = 1) -> str:
    if value is None:
        return "–"
    return f"{value * 100:+.{digits}f}%" if signed else f"{value * 100:.{digits}f}%"


def tone(value, flat: float = 0.0005) -> str:
    if value is None or abs(value) < flat:
        return "flat"
    return "up" if value > 0 else "down"


def money(value) -> str:
    if value is None:
        return "–"
    return f"{value:,.2f}" if value < 1000 else f"{value:,.0f}"


def in_dollars() -> bool:
    return bool(DOLLAR_RATE.get())


def zar(value: float) -> str:
    """Rand whatever the switch says: legal limits, JSE prices and boxes that are filled in in rand."""
    return f"R{value:,.0f}"


def rand(value: float) -> str:
    """An amount kept in rand, shown in the currency picked at the top of the page."""
    rate = DOLLAR_RATE.get()
    if not rate:
        return zar(value)
    dollars = value / rate
    return f"${dollars:,.2f}" if 0 < abs(dollars) < 100 else f"${dollars:,.0f}"


def count(value) -> str:
    if value is None:
        return "–"
    if value >= 1e6:
        return f"{value / 1e6:.1f}M"
    if value >= 1e3:
        return f"{value / 1e3:.1f}k"
    return f"{value:.0f}"


def cp_ratio(calls, puts) -> str:
    if not calls and not puts:
        return "–"
    return f"{(calls or 0) / max(puts or 0, 1):.2f}"


def day(iso) -> str:
    """2026-12-28 as "28 December 2026"; anything that isn't a date is shown as it came."""
    try:
        when = dt.date.fromisoformat(str(iso))
    except ValueError:
        return "" if iso is None else str(iso)
    return f"{when.day} {when:%B %Y}"


def ticker_link(symbol: str) -> str:
    """A ticker that opens its Research card. Tickers are [A-Z0-9-] only (holdings.TICKER), so the path needs no quoting."""
    return f'<a class="tlink" href="/research/{e(symbol)}">{e(symbol)}</a>'


def fold(key: str, title: str, about: str, body: str) -> str:
    """A closed row that opens to one section; app.js keeps it open across a reload."""
    return (f'<details class="fold" id="{key}"><summary><b>{e(title)}</b><span class="muted">{e(about)}</span></summary>{body}</details>')
