"""Local dashboard on 127.0.0.1. Read-only views plus four small actions: run a scan, star a ticker, theme, ask."""
import datetime
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import urllib.parse
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .. import allocation, atomic, bought, breaking, buynow, funds, fx, holdings, jse, money_rules, monthly, prediction, radar, scan, store, system, updater
from ..backtest import summary
from ..picks import holdings_check, without
from .fmt import DOLLAR_RATE
from . import home_view, money_ctx, money_view, plan_view, radar_view, research_view, routes, views

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
PREFS = ROOT / "config" / "prefs.json"
STATIC = {"/app.css": (HERE / "app.css", "text/css; charset=utf-8"), "/app.js": (HERE / "app.js", "text/javascript; charset=utf-8"),
          "/favicon.ico": (ROOT / "app" / "AppIcon.ico", "image/x-icon")}  # the Windows app window takes its icon from this
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; img-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
    "X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin", "Cache-Control": "no-store",
}
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TICKER = holdings.TICKER
WATCH_LOCK = threading.Lock()
PREFS_LOCK = threading.Lock()
MAX_BODY = 32 * 1024
TOKEN = secrets.token_urlsafe(24)
UPDATE_LOCK = threading.Lock()
UPDATE_EVERY = 3600  # seconds between looks at GitHub
_update_seen: dict = {}
_running: list = []  # the server in this process, so a restart can come back on the same port
VIEW_PATHS = {"/": "home", "/picks": "picks", "/more": "more", "/money": "money", "/market": "overview", "/research": "research", "/stocks": "stocks", "/backtest": "backtest", "/how": "how"}
CARD = re.compile(r"/research/([^/]+)")


def prefs() -> dict:
    try:
        return json.loads(PREFS.read_text())
    except (OSError, ValueError):
        return {}


def keep_unreadable() -> None:
    """A settings file that can't be read is set aside before a save replaces it, so nothing in it is lost."""
    try:
        json.loads(PREFS.read_text())
    except FileNotFoundError:
        return
    except ValueError:
        os.replace(PREFS, PREFS.with_name(f"{PREFS.name}.unreadable-{datetime.datetime.now():%Y%m%d-%H%M%S}"))


def update_prefs(change) -> None:
    """Read, change and write prefs under one lock; the write is a temp file renamed into place, so a crash or a second
    request never leaves a half-written file. `change(saved)` returns the keys to set."""
    with PREFS_LOCK:
        keep_unreadable()
        merged = {**prefs(), **change(prefs())}
        temp = PREFS.with_name(PREFS.name + ".tmp")
        temp.write_text(json.dumps(merged))
        os.replace(temp, PREFS)


def save_prefs(values: dict) -> None:
    update_prefs(lambda _saved: values)


def month_key(today: datetime.date | None = None) -> str:
    return (today or datetime.date.today()).strftime("%Y-%m")


def amounts_for(month: str, saved: dict | None = None) -> dict:
    """This month's TFSA and USD amounts in rand; unset values fall back to the defaults."""
    stored = ((saved if saved is not None else prefs()).get("amounts") or {}).get(month) or {}
    out = {}
    for key, default in plan_view.DEFAULT_AMOUNTS.items():
        value = stored.get(key)
        out[key] = float(value) if isinstance(value, (int, float)) and value >= 0 else default
    return out


def save_amounts(month: str, values: dict) -> dict:
    """Merge into that month's amounts (other months untouched) and return them."""
    merged: dict = {}

    def change(saved: dict) -> dict:
        merged.update(amounts_for(month, saved), **values)
        return {"amounts": {**(saved.get("amounts") or {}), month: dict(merged)}}
    update_prefs(change)
    return merged


def month_total(saved: dict | None = None) -> tuple[float | None, bool]:
    """(this month's total in rand, carried over?). A new month starts from the last month that had money in it; None on a fresh install."""
    stored = (saved if saved is not None else prefs()).get("amounts") or {}
    month = month_key()
    if month in stored:
        return sum(amounts_for(month, {"amounts": stored}).values()), False
    for earlier in sorted((m for m in stored if m < month), reverse=True):
        total = sum(amounts_for(earlier, {"amounts": stored}).values())
        if total > 0:
            return total, True
    return None, False


