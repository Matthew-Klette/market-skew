"""Friendly investment theme tags for the two-panel holdings display."""
from . import rebalance

SECTOR_THEMES = {
    "Info Tech": "Tech", "Comm Svcs": "Tech", "Health Care": "Health",
    "Energy": "Energy", "Utilities": "Infrastructure", "Industrials": "Infrastructure",
    "Financials": "Finance", "Materials": "Materials", "Real Estate": "Real Estate",
    "Staples": "Consumer", "Cons Disc": "Consumer",
}

ETF_THEMES = {
    "VOO": "Broad Market", "STX500": "Broad Market", "SCHD": "Dividends",
    "QQQ": "Growth", "STXNDQ": "Growth", "VOOG": "Growth",
}

ALL = sorted(set(SECTOR_THEMES.values()) | set(ETF_THEMES.values()) | {"Other"})


def kind_of(h: dict) -> str:
    """'core' for ETFs (hold forever), 'swing' for single stocks (trade plan)."""
    return h.get("kind") or ("core" if h["symbol"] in rebalance.FUND_SLEEVE else "swing")


def category_of(h: dict, sector: str | None = None) -> str:
    """The holding's saved category, or auto-classified from ETF list / GICS sector."""
    if h.get("category"):
        return h["category"]
    s = h["symbol"]
    if s in ETF_THEMES:
        return ETF_THEMES[s]
    if sector and sector in SECTOR_THEMES:
        return SECTOR_THEMES[sector]
    return "Other"
