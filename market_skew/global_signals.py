"""International market signals: European and Asian markets open before the US. Their direction
sets the mood for the American session. Computed from prices already downloaded (via Yahoo index tickers)
or from a small additional download. No API key needed.

Returns a single regime dict (not per-stock) that the conviction layer reads as a market-wide tilt."""
import numpy as np
import pandas as pd
import yfinance as yf

GLOBAL_INDEXES = {
    "^FTSE": "FTSE 100 (UK)",
    "^GDAXI": "DAX (Germany)",
    "^FCHI": "CAC 40 (France)",
    "^N225": "Nikkei 225 (Japan)",
    "^HSI": "Hang Seng (HK)",
    "^STOXX50E": "Euro Stoxx 50",
}
TIMEOUT = 15


def _fetch_global(period: str = "5d") -> pd.DataFrame:
    """Download a few days of global index closes. Fails gracefully (returns empty)."""
    try:
        data = yf.download(list(GLOBAL_INDEXES), period=period, auto_adjust=True, progress=False, timeout=TIMEOUT)
        if data.empty:
            return pd.DataFrame()
        return data["Close"]
    except Exception:
        return pd.DataFrame()


def regime(close: pd.DataFrame | None = None) -> dict:
    """The global mood heading into the US session.

    Returns:
        direction: float in [-1, +1]. Positive = global markets rising, negative = falling.
        detail: dict of index -> last 1-day return.
        label: "risk-on" / "risk-off" / "mixed".
    """
    if close is None or close.empty:
        close = _fetch_global()
    if close.empty:
        return {"direction": 0.0, "detail": {}, "label": "unknown"}

    rets = {}
    for symbol in GLOBAL_INDEXES:
        if symbol in close.columns:
            series = close[symbol].dropna()
            if len(series) >= 2:
                rets[symbol] = float(series.iloc[-1] / series.iloc[-2] - 1)

    if not rets:
        return {"direction": 0.0, "detail": {}, "label": "unknown"}

    values = list(rets.values())
    direction = float(np.clip(np.mean(values) * 100, -1, 1))  # 1% average move -> ±1
    positive = sum(1 for v in values if v > 0)
    label = "risk-on" if positive > len(values) * 0.6 else ("risk-off" if positive < len(values) * 0.4 else "mixed")

    return {
        "direction": round(direction, 4),
        "detail": {GLOBAL_INDEXES.get(k, k): round(v * 100, 2) for k, v in rets.items()},
        "label": label,
    }
