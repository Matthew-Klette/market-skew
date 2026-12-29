"""The first screen: one amount box and, under it, where that money goes. The server draws the lines (POST /split) so the
page and the saved plan always come from the same rules (monthly.split)."""
import datetime as dt

from .. import allocation, money_rules
from .fmt import DOLLAR_RATE, e, in_dollars, rand, zar

ABOUT = {"STX500": "The 500 biggest US companies, bought in rand.", "VOO": "The 500 biggest US companies.",
         "QQQ": "The 100 biggest Nasdaq companies, mostly tech.", "SCHD": "About 100 US companies that pay steady dividends.",
         "VXUS": "Every stock market outside the US.", "BND": "US investment-grade bonds. Steadier than stocks.",
         "VGT": "US information technology companies.", "VYM": "US companies with above-average dividends.",
         "JEPI": "S&P 500 stocks plus options income.", "VWO": "Emerging-market stocks: China, India, Brazil and more.",
         "VNQ": "US real estate investment trusts (REITs).", "IAU": "Physical gold, held in vaults."}
LEAN = {"add": "Options traders lean towards a bounce, so it gets a bigger share.", "hold": "Options readings are weak, so it gets a smaller share."}
ACCOUNTS = {"tfsa": "TFSA", "usd": "USD account"}


def _tfsa_reason(why: str) -> str:
    return {"month": f"Tax-free. {zar(money_rules.TFSA_MONTH)} is a twelfth of the {zar(money_rules.TFSA_YEAR)} yearly limit.",
            "room": "Tax-free. This uses the TFSA room you have left.", "cap": "Tax-free, up to the monthly TFSA amount you set.",
            "fits": "Tax-free, and all of it fits."}[why]


def _reason(x: dict, r: dict) -> str:
    if not x.get("done") and any(y.get("done") and y["symbol"] == x["symbol"] and y["account"] == x["account"] for y in r["lines"]):
        return "On top of what you've already put in."
    if x["account"] == "tfsa":
        return _tfsa_reason(r["tfsa_why"])
    if x["kind"] == "stock":
        if x.get("in_picks") is False:
            return "It was a top pick when you started ticking this month. The latest scan no longer has it."
        return "Single stock: one of the top two Picks from the latest scan."
    funds = {y["symbol"] for y in r["lines"] if y["account"] == "usd" and y["kind"] == "fund"}
    if len(funds) < len(allocation.FUND_ORDER):
        return f"{ABOUT[x['symbol']]} Kept to {'one fund' if len(funds) == 1 else 'two funds'} so no piece is under {zar(allocation.MIN_LINE)}."
    sizes = [y["rand"] for y in r["lines"] if y["account"] == "usd" and y["kind"] == "fund"]
    lean = LEAN.get(x.get("timing"), "") if max(sizes) - min(sizes) > 1 else ""  # equal pieces: nothing got a bigger share
    return f"{ABOUT[x['symbol']]} {lean}".strip()


def _line(x: dict, r: dict) -> str:
    link = ' <a href="/picks">See its prices</a>' if x["kind"] == "stock" and x.get("in_picks") is not False else ""
    done, where = x.get("done"), ACCOUNTS[x["account"]]
    tick = (f'<label class="buy-tick"><input type="checkbox" data-bought data-account="{x["account"]}" data-symbol="{e(x["symbol"])}" '
            f'data-rand="{x["rand"]}" aria-label="{rand(x["rand"])} is in {e(x["name"])}, {where}"{" checked" if done else ""}></label>')
    return (f'<li class="buy{" is-in" if done else ""}">{tick}<span class="buy-rand">{rand(x["rand"])}</span><div><b>{e(x["name"])}</b> <span class="muted">{e(x["symbol"])}</span>'
            f'<p class="buy-why">{e(_reason(x, r))}{link}</p></div><span class="buy-where">{where}{f"<br>Put in {short_day(done)}" if done else ""}</span></li>')


def _so_far(r: dict) -> str:
    """How much is in and how much is left, once something is ticked."""
    done = r.get("done")
    if not done:
        return ""
    if r.get("floored"):
        return f"<b>You've already ticked off {rand(done)}</b>, so this month can't go lower. Untick one to change that. "
    return f"<b>All {rand(done)} is in.</b> " if done == r["total"] else f"<b>{rand(done)} is in, {rand(r['total'] - done)} to go.</b> "


