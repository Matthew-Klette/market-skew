"""The Paper fund page: the Picks traded on an Alpaca practice account (fake money), read live from Alpaca, vs VOO."""
import datetime as dt

from .. import broker, cloud
from .fmt import e, money, pct, tone

STATE = {"waiting": "Buy waiting for the open", "filled": "Holding", "selling": "Selling at the open", "closed": "Sold",
         "cancelled": "Not bought"}


def _tile(label: str, value: str, note: str, cls: str = "") -> str:
    return (f'<div class="tile"><div class="tile-label">{e(label)}</div><div class="tile-value {cls}">{value}</div>'
            f'<div class="tile-note">{e(note)}</div></div>')


def gather(conn) -> dict:
    """Everything the page shows. Network errors become a message, never a crash. With the cloud fund set up, the
    record (trades, log, start) comes from the cloud; prices still come straight from Alpaca when the keys are here."""
    if cloud.enabled():
        ctx = {"on": True, "trades": [], "log": [], "start": None}
        try:
            got = cloud.state()
            ctx.update(trades=got.get("trades") or [], start=got.get("start"),
                       log=[(r["at"], r["line"]) for r in got.get("log") or []],
                       cloud={"last_tick": got.get("last_tick"), "last_error": got.get("last_error")})
        except cloud.CloudError as error:
            ctx["error"] = str(error)
            return ctx
        if not broker.enabled():
            return ctx
    else:
        ctx = {"on": broker.enabled(), "trades": broker.trades(conn), "log": broker.log_lines(conn), "start": broker.start(conn)}
    if not ctx["on"]:
        return ctx
    try:
        api = broker.Client()
        ctx["account"] = api.account()
        ctx["positions"] = api.positions()
        ctx["voo"] = api.last_trade("VOO")
    except broker.BrokerError as error:
        ctx["error"] = str(error)
    return ctx


def _rand(usd: float | None, rate: float | None) -> str:
    return f"R{usd * rate:,.0f}" if usd is not None and rate else "–"


def _positions(rows: list[dict], plans: dict) -> str:
    if not rows:
        return '<p class="hint">Nothing held yet. Buys wait for New York to open (16:30 in South Africa, 15:30 in US summer).</p>'
    body = ""
    for p in sorted(rows, key=lambda x: x["symbol"]):
        t = plans.get(p["symbol"]) or {}
        ret = float(p["unrealized_plpc"]) if p.get("unrealized_plpc") not in (None, "") else None
        body += (f'<tr><td><b>{e(p["symbol"])}</b></td><td>{float(p["qty"]):g}</td><td>${money(float(p["avg_entry_price"]))}</td>'
                 f'<td>${money(float(p["current_price"]))}</td><td>${money(float(p["market_value"]))}</td><td class="{tone(ret)}">{pct(ret)}</td>'
                 f'<td>{"$" + money(t["stop"]) if t.get("stop") else "–"}</td><td>{"$" + money(t["target"]) if t.get("target") else "–"}</td>'
                 f'<td>{e(t.get("until") or "–")}</td></tr>')
    return (f'<div class="table-wrap"><table class="data"><thead><tr><th>Stock</th><th>Shares</th><th>Bought at</th><th>Now</th>'
            f'<th>Worth</th><th>Gain</th><th>Sells if below</th><th>Takes profit at</th><th>Give-up date</th></tr></thead><tbody>{body}</tbody></table></div>')


def _trades(rows: list[dict]) -> str:
    if not rows:
        return '<p class="hint">No trades yet. The next update sends its Picks here.</p>'
    def ret(t):
        return t["exit_price"] / t["buy_price"] - 1 if t.get("exit_price") and t.get("buy_price") else None
    body = "".join(f'<tr><td><b>{e(t["symbol"])}</b></td><td>{e(t["date"])}</td><td>{(t["qty"] or 0):g}</td>'
                   f'<td>{"$" + money(t["buy_price"]) if t.get("buy_price") else "up to $" + money(t["limit_price"])}</td>'
                   f'<td>{e(STATE.get(t["state"], t["state"]))}</td><td class="{tone(ret(t))}">{pct(ret(t))}</td>'
                   f'<td class="muted">{e(t["note"])}</td></tr>' for t in rows)
    return (f'<div class="table-wrap"><table class="data"><thead><tr><th>Stock</th><th>Picked on</th><th>Shares</th><th>Price</th>'
            f'<th>Status</th><th>Result</th><th>Note</th></tr></thead><tbody>{body}</tbody></table></div>')


