"""Radar: stocks you're watching with thesis, buy triggers and risks. Personal config, not part of the scan."""
import json
from pathlib import Path

from . import atomic

_FILE = Path(__file__).resolve().parent.parent / "config" / "radar.json"
VERDICTS = ("buy", "wait", "skip")


def load() -> list[dict]:
    try:
        rows = json.loads(_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [r for r in (rows if isinstance(rows, list) else []) if isinstance(r, dict) and r.get("symbol")]


def save(rows: list[dict]) -> None:
    atomic.write_json(_FILE, rows)


def enrich(rows: list[dict], stocks: list[dict]) -> list[dict]:
    """Add live price data from the latest scan report to each radar entry."""
    by_sym = {s["symbol"]: s for s in stocks}
    out = []
    for r in rows:
        s = by_sym.get(r["symbol"])
        if s:
            out.append({**r, "close": s.get("close"), "ret_1d": s.get("ret_1d"), "ret_1w": s.get("ret_1w"), "ret_1m": s.get("ret_1m")})
        else:
            out.append(r)
    return out


def add(symbol: str, name: str = "", thesis: str = "", buy_when: str = "", watch_for: str = "", verdict: str = "wait") -> list[dict]:
    rows = load()
    if any(r["symbol"] == symbol for r in rows):
        return rows
    import datetime as dt
    rows.append({"symbol": symbol, "name": name, "thesis": thesis, "buy_when": buy_when,
                 "watch_for": watch_for, "verdict": verdict if verdict in VERDICTS else "wait",
                 "added": dt.date.today().isoformat()})
    save(rows)
    return rows


def remove(symbol: str) -> list[dict]:
    rows = [r for r in load() if r["symbol"] != symbol]
    save(rows)
    return rows


def update(symbol: str, **fields) -> list[dict]:
    rows = load()
    out = []
    for r in rows:
        if r["symbol"] == symbol:
            out.append({**r, **{k: v for k, v in fields.items() if k in ("thesis", "buy_when", "watch_for", "verdict", "name")}})
        else:
            out.append(r)
    save(out)
    return out
