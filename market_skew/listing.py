"""The list of US stocks to look at. Nasdaq's public screener is the best source, but it stopped answering on 17 December 2026,
so every good answer is kept (data/listing.json) and used when Nasdaq is quiet. Before the first good answer is kept, the list
is rebuilt from earlier scans in the database, and a new install starts from the list that ships with the app
(config/listing.seed.json). A saved list only misses companies that listed since it was saved."""
import datetime as dt
import json
from pathlib import Path

import pandas as pd

from . import atomic, store

PATH = Path(__file__).resolve().parent.parent / "data" / "listing.json"
SEED = Path(__file__).resolve().parent.parent / "config" / "listing.seed.json"
COLUMNS = ["symbol", "name", "sector", "dvol_1d", "market_cap"]
ENOUGH = 1000  # fewer rows than this is a broken answer, not a stock market
DAYS_BACK = 45


def _ordered(frame: pd.DataFrame) -> pd.DataFrame:
    return frame[COLUMNS].sort_values("dvol_1d", ascending=False).reset_index(drop=True)


def _save(frame: pd.DataFrame, today: dt.date) -> None:
    rows = json.loads(frame[COLUMNS].to_json(orient="records"))
    PATH.parent.mkdir(parents=True, exist_ok=True)
    atomic.write_text(PATH, json.dumps({"date": today.isoformat(), "rows": rows}))


def _saved(path: Path | None = None) -> tuple[pd.DataFrame, str] | None:
    try:
        body = json.loads((path or PATH).read_text(encoding="utf-8"))
        frame = pd.DataFrame(body["rows"], columns=COLUMNS)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return (_ordered(frame), body["date"]) if len(frame) >= ENOUGH else None


def from_scans(conn, today: dt.date) -> pd.DataFrame:
    """Every stock an earlier scan kept in the last weeks: its latest sector and dollar volume, plus the name and market value
    from the quality scores where there is one."""
    since = (today - dt.timedelta(days=DAYS_BACK)).isoformat()
    rows = conn.execute("SELECT symbol, sector, dvol_21, MAX(date) FROM stocks WHERE date >= ? AND dvol_21 IS NOT NULL GROUP BY symbol",
                        (since,)).fetchall()
    known = {r["symbol"]: r for r in store.sentinel(conn)[1]}
    return _ordered(pd.DataFrame([{"symbol": s, "name": (known.get(s) or {}).get("name") or s, "sector": sector, "dvol_1d": dvol,
                                   "market_cap": (known.get(s) or {}).get("market_cap")} for s, sector, dvol, _ in rows], columns=COLUMNS))


def load(fetch, today: dt.date | None = None, log=print) -> pd.DataFrame:
    """`fetch()` asks Nasdaq. When that fails, the last saved list; failing that, earlier scans, then the shipped
    list. Raises only when all of them have nothing."""
    today = today or dt.date.today()
    try:
        fresh = _ordered(fetch())
        if len(fresh) < ENOUGH:
            raise RuntimeError(f"only {len(fresh)} stocks came back")
    except Exception as error:
        kept = _saved()
        if kept:
            log(f"Nasdaq's stock list did not answer ({error}); using the one saved on {kept[1]}"[:300])
            return kept[0]
        with store.connect() as conn:
            rebuilt = from_scans(conn, today)
        if len(rebuilt) < ENOUGH:
            shipped = _saved(SEED)
            if shipped:
                log(f"Nasdaq's stock list did not answer ({error}); using the one that came with the app ({shipped[1]})"[:300])
                return shipped[0]
            raise RuntimeError(f"Nasdaq's stock list did not answer and there is no saved one yet ({error})"[:300]) from error
        log(f"Nasdaq's stock list did not answer ({error}); using {len(rebuilt):,} stocks from earlier scans"[:300])
        return rebuilt
    _save(fresh, today)
    return fresh
