"""Macroeconomic indicators from FRED (Federal Reserve Economic Data). Free, no key required for basic use.
Cached weekly: these move slowly and the scan should not wait on them.

Indicators tracked:
- Fed funds rate (DFF): Rising = hawkish = bearish for growth stocks
- 10Y-2Y yield spread (T10Y2Y): Inverted = recession signal
- CPI YoY (CPIAUCSL): High inflation = headwind
- Unemployment rate (UNRATE): Rising = economic weakness
- VIX is already in the main scan (from Yahoo), so not duplicated here."""
import json
import time

from . import cache

FILE = cache.DATA / "macro.json"
MAX_AGE = 7 * 86400  # weekly refresh

FRED_URL = "https://api.stlouisfed.org/fred/series/observations"
SERIES = {
    "DFF": "Fed funds rate",
    "T10Y2Y": "10Y-2Y yield spread",
    "UNRATE": "Unemployment rate",
}


def _fetch_series(series_id: str, api_key: str = "") -> float | None:
    """Fetch the latest observation for a FRED series. Without an API key, uses the public JSON endpoint."""
    import urllib.request
    import urllib.error
    if api_key:
        url = f"{FRED_URL}?series_id={series_id}&api_key={api_key}&file_type=json&sort_order=desc&limit=1"
    else:
        url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
        try:
            req = urllib.request.Request(url)  # FRED hangs on names it does not know, and accepts Python's own
            with urllib.request.urlopen(req, timeout=15) as resp:
                lines = resp.read().decode().strip().split("\n")
                if len(lines) < 2:
                    return None
                last_line = lines[-1]
                value = last_line.split(",")[-1].strip()
                if value == ".":
                    for line in reversed(lines[1:]):
                        v = line.split(",")[-1].strip()
                        if v != ".":
                            return float(v)
                    return None
                return float(value)
        except Exception:
            return None
    try:
        req = urllib.request.Request(url)  # FRED hangs on names it does not know, and accepts Python's own
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.load(resp)
        obs = data.get("observations", [])
        if not obs:
            return None
        for o in reversed(obs):
            if o["value"] != ".":
                return float(o["value"])
        return None
    except Exception:
        return None


def refresh(api_key: str = "") -> dict:
    """Fetch current macro indicators. Returns cached data if fresh enough."""
    cached = cache.read(FILE)
    if cache.backing_off(cached.get("failed_at")) or time.time() - cached.get("fetched_at", 0) < MAX_AGE:
        return cached

    values = {}
    for series_id, name in SERIES.items():
        val = _fetch_series(series_id, api_key)
        if val is not None:
            values[series_id] = {"name": name, "value": val}

    if not values:
        result = {**cached, "failed_at": time.time()} if cached else {"failed_at": time.time()}
        cache.write(FILE, result)
        return cached or {}

    result = {"values": values, "fetched_at": time.time()}
    cache.write(FILE, result)
    return result


def signals() -> dict:
    """Interpret macro indicators as market-wide signals.

    Returns:
        regime: "hawkish" / "dovish" / "neutral"
        risk_score: float in [-1, +1]. Negative = headwinds for equities.
        detail: dict of indicator -> value.
    """
    data = cache.read(FILE)
    if not data or "values" not in data:
        return {"regime": "unknown", "risk_score": 0.0, "detail": {}}

    values = data["values"]
    factors = []

    if "DFF" in values:
        rate = values["DFF"]["value"]
        if rate > 5.0:
            factors.append(-0.5)  # very hawkish
        elif rate > 3.0:
            factors.append(-0.2)
        elif rate < 1.0:
            factors.append(0.3)  # accommodative
        else:
            factors.append(0.0)

    if "T10Y2Y" in values:
        spread = values["T10Y2Y"]["value"]
        if spread < -0.5:
            factors.append(-0.4)  # deeply inverted
        elif spread < 0:
            factors.append(-0.2)  # inverted
        elif spread > 1.0:
            factors.append(0.2)  # healthy
        else:
            factors.append(0.0)

    if "UNRATE" in values:
        rate = values["UNRATE"]["value"]
        if rate > 5.5:
            factors.append(-0.3)  # recession territory
        elif rate > 4.5:
            factors.append(-0.1)
        elif rate < 3.5:
            factors.append(0.2)  # strong labour
        else:
            factors.append(0.0)

    if not factors:
        return {"regime": "unknown", "risk_score": 0.0, "detail": {}}

    risk_score = round(sum(factors) / len(factors), 4)
    regime = "hawkish" if risk_score < -0.15 else ("dovish" if risk_score > 0.15 else "neutral")

    return {
        "regime": regime,
        "risk_score": risk_score,
        "detail": {v["name"]: v["value"] for v in values.values()},
    }