def split_options(saved: dict) -> dict:
    """The choices under the amount: include single stocks, a monthly TFSA maximum, and the investment strategy."""
    chosen = saved.get("invest") if isinstance(saved.get("invest"), dict) else {}
    most = chosen.get("tfsa_max")
    strat = chosen.get("strategy")
    return {"stocks": chosen.get("stocks") is not False,
            "tfsa_max": float(most) if isinstance(most, (int, float)) and not isinstance(most, bool) and most >= 0 else None,
            "strategy": strat if strat in allocation.STRATEGIES else allocation.DEFAULT_STRATEGY}


def month_split(amount: float, report: dict | None, saved: dict, **options) -> dict:
    """The split every page shows: monthly.split fed from the saved report, the cached rate and the prefs."""
    report = report or {}
    return monthly.split(amount, report.get("funds") or {}, report.get("swing") or [], (fx.cached() or {}).get("rate"),
                         money=money_rules.current(saved), tilt=money_ctx.plan_lean(report, saved).get("drift_tilt"),
                         **{**split_options(saved), **options})


def month_plan(amount: float, report: dict | None, saved: dict, **options) -> dict:
    """month_split with this month's ticks on it: what is already in stays put and only the rest follows the scan."""
    report, chosen = report or {}, {**split_options(saved), **options}
    fresh = month_split(amount, report, saved, **chosen)
    plan = bought.read(saved, month_key())
    signals, picks, rate = report.get("funds") or {}, report.get("swing") or [], (fx.cached() or {}).get("rate")
    resplit = partial(allocation.allocate_whole, fund_signals=signals, candidates=[], rate=rate,
                      tilt=money_ctx.plan_lean(report, saved).get("drift_tilt"), strategy=chosen.get("strategy"))
    r = bought.apply(plan, fresh, chosen, resplit)
    return {**r, "lines": bought.priced(r["lines"], signals, picks, rate)} if plan else r


def month_amounts() -> dict:
    """TFSA and USD parts of this month's amount. Signals move money between funds, never between the accounts."""
    saved = prefs()
    total, _ = month_total(saved)
    r = month_plan(total or 0.0, None, saved)
    return {"tfsa": float(r["tfsa"]), "usd": float(r["usd"])}


def latest_report() -> dict | None:
    with store.connect() as conn:
        report = store.report(conn)
    return on_screen(report) if report else None


def split_answer(amount: float, options: dict, save: bool) -> dict:
    """What POST /split returns: the drawn lines and the single-stocks note. Saves the month and the options when asked."""
    report, saved = latest_report(), prefs()
    r = month_plan(amount, report, saved, **options)
    if save:
        save_amounts(month_key(), {"tfsa": float(r["tfsa"]), "usd": float(r["usd"])})
        save_prefs({"invest": options})
    return _drawn(r, report, options)


def _drawn(r: dict, report: dict | None, options: dict) -> dict:
    return {"html": home_view.result(r), "note": home_view.stock_note(r, (report or {}).get("swing") or [], options["stocks"])}


def tick_answer(amount: float, options: dict, account: str, symbol: str, rand: int, on: bool) -> dict:
    """What POST /bought returns: the list drawn again with that line ticked or unticked, saved with the amount it belongs to.
    "stale" when the line is no longer on the list (a scan finished since it was drawn): nothing is saved and the page says so."""
    report, month, found = latest_report(), month_key(), False

    def change(saved: dict) -> dict:
        nonlocal found
        r = month_plan(amount, report, saved, **options)
        found, plan = bought.mark(r, options, account, symbol, rand, datetime.date.today().isoformat() if on else None)
        if not found:
            return {}
        months = {k: v for k, v in (saved.get("bought") or {}).items() if k != month}
        ticks = {"bought": {**months, month: plan} if plan else months}
        r = month_plan(amount, report, {**saved, **ticks}, **options)  # an untick can lower a month held up by its ticks
        return {**ticks, "invest": options,
                "amounts": {**(saved.get("amounts") or {}), month: {"tfsa": float(r["tfsa"]), "usd": float(r["usd"])}}}
    update_prefs(change)
    return {**_drawn(month_plan(amount, report, prefs(), **options), report, options), "stale": not found}


def toggle_watch(symbol: str) -> bool:
    with WATCH_LOCK:
        return _toggle(symbol)