def _local(stamp: str | None) -> str:
    """The Worker writes UTC times ending in Z; show them in this Mac's time. Older Mac lines are already local."""
    if not stamp:
        return "not yet"
    try:
        when = dt.datetime.fromisoformat(stamp)
    except ValueError:
        return stamp
    if when.tzinfo is not None:
        when = when.astimezone().replace(tzinfo=None)
    return when.strftime("%Y-%m-%d %H:%M")


def _cloud_note(info: dict | None) -> str:
    if not info:
        return ""
    note = (f'<p class="hint">Runs in the cloud around the clock, so this Mac can be off. Last check {e(_local(info.get("last_tick")))}.'
            "</p>")
    if info.get("last_error"):
        note += f'<p class="notice">The cloud fund keeps retrying after an error: {e(info["last_error"])}</p>'
    return note


def page(ctx: dict) -> str:
    head = ('<div class="block-head"><h2>Paper fund</h2><span class="hint">The Picks, bought and sold for you on an Alpaca '
            '<b>practice account with fake money</b>. No real money is ever used.</span></div>')
    if not ctx["on"]:
        return f"""<section class="block">{head}<p class="prose">Paper trading is off. To turn it on, make a free Alpaca account,
open its <b>Paper</b> dashboard, generate API keys and put them in <code>config/local.env</code>:</p>
<pre>ALPACA_PAPER_KEY=PK...
ALPACA_PAPER_SECRET=...
ALPACA_PAPER_BUDGET_ZAR=7000</pre><p class="hint">Market Skew only talks to Alpaca's paper server, so live keys would not work even by mistake.</p></section>"""
    tiles = ""
    acct, first = ctx.get("account"), ctx.get("start")
    if acct and first:
        rate = first["rate"]
        value = first["budget_usd"] + float(acct["equity"]) - first["equity"]
        since = round(value / first["budget_usd"] - 1, 4)  # no "-0.0%" from rounding dust
        voo = round(ctx["voo"] / first["voo"] - 1, 4) if first.get("voo") and ctx.get("voo") else None
        moved = float(acct["equity"]) - float(acct.get("last_equity") or acct["equity"])
        invested = float(acct.get("long_market_value") or 0)
        tiles = (_tile("Fund now", _rand(value, rate), f"${money(value)}; started with R{first['budget_zar']:,.0f} on {first['at']}")
                 + _tile("Since the start", pct(since), "the Picks, no fees", tone(since))
                 + _tile("VOO since the start", pct(voo), "the S&P 500 fund, for comparison", tone(voo))
                 + _tile("Last session", f"{'+' if moved >= 0 else '−'}{_rand(abs(moved), rate)}", f"invested ${money(invested)}, the rest waits as cash", tone(moved)))
        verdict = ""
        if voo is not None:
            ahead = since - voo
            word = "ahead of" if ahead > 0.0005 else "behind" if ahead < -0.0005 else "level with"
            verdict = (f'<p class="answer-a">So far the Picks are <b>{word}</b> just holding VOO ({pct(ahead)}). A week or a month is '
                       'mostly luck: judge it after a few months.</p>')
        tiles = f'<section class="tiles">{tiles}</section>{verdict}'
    elif acct:
        tiles = '<p class="hint">The fund starts at the next update (it needs the rand rate to turn the budget into dollars).</p>'
    error = f'<p class="notice">{e(ctx["error"])}</p>' if ctx.get("error") else ""
    error += _cloud_note(ctx.get("cloud"))
    plans = {t["symbol"]: t for t in ctx["trades"] if t["state"] in ("waiting", "filled", "selling")}
    log = "".join(f'<li><span class="muted">{e(_local(at))}</span> {e(line)}</li>' for at, line in ctx["log"])
    return f"""<section class="block">{head}{error}{tiles}
<h3 class="plan-sub">Holding now</h3>{_positions(ctx.get("positions") or [], plans)}
<h3 class="plan-sub">Every trade</h3>{_trades(ctx["trades"])}
<h3 class="plan-sub">What it did</h3><ul class="read">{log or '<li class="muted">Nothing yet.</li>'}</ul>
<details class="explain"><summary>How it trades</summary><p class="prose">The fund is R{broker.budget_zar():,.0f}, turned into dollars on
the first day. After each nightly update, every new pick gets {broker.pick_share():.0%} of the fund in fractional shares, paying at most
{broker.LIMIT_ABOVE:.0%} above the closing price; a buy that does not fill the next day expires. A held pick is sold at the next open once
it reaches its target, falls to its stop, or its 28 days are up, and a stop-loss order sits on it during each session so a fall is caught
the same day. Alpaca paper trading charges no fees, so these returns are before EasyEquities' fees and the rand conversion. Not financial
advice.</p></details></section>"""
