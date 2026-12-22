"""Everything that talks to the internet: the Nasdaq listing, Yahoo prices, Yahoo option chains and sectors.
No account, no key, nothing about you in any request."""
import datetime as dt
import json
import re
import threading
import time
import urllib.request

import pandas as pd
import yfinance as yf

from .expiries import Book, as_date
from .options import SkewReading, read_chain
from .sectors import classify

SCREENER_URL = "https://api.nasdaq.com/api/screener/stocks?tableonly=true&download=true"
PLAIN_TICKER = re.compile(r"^[A-Z]{1,5}([./][A-Z])?$")
MIN_MARKET_CAP = 300e6
TARGET_DAYS, MIN_DAYS = 30, 14
PRICE_BATCH = 250
SCREENER_TIMEOUT_SECONDS = 20  # it answers in 2 s or not at all
RETRIES = 3
PRICE_THREADS = 10  # yfinance's default is one per CPU core: 10 on the Mac it was measured on, 4 on a small PC (4 min, not 75 s)
PRICE_TIMEOUT_SECONDS = 60  # per batch download; yfinance's own default is 10, too short for 250 names
CHAIN_TIMEOUT_SECONDS = 30  # one name's expiry list plus chain; a hung Yahoo call must not freeze the scan
BACKOFF_SECONDS = (3, 10)  # 5/15/40 made a 2,000-name run take 41 min on 2026-11-18; names with no options ate the waits


MIN_GAP_SECONDS = 0.175  # one Yahoo request at most every 0.175 s (~5.7 a second) across all workers. That is the request rate
# the old 0.35 s gap per chain made (two requests a chain), which ran clean for days; faster got the session throttled.
# A chain is now one request when its expiry dates are remembered, so the same request rate reads twice the chains.
_pace_lock = threading.Lock()
_last_start = [0.0]


def _pace() -> None:
    with _pace_lock:
        wait = _last_start[0] + MIN_GAP_SECONDS - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_start[0] = time.monotonic()


class Throttled(Exception):
    """Yahoo answers a throttled options request with an empty expiry list instead of an error."""


def listings(log=print) -> pd.DataFrame:
    """The stocks to look at: Nasdaq's screener, or the last list that worked when it does not answer (listing.load)."""
    from . import listing
    return listing.load(_screener, log=log)


def _screener() -> pd.DataFrame:
    """US-listed common stocks from Nasdaq's public screener: symbol, rough 1-day dollar volume, market cap."""
    request = urllib.request.Request(SCREENER_URL, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=SCREENER_TIMEOUT_SECONDS) as response:
        rows = json.load(response)["data"]["rows"]
    frame = pd.DataFrame(rows)
    frame = frame[frame["symbol"].str.match(PLAIN_TICKER)].copy()
    frame["symbol"] = frame["symbol"].str.replace(r"[./]", "-", regex=True)
    frame["price"] = pd.to_numeric(frame["lastsale"].str.replace("$", "", regex=False), errors="coerce")
    frame["volume"] = pd.to_numeric(frame["volume"], errors="coerce")
    frame["market_cap"] = pd.to_numeric(frame["marketCap"], errors="coerce")
    frame["dvol_1d"] = frame["price"] * frame["volume"]
    frame = frame[frame["market_cap"] >= MIN_MARKET_CAP]
    frame["sector"] = [classify(sym, sec, ind) for sym, sec, ind in zip(frame["symbol"], frame["sector"], frame["industry"])]
    return frame[["symbol", "name", "sector", "dvol_1d", "market_cap"]].sort_values("dvol_1d", ascending=False)