def _toggle(symbol: str) -> bool:
    current = [line for line in (scan.WATCHLIST.read_text().splitlines() if scan.WATCHLIST.exists() else [])]
    tickers = {line.strip().upper() for line in current if line.strip() and not line.startswith("#")}
    on = symbol not in tickers
    kept = [line for line in current if line.strip().upper() != symbol]
    atomic.write_text(scan.WATCHLIST, "\n".join(kept + ([symbol] if on else [])) + "\n")
    return on


_scan_child: list[subprocess.Popen] = []


def stop_scan() -> None:
    """The scan belongs to the app: quitting the app stops it, so nothing keeps working in the background."""
    stopped = False
    for child in _scan_child:
        if child.poll() is None:
            stopped = True
            system.stop_process(child)
    if stopped:
        scan.LOCK.unlink(missing_ok=True)
        scan.write_status(state="stopped", step="Stopped when the app closed. It picks up again next time you open it.")


def start_scan() -> bool:
    _scan_child[:] = [child for child in _scan_child if child.poll() is None]  # forget finished scans
    if _scan_child or scan.read_status().get("state") == "running":
        return False
    log = (ROOT / "data" / "logs")
    log.mkdir(parents=True, exist_ok=True)
    python = system.venv_python(ROOT / ".venv")
    child = subprocess.Popen([str(python if python.exists() else sys.executable), *system.python_flags(), "-B", str(ROOT / "skew"), "scan"],
                             cwd=ROOT, stdout=open(log / "scan.log", "a"), stderr=subprocess.STDOUT,
                             **system.low_priority())  # low priority so the computer stays responsive
    _scan_child.append(child)
    scan.write_status(state="running", step="Starting", done=0, total=0)
    return True


def _picks(report: dict) -> str:
    """Rand rate and JSE prices come from the saved caches (the scan refreshes them); the page never waits on the network."""
    rate = fx.cached()
    quotes = jse.cached() or report.get("jse") or {}
    mine = holdings.rows(holdings.load(), report.get("holdings") or [], quotes)
    buys = {h["symbol"]: holdings.buy_price(h) for h in holdings.load() if holdings.buy_price(h)}
    shown = {**report, **money_ctx.plan_lean(report, prefs()), "jse": quotes, "holdings": mine, "last_buys": buys, "rate_date": (rate or {}).get("date"),
             "forecaster_missing": not prediction.available() and not report.get("predictions")}
    total, _ = month_total()
    shown["plan_stocks"] = split_options(prefs())["stocks"]
    # Always the first screen's own lines, so the two pages can never disagree about the same money.
    shown["plan_lines"] = [x for x in month_plan(total or 0.0, report, prefs())["lines"] if x["account"] == "usd"]
    shown["strategy"] = split_options(prefs())["strategy"]
    return views.picks_page(shown, month_amounts(), (rate or {}).get("rate"), bool(total))


def _home(report: dict | None) -> str:
    saved = prefs()
    total, carried = month_total(saved)
    options = split_options(saved)
    r = month_plan(total, report, saved) if total is not None else None
    money = money_rules.current(saved)
    picks = (report or {}).get("swing") or []
    return home_view.page(r, carried, options["stocks"], options["tfsa_max"], int(money_rules.tfsa(money, 0.0)["room"]), money.get("tfsa_year", 0.0),
                          (report or {}).get("date"), home_view.stock_note(r, picks, options["stocks"]) if r else "", (report or {}).get("buy_now"),
                          options.get("strategy", allocation.DEFAULT_STRATEGY))


def sentinel_chip(row: dict) -> dict:
    """What a Picks card needs from a company's adjusted Quality score row."""
    return {"score": row["score"], "raw": row["raw_score"], "label": row["label"], "checked": row.get("breaking") is not None}


def sentinel_brief(report: dict, scores: list[dict]) -> list[dict]:
    """The adjusted score and what_breaks of each pick, for the chat brief."""
    shown = {x["symbol"] for x in (report.get("swing") or [])}
    return [{**sentinel_chip(r), "symbol": r["symbol"], "what_breaks": (r.get("breaking") or {}).get("what_breaks")}
            for r in scores if r["symbol"] in shown]


