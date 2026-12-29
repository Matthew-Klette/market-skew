"""Paper trading on Alpaca: the Picks, bought and sold on a practice account with fake money. Never real money.

Off unless ALPACA_PAPER_KEY and ALPACA_PAPER_SECRET are set (config/local.env, gitignored). The address below is
Alpaca's paper server and cannot be changed by a setting: live keys do not work there, so this code cannot trade
real money even if someone pastes the wrong keys. The account number is checked too (paper accounts start "PA").

The fund: ALPACA_PAPER_BUDGET_ZAR rand (default R7,000), turned into dollars at the rand rate on the first day and fixed.
Alpaca's paper account holds far more, so the fund only ever uses budget + what its own trades made or lost.
Fractional shares (EasyEquities sells those too), so a $76 slice can buy part of a $300 share.

After each scan (New York is closed then, so every order waits for the next session):
  buy   each new pick not already held or waiting: a day limit order at most 1% above the scan's close, with 20% of
        the fund. Not filled that day = it expires and the pick is tried again only if it is still a pick.
  hold  a held pick under its target, above its stop and inside its 28 days. A stop-loss order is queued for the next
        session so a fall is caught during the day (Alpaca allows no stop+target bracket on fractional shares).
  sell  a held pick at or over its target, at or under its stop, or past its give-up date: sold at the next open.
"""
import datetime as dt
import json
import math
import os
import time
import urllib.error
import urllib.request

PAPER_URL = "https://paper-api.alpaca.markets"  # fixed on purpose: paper only
DATA_URL = "https://data.alpaca.markets"        # prices only, never orders
KEY_ENV, SECRET_ENV, SHARE_ENV, BUDGET_ENV = "ALPACA_PAPER_KEY", "ALPACA_PAPER_SECRET", "ALPACA_PAPER_PICK_SHARE", "ALPACA_PAPER_BUDGET_ZAR"
BUDGET_ZAR = 7000.0
PICK_SHARE = 0.20   # each pick gets 20% of the fund: at most 5 at once
LIMIT_ABOVE = 0.01  # pay at most 1% above the scan's close
MIN_ORDER = 1.0     # Alpaca's smallest fractional order, in dollars; a buy also needs at least half a slice
HOLD_DAYS = 28
PREFIX = "skew"
TIMEOUT = 20
DONE = ("filled", "canceled", "expired", "rejected", "done_for_day")
SCHEMA = """CREATE TABLE IF NOT EXISTS broker_trades (symbol TEXT, date TEXT, order_id TEXT, client_id TEXT PRIMARY KEY,
  qty REAL, limit_price REAL, stop REAL, target REAL, until TEXT, state TEXT, note TEXT, buy_price REAL, stop_id TEXT,
  exit_id TEXT, exit_price REAL, exit_date TEXT);
CREATE TABLE IF NOT EXISTS broker_log (at TEXT, line TEXT);
CREATE TABLE IF NOT EXISTS broker_synced (id INTEGER PRIMARY KEY CHECK (id = 1), date TEXT);
CREATE TABLE IF NOT EXISTS broker_start (id INTEGER PRIMARY KEY CHECK (id = 1), at TEXT, equity REAL, voo REAL,
  budget_zar REAL, budget_usd REAL, rate REAL);"""
COLUMNS = ["symbol", "date", "order_id", "client_id", "qty", "limit_price", "stop", "target", "until", "state", "note",
           "buy_price", "stop_id", "exit_id", "exit_price", "exit_date"]


class BrokerError(RuntimeError):
    pass


def enabled() -> bool:
    return bool(os.environ.get(KEY_ENV) and os.environ.get(SECRET_ENV))


def _env_float(name: str, default: float, low: float, high: float) -> float:
    try:
        return min(max(float(os.environ.get(name, default)), low), high)
    except ValueError:
        return default


def pick_share() -> float:
    return _env_float(SHARE_ENV, PICK_SHARE, 0.05, 0.5)