def result(r: dict) -> str:
    """The lines for one split, each with a box to tick once the money is in, then one line with the total and the fees."""
    if not r["lines"]:
        return f'<p class="home-say">Nothing to split at {rand(0)}.</p>'
    full = '<p class="hint">There is no TFSA room left, so all of it goes to the USD account.</p>' if r["tfsa_why"] == "full" and not r["tfsa"] else ""
    fee = sum(x["fee"] for x in r["lines"])
    return (f'<ul class="buys">{"".join(_line(x, r) for x in r["lines"])}</ul>{full}'
            f'<p class="hint" data-bought-note role="status">Tick each one once your money is in.</p>'
            f'<p class="home-total">{_so_far(r)}Adds up to <b>{rand(r["total"])}</b>, with about {rand(fee)} of it going to fees.</p>')


def say(text: str) -> str:
    return f'<p class="home-say">{e(text)}</p>'


def stock_note(r: dict, picks: list[dict], stocks: bool) -> str:
    """Why ticking single stocks changed nothing, when it didn't."""
    if not stocks or not r["usd"] or any(x["kind"] == "stock" for x in r["lines"]):
        return ""
    return "The dollar part is too small for single stocks this month." if picks else "No stock passed the checks in the latest scan."


def _alert(hits: list[dict] | None) -> str:
    if not hits:
        return ""
    return f'<p class="home-alert"><a href="/picks">BUY NOW is showing for {e(", ".join(h["symbol"] for h in hits))}. See why</a></p>'


def _day(iso: str) -> str:
    day = dt.date.fromisoformat(iso)
    return f"{day.day} {day:%B}"


def short_day(iso: str) -> str:
    try:
        day = dt.date.fromisoformat(iso)
    except ValueError:
        return "earlier"
    return f"{day.day} {day:%b}"


def _strategy_select(current: str) -> str:
    opts = "".join(f'<option value="{e(k)}"{" selected" if k == current else ""}>{e(s["label"])}: {e(s["desc"])}</option>'
                   for k, s in allocation.STRATEGIES.items())
    return f'<label class="home-strat">Strategy<select data-home-strategy>{opts}</select></label>'


def _box(value: float | None) -> tuple[str, str]:
    """What an amount box shows, and the exact rand behind it, so switching currency never changes a saved amount."""
    return ("", "") if value is None else (f"{value / (DOLLAR_RATE.get() or 1):,.0f}", f"{value:.10g}")


def _rate_line() -> str:
    return f" Dollars are worked out at R{DOLLAR_RATE.get():,.2f} each; you still pay in rand." if in_dollars() else ""


def page(split: dict | None, carried: bool, stocks: bool, tfsa_max: float | None, room: int, used: float, date: str | None,
         note: str = "", buy_now: list[dict] | None = None, strategy: str = "signal") -> str:
    value, exact = _box(split["total"] if split else None)
    sign, rate = ("$", DOLLAR_RATE.get()) if in_dollars() else ("R", 1)
    hint = "Same as last time. Type over it to change it." if carried else ""
    body = result(split) if split else say("Type an amount and the split shows here.")
    source = f"Uses prices to the {_day(date)} close." if date else "No market scan yet, so the funds share evenly."
    cap, cap_exact = _box(tfsa_max)
    return f"""{_alert(buy_now)}<section class="home" data-home data-currency="{'usd' if in_dollars() else 'zar'}">
<label class="home-q" for="home-amount">How much this month?</label>
<div class="home-box"><span aria-hidden="true">{sign}</span><input id="home-amount" data-home-amount type="text" inputmode="decimal" autocomplete="off" spellcheck="false" maxlength="20" placeholder="0" value="{e(value)}" data-exact="{exact}" aria-describedby="home-hint"></div>
<p class="hint home-hint" id="home-hint" data-home-hint>{e(hint)}</p>
<div data-home-result aria-live="polite">{body}</div>
<details class="explain home-options"><summary>Change how it's split</summary>
{_strategy_select(strategy)}
<label class="home-check"><input type="checkbox" data-home-stocks{" checked" if stocks else ""}> <span>Include single stocks <span class="muted">(up to {allocation.STOCK_CAP * 100:.0f}% of the dollar part)</span></span></label>
<p class="hint" data-home-note>{e(note)}</p>
<label class="amount">Most into the TFSA each month <span class="amount-box">{sign} <input type="text" inputmode="decimal" autocomplete="off" maxlength="20" data-home-tfsa placeholder="{money_rules.TFSA_MONTH / rate:,.0f}" value="{cap}" data-exact="{cap_exact}"></span></label>
<p class="hint">{rand(room)} of TFSA room left, going by the {rand(used)} you've recorded for this tax year. Ticking a pick doesn't change that figure. <a href="/money">Update it</a></p></details>
<p class="hint home-foot">{e(source)}{_rate_line()} Research, not advice: nothing is bought for you.</p></section>"""