def on_screen(report: dict) -> dict:
    """What the first screen and the Picks page both use: the picks without the names you can't buy. Reads saved data only."""
    skip = holdings.excluded()
    if report.get("swing") is None:
        return report
    hidden = [p["symbol"] for p in report["swing"] if p["symbol"] in skip]
    return {**report, "swing": without(report["swing"], skip), "swing_hidden": hidden}


def dollar_rate() -> float | None:
    return (fx.cached() or {}).get("rate")


def use_currency(chosen) -> None:
    """Dollars for this request when chosen and a rate is saved, else rand. Everything stays saved in rand."""
    DOLLAR_RATE.set(dollar_rate() if chosen == "usd" else None)


def _not_found() -> str:
    """The app window has no address bar or back button, so a dead page still carries the menu."""
    return views.shell("missing", "Page not found", views.not_found(), None, [], TOKEN, prefs().get("theme", "system"), scan.read_status())


def render(path: str, query: dict) -> tuple[int, str]:
    use_currency(prefs().get("currency"))
    card = CARD.fullmatch(path)
    symbol = card.group(1).upper() if card else None
    if card and not TICKER.fullmatch(symbol):
        return 404, _not_found()
    view = "research" if card else VIEW_PATHS.get(path)
    if not view:
        return 404, _not_found()
    date = query.get("date", [None])[0]
    date = date if date and DATE.match(date) and view in views.DATED else None
    with store.connect() as conn:
        dates = store.report_dates(conn)
        report = store.report(conn, date) or store.report(conn)
        history = store.history(conn) if view == "backtest" else None
        scores = []
        if view in ("research", "picks", "home"):  # adjusted scores: the stored Quality score rows minus Claude's saved deductions
            scores = breaking.apply(store.sentinel(conn, report["date"] if report else None)[1], store.breaking(conn))
    if report:  # stars and warning lights follow the live watchlist, not the one saved with the scan
        watching = scan.watchlist()
        report = {**report, "stocks": [{**s, "watch": s["symbol"] in watching} for s in report["stocks"]]}
        report["plan_funds"] = allocation.STRATEGIES[split_options(prefs())["strategy"]]["funds"]
        if view == "home":
            report = on_screen(report)
            report["buy_now"] = buynow.check(report, scores, holdings.excluded())
        if view == "picks":
            with store.connect() as conn:
                day = store.stocks_on(conn, report["date"])
            names = {s["symbol"]: s.get("name") for s in report["stocks"]}
            owned = {h["symbol"] for h in holdings.load() if h["account"] == "usd"}
            lights = holdings_check(day.assign(name=day["symbol"].map(names)), owned) if not day.empty else []
            fund_rows = {s: funds.as_holding(s, f) for s, f in (report.get("funds") or {}).items() if s in owned}
            report["holdings"] = [fund_rows.get(x["symbol"], x) if x["light"] == "none" else x for x in lights]
            report["holdings"] += [fund_rows[s] for s in sorted(fund_rows) if s not in {x["symbol"] for x in lights}]
            report = {**on_screen(report), "sentinel": {r["symbol"]: sentinel_chip(r) for r in scores}}
            report["sentinel_brief"] = sentinel_brief(report, scores)
            report["buy_now"] = buynow.check(report, scores, holdings.excluded())
    status = scan.read_status()
    theme = prefs().get("theme", "system")
    if not prefs().get("accepted_terms"):  # a one-time "not financial advice" screen before anything else
        body = views.accept_gate()
    elif view == "home":
        body = _home(report)
    elif view == "more":
        body = views.more()
    elif view == "how":
        body = views.how(prefs().get("sec_contact") or "")
    elif view == "backtest":
        body = views.backtest(summary(history))
    elif view == "research":
        radar_rows = radar.enrich(radar.load(), (report or {}).get("stocks") or [])
        body = research_view.page(scores, report, symbol) + (radar_view.section(radar_rows) if symbol is None else "")
    elif view == "money":
        body = money_view.page(money_ctx.page_ctx(report, prefs(), month_amounts()))
    elif not report:
        body = views.empty_state()
    else:
        body = {"overview": views.overview, "stocks": views.stocks}.get(view, lambda r: _picks(r))(report)
    return 200, views.shell(view, dict((k, l) for k, _, l in views.TABS)[view], body, report, dates, TOKEN, theme, status, path)


