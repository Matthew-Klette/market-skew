"""Alpaca market data: daily bars for hundreds of stocks per request, and option contracts and snapshots in bulk.

Optional. Used only when ALPACA_PAPER_KEY and ALPACA_PAPER_SECRET are in config/local.env (a free Alpaca account; the
same keys as the paper fund). Without them everything comes from Yahoo as before. Read-only: data.alpaca.markets for
prices and quotes, and the contract list on paper-api.alpaca.markets. Nothing here places or changes an order.

The free plan allows 200 requests a minute. Every call goes through one pace shared by all threads, kept a little under that."""
import datetime as dt
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import pandas as pd

DATA_URL = "https://data.alpaca.markets"
CONTRACTS_URL = "https://paper-api.alpaca.markets/v2/options/contracts"
# Data-only keys win when set (they never turn on the paper fund, which reads only ALPACA_PAPER_*); else the paper keys.
DATA_KEY_ENV, DATA_SECRET_ENV = "ALPACA_DATA_KEY", "ALPACA_DATA_SECRET"
KEY_ENV, SECRET_ENV = "ALPACA_PAPER_KEY", "ALPACA_PAPER_SECRET"
PER_MINUTE = 190
SYMBOLS_PER_REQUEST = 200
TIMEOUT_SECONDS = 60
SIP_DELAY = dt.timedelta(minutes=16)  # the free plan may not ask for the last 15 minutes of full-market (SIP) data
PERIOD_DAYS = {"4mo": 124, "1y": 366, "2y": 731}

_lock = threading.Lock()
_last = [0.0]


def keys() -> tuple[str, str]:
    if os.environ.get(DATA_KEY_ENV) and os.environ.get(DATA_SECRET_ENV):
        return os.environ[DATA_KEY_ENV], os.environ[DATA_SECRET_ENV]
    return os.environ.get(KEY_ENV, ""), os.environ.get(SECRET_ENV, "")


def enabled() -> bool:
    return all(keys())


def _pace() -> None:
    with _lock:
        wait = _last[0] + 60 / PER_MINUTE - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.monotonic()


def get(url: str, params: dict, opener=urllib.request.urlopen) -> dict:
    """One paced GET. A 429 (over the limit) waits and tries again twice."""
    full = url + "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    key, secret = keys()
    headers = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret,
               "Accept": "application/json"}
    for attempt in range(3):
        _pace()
        try:
            with opener(urllib.request.Request(full, headers=headers), timeout=TIMEOUT_SECONDS) as reply:
                return json.load(reply)
        except urllib.error.HTTPError as error:
            if error.code != 429 or attempt == 2:
                raise
            time.sleep(5 * (attempt + 1))
    return {}


def to_alpaca(symbol: str) -> str:
    return symbol.replace("-", ".")  # BRK-B (Yahoo) is BRK.B on Alpaca


def bars(symbols: list[str], period: str = "4mo", now: dt.datetime | None = None, fetch=get) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Split- and dividend-adjusted daily closes and full-market volumes, one column per symbol (Yahoo spelling), like
    market.prices. Symbols Alpaca doesn't carry (indexes such as ^VIX) are simply missing from the frames."""
    now = now or dt.datetime.now(dt.timezone.utc)
    start = (now - dt.timedelta(days=PERIOD_DAYS[period])).date().isoformat()
    end = (now - SIP_DELAY).isoformat(timespec="seconds").replace("+00:00", "Z")
    wanted = [s for s in dict.fromkeys(symbols) if not s.startswith("^")]
    back = {to_alpaca(s): s for s in wanted}
    rows: dict[str, list] = {}
    chunks = [wanted[i:i + SYMBOLS_PER_REQUEST] for i in range(0, len(wanted), SYMBOLS_PER_REQUEST)]

    def one(chunk: list[str]) -> None:
        token = None
        while True:
            page = fetch(f"{DATA_URL}/v2/stocks/bars", {
                "symbols": ",".join(to_alpaca(s) for s in chunk), "timeframe": "1Day", "start": start, "end": end,
                "limit": 10000, "adjustment": "all", "feed": "sip", "page_token": token})
            for symbol, items in (page.get("bars") or {}).items():
                rows.setdefault(back.get(symbol, symbol), []).extend(items)
            token = page.get("next_page_token")
            if not token:
                return
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(4) as pool:  # the shared pace keeps 4 threads under the minute limit
        list(pool.map(one, chunks))
    close = {s: pd.Series({pd.Timestamp(b["t"][:10]): float(b["c"]) for b in items}) for s, items in rows.items()}
    volume = {s: pd.Series({pd.Timestamp(b["t"][:10]): float(b["v"]) for b in items}) for s, items in rows.items()}
    return pd.DataFrame(close).sort_index(), pd.DataFrame(volume).sort_index()
