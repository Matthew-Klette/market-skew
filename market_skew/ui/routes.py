"""The POST side of the local server: the host check and one handler per path. `app` is the server module (its saves, locks and
scan control), passed in so this file never imports it. Every handler takes the parsed JSON object and returns (status, body)."""
import re

from .. import allocation, bought, breaking, holdings, monthly, settings, store
from . import chat, home_view, money_ctx
from .fmt import DOLLAR_RATE

LOCAL_HOSTS = ("127.0.0.1", "localhost")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
NOT_A_TICKER = (400, {"error": "Not a ticker."})


def host_ok(header: str, port: int) -> bool:
    """The Host header must be exactly 127.0.0.1:<port> or localhost:<port> for this server's port: no suffixes, no userinfo."""
    host, sep, given = (header or "").strip().lower().rpartition(":")
    return bool(sep) and host in LOCAL_HOSTS and given.isascii() and given.isdigit() and int(given) == port and str(int(given)) == given


def _ticker(data: dict) -> str | None:
    symbol = str(data.get("symbol", "")).upper()
    return symbol if holdings.TICKER.fullmatch(symbol) else None


def _run(data, app):
    return 200, {"started": app.start_scan()}


def _watch(data, app):
    symbol = _ticker(data)
    return (200, {"on": app.toggle_watch(symbol)}) if symbol else NOT_A_TICKER


def _exclude(data, app):
    symbol = _ticker(data)
    if not symbol:
        return NOT_A_TICKER
    with app.WATCH_LOCK:
        holdings.exclude(symbol)
    return 200, {"excluded": symbol}


def _include(data, app):
    symbol = _ticker(data)
    if not symbol:
        return NOT_A_TICKER
    with app.WATCH_LOCK:
        holdings.include(symbol)
    return 200, {"included": symbol}


def _accept(data, app):
    import datetime as dt
    stamp = dt.datetime.now().isoformat(timespec="seconds")
    app.save_prefs({"accepted_terms": stamp})
    return 200, {"accepted": stamp}


def _theme(data, app):
    theme = "dark" if data.get("theme") == "dark" else "light"
    app.save_prefs({"theme": theme})
    return 200, {"theme": theme}


def _settings(data, app):
    contact = str(data.get("sec_contact", "")).strip()
    if contact and not settings.valid_email(contact):
        return 400, {"error": "That doesn't look like an email address."}
    app.save_prefs({"sec_contact": contact})
    return 200, {"sec_contact": contact}


def _in_rand(data: dict, key: str) -> float | None:
    """A typed amount as rand. A dollar box nobody touched comes with the exact rand behind it."""
    if data.get("currency") != "usd":
        return monthly.parse_amount(data.get(key))
    if data.get(f"{key}_rand") is not None:
        return monthly.parse_amount(data[f"{key}_rand"])
    value, rate = monthly.parse_amount(data.get(key)), DOLLAR_RATE.get()
    if value is not None and not rate:
        raise ValueError("There is no exchange rate yet. Switch to rand, or run a scan first.")
    return None if value is None else float(round(value * rate))


def _currency(data, app):
    currency = "usd" if data.get("currency") == "usd" else "zar"
    if currency == "usd" and not app.dollar_rate():
        return 200, {"error": "There is no exchange rate yet. Run a scan first."}
    app.save_prefs({"currency": currency})
    return 200, {"currency": currency}


def _typed(data) -> tuple[float, dict]:
    """The amount and the two options from the first screen. ValueError with the sentence to show when they can't be used."""
    amount = _in_rand(data, "amount")
    if amount is None:
        raise ValueError("Type an amount and the split shows here.")
    try:
        most = _in_rand(data, "tfsa_max")
    except ValueError:
        raise ValueError("The monthly TFSA amount should be rand, like 3000.") from None
    strat = data.get("strategy")
    return amount, {"stocks": data.get("stocks") is not False, "tfsa_max": most,
                    "strategy": strat if isinstance(strat, str) and strat in allocation.STRATEGIES else None}


def _split(data, app):
    """The first screen: one amount, the drawn split back. A blank or unreadable amount gets a sentence and is never saved."""
    try:
        amount, options = _typed(data)
    except ValueError as error:
        return 200, {"html": home_view.say(str(error)), "note": ""}
    return 200, app.split_answer(amount, options, data.get("save") is True)


def _bought(data, app):
    """Tick or untick one line: the line as it was on screen, plus the amount and options it was drawn for."""
    symbol, rand = _ticker(data), data.get("rand")
    if not symbol or data.get("account") not in bought.ACCOUNTS or type(rand) is not int or type(data.get("on")) is not bool:
        return 400, {"error": "That tick didn't make sense."}
    try:
        amount, options = _typed(data)
    except ValueError as error:
        return 400, {"error": str(error)}
    return 200, app.tick_answer(amount, options, data["account"], symbol, rand, data["on"])


def _ask(data, app):
    view = data.get("view") if data.get("view") in app.VIEW_PATHS.values() and data.get("view") != "money" else "overview"
    date = data.get("date") if isinstance(data.get("date"), str) and DATE.match(data["date"]) else None
    raw = data.get("turns") if isinstance(data.get("turns"), list) else []
    turns = [(t[0][:600], t[1][:4000]) for t in raw[-chat.MAX_TURNS:]
             if isinstance(t, list) and len(t) == 2 and all(isinstance(x, str) for x in t)]
    with store.connect() as conn:
        report = store.report(conn, date) or store.report(conn)
        history = store.history(conn) if view == "backtest" else None
        if report and view == "picks":
            scores = breaking.apply(store.sentinel(conn, report["date"])[1], store.breaking(conn))
            report = {**report, "sentinel_brief": app.sentinel_brief(report, scores)}
    if not report:
        return 400, {"error": "There is no report to ask about yet."}
    try:
        return 200, {"answer": chat.ask(str(data.get("question", "")), turns, chat.brief(view, report, history))}
    except chat.ChatError as error:
        return 200, {"error": str(error)}


def _update_check(data, app):
    return 200, app.update_state()


def _update(data, app):
    return 200, app.begin_update()


ROUTES = {"/update/check": _update_check, "/update": _update, "/accept": _accept, "/run": _run, "/watch": _watch, "/exclude": _exclude, "/include": _include,"/theme": _theme, "/currency": _currency, "/settings": _settings, "/split": _split, "/bought": _bought,
          "/ask": _ask}


def dispatch(path: str, data: dict, app) -> tuple[int, dict]:
    if path in ROUTES:
        return ROUTES[path](data, app)
    if path in money_ctx.POSTS:
        return money_ctx.post(path, data, app.save_prefs)
    return 404, {"error": "Not found."}