class Handler(BaseHTTPRequestHandler):
    server_version = "MarketSkew"

    def log_message(self, *_):
        pass

    def _send(self, code: int, body: bytes, kind: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        for k, v in HEADERS.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, value) -> None:
        self._send(code, json.dumps(value).encode(), "application/json; charset=utf-8")

    def _local(self) -> bool:
        return routes.host_ok(self.headers.get("Host", ""), self.server.server_address[1])

    def do_GET(self):
        if not self._local():
            return self._send(421, b"Wrong host", "text/plain")
        url = urllib.parse.urlsplit(self.path)
        if url.path in STATIC:
            path, kind = STATIC[url.path]
            return self._send(200, path.read_bytes(), kind)
        if url.path == "/status":
            return self._json(200, scan.read_status())
        code, html = render(url.path, urllib.parse.parse_qs(url.query))
        self._send(code, html.encode(), "text/html; charset=utf-8")

    def do_POST(self):
        # Read the body before any answer: replying with it still unread makes Windows reset the connection, so the page
        # (and the tests) saw a dropped connection instead of the 403. A body too long to read closes the connection instead.
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if not 0 <= length <= MAX_BODY:
            self.close_connection = True
            return self._json(413, {"error": "Too long."})
        raw = self.rfile.read(length)
        sent = self.headers.get("X-Skew-Token", "").encode("utf-8", "replace")
        if not self._local() or not secrets.compare_digest(sent, TOKEN.encode()):
            return self._json(403, {"error": "The app restarted. Reload the page."})
        try:
            data = json.loads(raw or b"{}")
        except ValueError:
            return self._json(400, {"error": "Bad request."})
        if not isinstance(data, dict):
            return self._json(400, {"error": "Bad request."})
        use_currency(data.get("currency") or prefs().get("currency"))
        self._json(*routes.dispatch(urllib.parse.urlsplit(self.path).path, data, sys.modules[__name__]))


def _watch_parent() -> None:
    parent = os.getppid()
    while True:
        time.sleep(2)
        if os.getppid() != parent:
            stop_scan()
            os._exit(0)


def _scan_if_stale() -> None:
    with store.connect() as conn:
        latest = store.report(conn)
    if scan.is_stale(latest):
        start_scan()


def make_server(port: int = 8765) -> tuple[ThreadingHTTPServer, str]:
    """The dashboard server on 127.0.0.1 (port 0 picks a free one) and its address."""
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    _running[:] = [httpd]
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}/"


def update_state() -> dict:
    """The version waiting on GitHub (looked up at most once an hour) and, once after a restart, how the update went."""
    updater.page_works()
    with UPDATE_LOCK:
        if not _update_seen or time.monotonic() - _update_seen["at"] > UPDATE_EVERY:
            _update_seen.update(version=updater.available(), at=time.monotonic())
        said = os.environ.pop(updater.RESULT, "")
        return {"version": _update_seen["version"], "last": "" if not said else "done" if said.startswith(("updated to", "up to date")) else "failed"}


def restart_command(argv: list[str], port: int) -> list[str]:
    """The command this process was started with, on the port the open window already uses."""
    kept = [x for i, x in enumerate(argv) if x != "--port" and (i == 0 or argv[i - 1] != "--port")]
    return [sys.executable, *kept[1:], "--port", str(port)]


def restart() -> None:
    """Mac: become a fresh copy of this process. The process id stays the same, so the window keeps its server."""
    port = _running[0].server_address[1]
    stop_scan()
    os.execv(sys.executable, restart_command(sys.orig_argv, port))


def begin_update() -> dict:
    updater.request()
    timer = threading.Timer(0.5, restart)  # after this answer has reached the page
    timer.daemon = True
    timer.start()
    return {"restarting": True}


def serve(port: int = 8765, exit_with_parent: bool = False) -> None:
    httpd, url = make_server(port)
    print(url, flush=True)
    if exit_with_parent:  # running inside the app: scan on open when needed, stop with the app
        threading.Thread(target=_watch_parent, daemon=True).start()
        import signal
        signal.signal(signal.SIGTERM, lambda *_: (stop_scan(), os._exit(0)))
        _scan_if_stale()
    httpd.serve_forever()