def budget_zar() -> float:
    return _env_float(BUDGET_ENV, BUDGET_ZAR, 100, 10_000_000)


class Client:
    """The few Alpaca calls this needs, on the paper server only."""

    def __init__(self, key: str | None = None, secret: str | None = None, opener=urllib.request.urlopen):
        self.key, self.secret = key or os.environ.get(KEY_ENV, ""), secret or os.environ.get(SECRET_ENV, "")
        if not (self.key and self.secret):
            raise BrokerError("No paper trading keys. Add ALPACA_PAPER_KEY and ALPACA_PAPER_SECRET to config/local.env.")
        self.opener = opener

    def _send(self, url: str, method: str = "GET", body: dict | None = None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "APCA-API-KEY-ID": self.key, "APCA-API-SECRET-KEY": self.secret, "Content-Type": "application/json",
            "Accept": "application/json", "User-Agent": "market-skew"})
        try:
            with self.opener(req, timeout=TIMEOUT) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", "replace")[:300]
            raise BrokerError(f"Alpaca said {error.code} to {method} {url.split('.markets')[-1]}: {detail}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise BrokerError(f"Could not reach Alpaca: {error}") from None
        return json.loads(raw) if raw else None

    def call(self, method: str, path: str, body: dict | None = None):
        return self._send(PAPER_URL + path, method, body)

    def account(self) -> dict:
        acct = self.call("GET", "/v2/account")
        if not str(acct.get("account_number", "")).startswith("PA"):
            raise BrokerError("That is not a paper account. Market Skew only trades on paper.")
        return acct

    def clock(self) -> dict:
        return self.call("GET", "/v2/clock")

    def positions(self) -> list[dict]:
        return self.call("GET", "/v2/positions")

    def orders(self, status: str = "all", limit: int = 500) -> list[dict]:
        return self.call("GET", f"/v2/orders?status={status}&limit={limit}&direction=desc")

    def open_for(self, symbol: str) -> list[dict]:
        return self.call("GET", f"/v2/orders?status=open&symbols={symbol}&limit=50")

    def order(self, order_id: str) -> dict:
        return self.call("GET", f"/v2/orders/{order_id}")

    def by_client_id(self, cid: str) -> dict:
        return self.call("GET", f"/v2/orders:by_client_order_id?client_order_id={cid}")

    def submit(self, order: dict) -> dict:
        return self.call("POST", "/v2/orders", order)

    def cancel(self, order_id: str) -> None:
        self.call("DELETE", f"/v2/orders/{order_id}")

    def close_position(self, symbol: str) -> dict:
        return self.call("DELETE", f"/v2/positions/{symbol}")

    def last_trade(self, symbol: str) -> float | None:
        try:
            return float(self._send(f"{DATA_URL}/v2/stocks/{symbol}/trades/latest?feed=iex")["trade"]["p"])
        except Exception:
            return None


def _cents(x: float) -> float:
    return round(x + 1e-9, 2)


def client_id(date: str, symbol: str, kind: str = "buy") -> str:
    return f"{PREFIX}-{date}-{symbol}" if kind == "buy" else f"{PREFIX}{kind}-{date}-{symbol}"


# --- pure rules (no network) --------------------------------------------------------------------------------------

def session_for(clock: dict) -> str:
    """The New York session an order sent now trades in: today's while the market is open, else the next one.
    Alpaca's clock gives New York times, so the first 10 characters are New York dates (holidays included)."""
    return str(clock["timestamp"] if clock.get("is_open") else clock["next_open"])[:10]


def fund(budget_usd: float, rows: list[dict], positions: dict[str, dict], waiting: float, cash: float) -> dict:
    """The fund's value from its own trades only, ignoring other activity on the Alpaca account.
    positions: {symbol: {market_value, qty, ...}} from Alpaca, filtered to only the fund's held symbols."""
    realized = sum((t.get("exit_price") or 0) * (t.get("qty") or 0) - (t.get("buy_price") or 0) * (t.get("qty") or 0)
                   for t in rows if t.get("state") == "closed" and t.get("exit_price") and t.get("buy_price"))
    unrealized = 0.0
    invested = 0.0
    for t in rows:
        if t.get("state") != "filled":
            continue
        pos = positions.get(t["symbol"])
        cost = (t.get("buy_price") or 0) * (t.get("qty") or 0)
        invested += cost
        if pos:
            unrealized += float(pos.get("market_value") or 0) - cost
    value = budget_usd + realized + unrealized
    return {"value": value, "spendable": max(min(value - invested - unrealized - waiting, cash), 0.0)}


def plan(picks: list[dict], held: set[str], waiting: set[str], value: float, spendable: float, date: str,
         share: float = PICK_SHARE) -> list[dict]:
    """Buy orders for picks not already held or waiting: `share` of the fund each, fractional shares to 4 places."""
    out, left = [], spendable
    for t in picks:
        sym = t["symbol"]
        if sym in held or sym in waiting:
            continue
        limit = _cents(t["entry"] * (1 + LIMIT_ABOVE))
        dollars = min(value * share, left)
        qty = math.floor(dollars / limit * 10_000) / 10_000 if limit > 0 else 0
        if qty * limit < max(MIN_ORDER, value * share / 2):  # a crumb would take a pick's place for a few dollars
            out.append({"symbol": sym, "skip": f"the fund has ${left:,.2f} left, not enough for a slice"})
            continue
        if not t["stop"] < limit < t["target"]:
            out.append({"symbol": sym, "skip": "stop and target do not sit either side of the price"})
            continue
        left -= qty * limit
        out.append({"symbol": sym, "qty": qty, "limit": limit, "stop": _cents(t["stop"]), "target": _cents(t["target"]),
                    "until": t["until"], "order": {"symbol": sym, "qty": f"{qty:.4f}", "side": "buy", "type": "limit",
                                                   "limit_price": f"{limit:.2f}", "time_in_force": "day",
                                                   "client_order_id": client_id(date, sym)}})
    return out


def exit_reason(trade: dict, price: float | None, today: str) -> str | None:
    """Why a held pick should be sold now, or None to hold it."""
    if price is not None and trade["target"] and price >= trade["target"]:
        return "hit the target"
    if price is not None and trade["stop"] and price <= trade["stop"]:
        return "fell to the stop"
    if trade["until"] and trade["until"] <= today:
        return "28 days are up"
    return None


# --- local record -------------------------------------------------------------------------------------------------

def _ready(conn) -> None:
    conn.executescript(SCHEMA)


def trades(conn) -> list[dict]:
    _ready(conn)
    rows = conn.execute(f"SELECT {','.join(COLUMNS)} FROM broker_trades ORDER BY date DESC, symbol").fetchall()
    return [dict(zip(COLUMNS, r)) for r in rows]


def _set(conn, cid: str, **fields) -> None:
    conn.execute(f"UPDATE broker_trades SET {', '.join(f'{k} = ?' for k in fields)} WHERE client_id = ?", (*fields.values(), cid))
    conn.commit()


def log_lines(conn, limit: int = 40) -> list[tuple[str, str]]:
    _ready(conn)
    return conn.execute("SELECT at, line FROM broker_log ORDER BY rowid DESC LIMIT ?", (limit,)).fetchall()


def start(conn) -> dict | None:
    _ready(conn)
    row = conn.execute("SELECT at, equity, voo, budget_zar, budget_usd, rate FROM broker_start WHERE id = 1").fetchone()
    return dict(zip(["at", "equity", "voo", "budget_zar", "budget_usd", "rate"], row)) if row else None


def synced_for(conn) -> str | None:
    """The report date the paper fund was last updated for."""
    _ready(conn)
    row = conn.execute("SELECT date FROM broker_synced WHERE id = 1").fetchone()
    return row[0] if row else None


def _insert(conn, symbol, date, order_id, cid, qty, limit, stop, target, until, note="") -> None:
    conn.execute(f"INSERT OR IGNORE INTO broker_trades ({','.join(COLUMNS[:11])}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'waiting', ?)",
                 (symbol, date, order_id, cid, qty, limit, stop, target, until, note))
    conn.commit()


def _adopt(conn, o: dict, plans: dict) -> None:
    """Records a buy Alpaca has but this Mac lost (a crash or timeout after it went in), so it is still managed."""
    parts = str(o.get("client_order_id", "")).split("-")
    if len(parts) < 5 or parts[0] != PREFIX:
        return
    date, symbol = "-".join(parts[1:4]), parts[4]  # a resent order ends -2, -3
    p = plans.get(symbol) or {}
    until = p.get("until") or (dt.date.fromisoformat(date) + dt.timedelta(days=HOLD_DAYS)).isoformat()
    _insert(conn, symbol, date, o["id"], o["client_order_id"], float(o.get("qty") or 0), float(o.get("limit_price") or 0),
            p.get("stop"), p.get("target"), until, "found on Alpaca")


# --- one sync -----------------------------------------------------------------------------------------------------

def _refresh(conn, api: Client, plans: dict, say) -> None:
    """Brings each open trade up to date: buys filled or expired, stops hit, sells done."""
    known = {t["client_id"] for t in trades(conn)}
    for o in api.orders("all"):
        cid = str(o.get("client_order_id", ""))
        if cid.startswith(PREFIX + "-") and cid not in known and o.get("side") == "buy" and o.get("status") not in ("canceled", "expired", "rejected"):
            _adopt(conn, o, plans)
    for t in trades(conn):
        cid = t["client_id"]
        if t["state"] == "waiting":
            o = api.order(t["order_id"])
            got = float(o.get("filled_qty") or 0)
            if o.get("status") == "filled" or (o.get("status") in DONE and got > 0):
                price = float(o["filled_avg_price"])
                _set(conn, cid, state="filled", qty=got, buy_price=price, note=f"bought {got:g} at ${price:,.2f}")
                say(f"bought {got:g} {t['symbol']} at ${price:,.2f}")
            elif o.get("status") in DONE:
                _set(conn, cid, state="cancelled", note="the price ran away; the buy expired")
                say(f"{t['symbol']}: the buy at ${t['limit_price']:,.2f} did not fill and expired")
        elif t["state"] == "filled" and t["stop_id"]:
            o = api.order(t["stop_id"])
            if o.get("status") == "filled":
                price = float(o["filled_avg_price"])
                _set(conn, cid, state="closed", exit_price=price, exit_date=str(o.get("filled_at", ""))[:10], note=f"hit the stop, sold at ${price:,.2f}")
                say(f"sold {t['symbol']}: hit the stop at ${price:,.2f}")
        elif t["state"] == "selling" and t["exit_id"]:
            o = api.order(t["exit_id"])
            if o.get("status") == "filled":
                price = float(o["filled_avg_price"])
                _set(conn, cid, state="closed", exit_price=price, exit_date=str(o.get("filled_at", ""))[:10],
                     note=f"{t['note']}, sold at ${price:,.2f}")
                say(f"sold {t['symbol']} at ${price:,.2f}")
            elif o.get("status") in ("canceled", "expired", "rejected"):
                _set(conn, cid, state="filled", exit_id=None)  # try again tonight


def _clear_orders(api: Client, symbol: str, say, wait: float = 6.0, sleep=time.sleep) -> bool:
    """Cancels every open order on a symbol (a stop holds the shares) and waits until Alpaca confirms."""
    try:
        ids = [o["id"] for o in api.open_for(symbol)]
    except BrokerError as error:
        say(f"could not list {symbol}'s orders: {error}")
        return False
    for oid in ids:
        try:
            api.cancel(oid)
        except BrokerError as error:
            say(f"could not cancel a {symbol} order: {error}")
    waited = 0.0
    while waited <= wait:
        try:
            if all(api.order(oid).get("status") in DONE for oid in ids):
                return True
        except BrokerError:
            pass
        sleep(0.5)
        waited += 0.5
    say(f"{symbol}'s stop was still being cancelled; it is retried at the next update")
    return False


def _arm_stop(conn, api: Client, t: dict, pos: dict, armed: str, tries: int = 5) -> str | None:
    """Sends the stop for the next session. Alpaca keeps every client id forever, so an id already used (an earlier
    update's stop, since cancelled or expired) is retried as -2, -3...; one still live is kept. Returns an error or None."""
    for n in range(1, tries + 1):
        cid = armed if n == 1 else f"{armed}-{n}"
        try:
            stop = api.submit({"symbol": t["symbol"], "qty": str(pos["qty"]), "side": "sell", "type": "stop",
                               "stop_price": f"{t['stop']:.2f}", "time_in_force": "day", "client_order_id": cid})
            _set(conn, t["client_id"], stop_id=stop.get("id"))
            return None
        except BrokerError as error:
            if "unique" not in str(error).lower():
                return str(error)
        try:
            old = api.by_client_id(cid)
        except BrokerError as error:
            return f"{cid} is taken and could not be looked up: {error}"
        if old.get("status") not in DONE:
            _set(conn, t["client_id"], stop_id=old.get("id"))
            return None
    return f"{armed} and {tries - 1} retries are all taken"


def _start(conn, api: Client, acct: dict, rate: float | None, today: str, say) -> dict:
    row = start(conn)
    if row:
        if row["voo"] is None and (voo := api.last_trade("VOO")):
            conn.execute("UPDATE broker_start SET voo = ? WHERE id = 1", (voo,))
            conn.commit()
        return start(conn)
    if not rate:
        raise BrokerError("No rand rate yet, so the R budget can't be set. It is fetched by the next scan.")
    zar = budget_zar()
    usd = zar / rate
    voo = api.last_trade("VOO")
    conn.execute("INSERT INTO broker_start VALUES (1, ?, ?, ?, ?, ?, ?)", (today, float(acct["equity"]), voo, zar, usd, rate))
    conn.commit()
    say(f"started the fund with R{zar:,.0f} = ${usd:,.2f} at R{rate:.2f} a dollar" + (f"; VOO at ${voo:,.2f}" if voo else ""))
    return start(conn)


def sync(conn, picks: list[dict], date: str, api: Client | None = None, today: str | None = None, rate: float | None = None,
         log=print, sleep=time.sleep) -> dict:
    """One update: settle what happened, sell what is due, re-arm stops, buy new picks. Returns a summary."""
    api = api or Client()
    today = today or dt.date.today().isoformat()
    _ready(conn)
    lines = []

    def say(text: str) -> None:
        lines.append(text)
        conn.execute("INSERT INTO broker_log VALUES (?, ?)", (dt.datetime.now().isoformat(timespec="seconds"), text))
        conn.commit()  # each step is saved at once: an order Alpaca has must never be forgotten here
        log(f"paper: {text}")

    acct = api.account()
    first = _start(conn, api, acct, rate, today, say)
    try:  # stops are named after the session they guard, not the date here: two updates on one SA date can guard two sessions
        session = session_for(api.clock())
    except (BrokerError, KeyError, TypeError):
        session = today
    plans = {t["symbol"]: t for t in picks}
    _refresh(conn, api, plans, say)

    held = {p["symbol"]: p for p in api.positions()}
    holding = []
    for t in trades(conn):
        if t["state"] != "filled":
            continue
        pos = held.get(t["symbol"])
        if not pos:
            _set(conn, t["client_id"], state="closed", note=t["note"] + "; no longer held")
            continue
        price = float(pos.get("current_price") or 0) or None
        why = exit_reason(t, price, today)
        armed = client_id(session, t["symbol"], "stop")
        if not why:
            try:  # a second update for the same session keeps its stop instead of cancelling and re-sending it
                if any(str(o.get("client_order_id", "")).startswith(armed) for o in api.open_for(t["symbol"])):
                    holding.append(t["symbol"])
                    continue
            except BrokerError:
                pass
        if not _clear_orders(api, t["symbol"], say, sleep=sleep):  # last night's stop, if still open
            continue
        if why:
            try:
                o = api.close_position(t["symbol"])
            except BrokerError as error:
                say(f"could not sell {t['symbol']}: {error}")
                continue
            _set(conn, t["client_id"], state="selling", exit_id=o.get("id"), note=why)
            say(f"sell {t['symbol']} at the next open: {why}" + (f" (${price:,.2f})" if price else ""))
            continue
        error = _arm_stop(conn, api, t, pos, armed)
        if error:
            say(f"{t['symbol']}: no stop order for the next session ({error}); the next update still sells it below ${t['stop']:,.2f}")
        holding.append(t["symbol"])
    if holding:
        say("hold " + ", ".join(sorted(holding)) + " (stop orders queued for the next session)")

    rows = trades(conn)
    waiting_rows = [t for t in rows if t["state"] == "waiting"]
    acct = api.account()
    pot = fund(first["budget_usd"], rows, held,
               sum((t["qty"] or 0) * (t["limit_price"] or 0) for t in waiting_rows), float(acct["cash"]))
    busy = set(held) | {t["symbol"] for t in rows if t["state"] in ("filled", "selling")}
    bought = 0
    for o in plan(picks, busy, {t["symbol"] for t in waiting_rows}, pot["value"], pot["spendable"], date, pick_share()):
        if "skip" in o:
            say(f"skipped {o['symbol']}: {o['skip']}")
            continue
        cid = o["order"]["client_order_id"]
        try:
            placed = api.submit(o["order"])
        except BrokerError as error:
            try:  # a timeout or a repeat may still mean Alpaca has it: look it up before giving up
                placed = api.by_client_id(cid)
            except BrokerError:
                say(f"could not buy {o['symbol']}: {error}")
                continue
        _insert(conn, o["symbol"], date, placed["id"], cid, o["qty"], o["limit"], o["stop"], o["target"], o["until"])
        bought += 1
        pot["spendable"] -= o["qty"] * o["limit"]
        say(f"buy {o['qty']:g} {o['symbol']} (${o['qty'] * o['limit']:,.2f}) up to ${o['limit']:,.2f} at the next open; "
            f"stop ${o['stop']:,.2f}, target ${o['target']:,.2f}, until {o['until']}")
    if not lines:
        say("nothing to do")
    conn.execute("INSERT OR REPLACE INTO broker_synced VALUES (1, ?)", (date,))
    conn.commit()
    return {"bought": bought, "lines": lines, "fund": pot["value"], "spendable": pot["spendable"]}


def safe_sync(conn, body: dict, date: str, log=print) -> None:
    """The scan's step: never fails the scan, does nothing without keys. With the cloud fund set up, the Picks are sent
    there and this Mac never trades (two traders on one account would fight over the stops)."""
    from . import cloud
    if cloud.enabled():
        try:
            from . import fx
            out = cloud.push(body.get("swing") or [], date, (fx.cached() or {}).get("rate"))
        except Exception as error:  # the next auto-update tries again: synced_for stays behind
            log(f"paper (cloud) step skipped: {error}"[:300])
            return
        _ready(conn)
        conn.execute("INSERT OR REPLACE INTO broker_synced VALUES (1, ?)", (date,))
        conn.commit()
        for line in out.get("lines") or [out.get("note") or "picks sent"]:
            log(f"paper (cloud): {line}")
        return
    if not enabled():
        return
    try:
        from . import fx
        sync(conn, body.get("swing") or [], date, rate=(fx.cached() or {}).get("rate"), log=log)
    except Exception as error:
        log(f"paper trading step skipped: {error}"[:300])