def prices(symbols: list[str], period: str = "4mo") -> tuple[pd.DataFrame, pd.DataFrame]:
    """Adjusted closes and volumes, one column per symbol. With Alpaca keys: 200 symbols a request from Alpaca (about 15 s
    for 3,000, against 75 s to 4 min from Yahoo), and only what Alpaca lacks (indexes such as ^VIX) from Yahoo. Any Alpaca
    failure means all of it comes from Yahoo."""
    from . import alpaca_data
    if alpaca_data.enabled() and period in alpaca_data.PERIOD_DAYS:
        try:
            close, volume = alpaca_data.bars(symbols, period)
            missing = [s for s in dict.fromkeys(symbols) if s not in close or close[s].dropna().empty]
            stocks = [s for s in dict.fromkeys(symbols) if not s.startswith("^")]  # Alpaca has no indexes, by design
            lost = [s for s in missing if not s.startswith("^")]
            if len(lost) > 0.2 * len(stocks):
                raise RuntimeError(f"Alpaca had no bars for {len(lost)} of {len(stocks)} symbols")
            if missing:
                more_close, more_volume = yahoo_prices(missing, period)
                close, volume = close.join(more_close, how="outer"), volume.join(more_volume, how="outer")
            return close.sort_index(), volume.sort_index()
        except Exception as error:
            print(f"Alpaca prices failed ({error}); using Yahoo"[:300], flush=True)
    return yahoo_prices(symbols, period)


def yahoo_prices(symbols: list[str], period: str = "4mo") -> tuple[pd.DataFrame, pd.DataFrame]:
    """Adjusted closes and volumes from Yahoo, one column per symbol, downloaded in batches."""
    closes, volumes = [], []
    for start in range(0, len(symbols), PRICE_BATCH):
        batch = symbols[start:start + PRICE_BATCH]
        data = yf.download(batch, period=period, auto_adjust=True, progress=False, threads=PRICE_THREADS, group_by="column",
                           timeout=PRICE_TIMEOUT_SECONDS)
        if data.empty:
            print(f"warning: no prices for a batch of {len(batch)} symbols starting {batch[0]}", flush=True)
            continue
        closes.append(data["Close"])
        volumes.append(data["Volume"])
    close = pd.concat(closes, axis=1).sort_index()
    volume = pd.concat(volumes, axis=1).sort_index()
    return close.loc[:, ~close.columns.duplicated()], volume.loc[:, ~volume.columns.duplicated()]


def price_stats(close: pd.DataFrame, volume: pd.DataFrame) -> pd.DataFrame:
    """Per symbol: last close, 1-day / 1-week / 1-month return and dollar volume over 21 / 5 / 1 sessions."""
    close = close.ffill(limit=2)  # bridge a missing print, but a dead ticker drops out instead of showing 0%
    dollars = (close * volume).fillna(0)
    last = close.iloc[-1]
    stats = pd.DataFrame({
        "close": last,
        "ret_1d": last / close.iloc[-2] - 1,
        "ret_1w": last / close.iloc[-6] - 1,
        "ret_1m": last / close.iloc[-22] - 1,
        "dvol_21": dollars.iloc[-21:].mean(),
        "dvol_5": dollars.iloc[-5:].mean(),
        "dvol_today": dollars.iloc[-1],
    })
    stats.index.name = "symbol"
    return stats.reset_index().dropna(subset=["close", "ret_1m"])


def spy_off_high() -> float | None:
    """SPY's last close vs its highest close in the last year (zero or negative); None when the download fails."""
    from .narrative import off_high
    try:
        close, _ = prices(["SPY"], period="1y")
        return off_high(close["SPY"])
    except Exception as error:
        print(f"no 52-week high for SPY ({error})"[:200], flush=True)
        return None


def weekly_relative(close: pd.DataFrame, columns: dict[str, str], weeks: int = 4) -> dict:
    """Each sector ETF's weekly return minus SPY's, for the last few weeks (newest last)."""
    weekly = close.resample("W-FRI").last().pct_change().iloc[-weeks:]
    labels = []
    for end in weekly.index:
        start = end - pd.Timedelta(days=4)
        labels.append(f"{start:%b} {start.day}–{end:%b} {end.day}")  # %-d is Mac/Linux only and crashes on Windows
    rows = {}
    for name, etf in columns.items():
        if etf in weekly:
            rows[name] = [float(v) for v in (weekly[etf] - weekly["SPY"]).fillna(0)]
    month = close.iloc[-1] / close.iloc[-22] - 1
    one_month = {name: float(month[etf] - month["SPY"]) for name, etf in columns.items() if etf in month}
    return {"weeks": labels, "rows": rows, "rel_1m": one_month}


def _pick_expiry(expiries: tuple[str, ...], today: dt.date) -> str | None:
    usable = [e for e in expiries if (dt.date.fromisoformat(e) - today).days >= MIN_DAYS]
    if not usable:
        return None
    return min(usable, key=lambda e: abs((dt.date.fromisoformat(e) - today).days - TARGET_DAYS))


def _within(seconds: float, fn, *args):
    """Run fn(*args) in a helper thread and give up after `seconds` (the thread is left to finish by itself, as yfinance has no
    timeout on these calls). Raises what fn raised, or TimeoutError."""
    box: dict = {}

    def work():
        try:
            box["value"] = fn(*args)
        except BaseException as error:
            box["error"] = error
    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(seconds)
    if thread.is_alive():
        raise TimeoutError(f"timed out after {seconds:g}s")
    if "error" in box:
        raise box["error"]
    return box.get("value")


OPTIONS_URL = "https://query2.finance.yahoo.com/v7/finance/options/{symbol}"


def _options_json(symbol: str, epoch: int | None = None) -> dict:
    """One Yahoo options request (through yfinance's session, which handles the cookie and crumb). Every reply lists all the
    stock's expiry dates; with `epoch` it also carries that expiry's chain. {} when Yahoo has nothing for the symbol."""
    from yfinance.data import YfData
    url = OPTIONS_URL.format(symbol=symbol) + (f"?date={int(epoch)}" if epoch is not None else "")
    result = (YfData().get(url=url).json().get("optionChain") or {}).get("result") or []
    return result[0] if result else {}


def _chain_of(reply: dict, epoch: int) -> tuple[list, list] | None:
    """(calls, puts) when the reply really holds the asked-for expiry. Yahoo answers an unknown date with an empty chain."""
    if int(epoch) not in [int(e) for e in reply.get("expirationDates") or []]:
        return None
    for option in reply.get("options") or []:
        if int(option.get("expirationDate", -1)) == int(epoch):
            return option.get("calls") or [], option.get("puts") or []
    return None


def _load_chain(symbol: str, today: dt.date, book: Book | None = None):
    """(calls, puts, expiry) for the expiry nearest 30 days out; (None, None, None) when none is usable. Raises Throttled on an
    empty expiry list. One request when the book remembers the stock's expiry dates, two (list, then chain) when it doesn't."""
    known = {as_date(e): e for e in (book.dates(symbol) if book else [])}
    expiry = _pick_expiry(tuple(known), today)
    if expiry:
        _pace()
        reply = _options_json(symbol, known[expiry])
        if book:
            book.remember(symbol, reply.get("expirationDates"))
        chain = _chain_of(reply, known[expiry])
        if chain is not None:
            return chain[0], chain[1], expiry
    _pace()
    reply = _options_json(symbol)
    epochs = {as_date(e): e for e in reply.get("expirationDates") or []}
    if not epochs:
        raise Throttled(f"{symbol}: no option expiries returned (throttled, or no listed options)")
    if book:
        book.remember(symbol, list(epochs.values()))
    expiry = _pick_expiry(tuple(epochs), today)
    if not expiry:
        return None, None, None
    _pace()
    chain = _chain_of(_options_json(symbol, epochs[expiry]), epochs[expiry])
    if chain is None:
        raise Throttled(f"{symbol}: empty chain for {expiry}")
    return chain[0], chain[1], expiry


def chain_skew(symbol: str, spot: float, today: dt.date, retries: int = RETRIES,
               book: Book | None = None) -> tuple[SkewReading | None, str | None]:
    """The skew reading on the expiry nearest 30 days out. Returns (reading, expiry)."""
    for attempt in range(retries):
        try:
            calls, puts, expiry = _within(CHAIN_TIMEOUT_SECONDS, _load_chain, symbol, today, book)
            if not expiry:
                return None, None
            years = max((dt.date.fromisoformat(expiry) - today).days, 1) / 365
            return read_chain(calls, puts, spot, years), expiry
        except Exception as error:  # Yahoo throttles with a mix of exception types; back off and retry
            if attempt == retries - 1:
                raise RuntimeError(f"{symbol}: {error}") from error
            time.sleep(BACKOFF_SECONDS[min(attempt, len(BACKOFF_SECONDS) - 1)])
    return None, None
