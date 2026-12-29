"""The monthly plan on the Picks page in detail: a TFSA block and a USD block, in rand, with dollars and costs. The amount is
typed on the first screen (home_view); these tables only show it."""
import datetime as dt

from .. import allocation, costs
from .fmt import day, e, in_dollars, rand

DEFAULT_AMOUNTS = {"tfsa": 0.0, "usd": 0.0}   # nothing is assumed: a fresh install asks on the first screen


def dollars(value: float, rate: float | None) -> str:
    return f"${value / rate:,.0f}" if rate else "–"


def usd_lines(report: dict, amount: float, rate: float | None) -> list[dict]:
    """The recommendation: the USD amount split by the funds' signals, with the stock slice going to the Picks."""
    if report.get("plan_lines") is not None:  # something is ticked off, so this month's list is kept as it was
        return report["plan_lines"]
    picks = (report.get("swing") or []) if report.get("plan_stocks", True) else []
    return allocation.allocate_whole(amount, report.get("funds") or {}, picks, rate, tilt=report.get("drift_tilt"))


def _dollar_cell(value: float, rate: float | None) -> str:
    """The extra dollar column, left out when the whole page is in dollars already."""
    return "" if in_dollars() else f"<td>{dollars(value, rate)}</td>"


def usd_body(lines: list[dict], rate: float | None) -> str:
    """The rows of the USD table (lines plus a total)."""
    rows = "".join(
        f'<tr><td class="line-name"><b>{e(x["symbol"])}</b> <span class="muted">{e(x["name"])}</span>'
        f'<div class="line-why">{e(x["reason"])}</div></td><td>{rand(x["rand"])}</td>{_dollar_cell(x["rand"], rate)}'
        f'<td>{rand(x["fee"])}</td><td>{rand(x["invested"])}</td></tr>' for x in lines)
    total, fee, net = sum(x["rand"] for x in lines), sum(x["fee"] for x in lines), sum(x["invested"] for x in lines)
    return (rows + f'<tr class="total"><td><b>Total</b></td><td>{rand(total)}</td>{_dollar_cell(total, rate)}'
            f'<td>{rand(fee)}</td><td>{rand(net)}</td></tr>')


def _row(label: str, note: str, weight: float, amount: float, fee_pct: float, rate: float | None, show_usd: bool) -> str:
    gross = amount * weight
    fee = gross * fee_pct
    usd = f'<td data-cell="usd">{dollars(gross, rate)}</td>' if show_usd else ""
    return (f'<tr data-w="{weight:.6f}"><td><b>{e(label)}</b> <span class="muted">{e(note)}</span></td>'
            f'<td data-cell="rand">{rand(gross)}</td>{usd}<td data-cell="fee">{rand(fee)}</td>'
            f'<td data-cell="net">{rand(gross - fee)}</td></tr>')


def _total(amount: float, line: dict, rate: float | None, show_usd: bool) -> str:
    usd = f'<td data-cell="usd">{dollars(amount, rate)}</td>' if show_usd else ""
    return (f'<tr class="total" data-w="1"><td><b>Total</b></td><td data-cell="rand">{rand(amount)}</td>{usd}'
            f'<td data-cell="fee">{rand(line["fee"])}</td><td data-cell="net">{rand(line["invested"])}</td></tr>')


def _head(show_usd: bool) -> str:
    usd = "<th>In dollars, before costs</th>" if show_usd else ""
    return f"<thead><tr><th>Line</th><th>Put in</th>{usd}<th>Costs</th><th>Invested after costs</th></tr></thead>"


def _cost_note(line_kind: str) -> str:
    if line_kind == "tfsa":
        return "Costs: JSE ETF buys are about 0.25% (VAT on rand trades is unverified, so treat it as about)."
    return (f"Costs: rand to dollars is about {costs.RATES['fx_convert'] * 100:.1f}% (about 0.5% transfer plus about 0.7% rate margin), "
            f"then about {costs.RATES['usd_buy'] * 100:.2f}% a buy (0.25% brokerage + 0.31% clearing, plus 15% VAT).")


def _fund_names(strategy: str | None) -> str:
    chosen = allocation.STRATEGIES.get(strategy) or allocation.STRATEGIES[allocation.DEFAULT_STRATEGY]
    *first, last = chosen["funds"]
    share = f"about {(1 - allocation.STOCK_CAP) / len(chosen['funds']) * 100:.0f}%" if allocation.FLOOR * len(chosen["funds"]) + allocation.STOCK_CAP > 1 else f"at least {allocation.FLOOR * 100:.0f}%"
    return f"You picked {e(chosen['label'])}, so {', '.join(first)} and {last} each get {share}{" when there are Picks to buy" if "about" in share else ""}."


def plan(amounts: dict, report: dict, rate: float | None, jse: dict) -> str:
    tfsa_amt, usd_amt = float(amounts["tfsa"]), float(amounts["usd"])
    tfsa, usd = costs.tfsa_line(tfsa_amt), costs.usd_line(usd_amt)
    quote = jse.get("STX500") or {}
    price = quote.get("price")
    old = f", as of {quote['date']}" if price and quote.get("date") not in (None, dt.date.today().isoformat()) else ""
    price_txt = f"about R{price:,.2f} a unit{old}" if price else "price at next scan"
    lines = usd_lines(report, usd_amt, rate)
    tfsa_rows = _row("STX500", f"Satrix S&P 500 on the JSE, {price_txt}", 1.0, tfsa_amt, tfsa["fee_pct"], rate, False)
    when = report.get("rate_date")
    stale = when and when != dt.date.today().isoformat()
    if not rate:
        rate_txt = "The rand rate comes at the next scan, so dollar amounts are hidden until then."
    elif stale:
        rate_txt = f"At the last known rate of R{rate:,.2f} to the dollar (ECB, via Frankfurter, {e(day(when))})."
    else:
        rate_txt = f"At today's rate of R{rate:,.2f} to the dollar (ECB, via Frankfurter)."
    return f"""<section class="block plan">
<div class="block-head"><h2>Your plan this month</h2><span class="hint">The same split as the first screen. <a href="/">Change the amount</a></span></div>
<h3 class="plan-sub">TFSA <span class="muted">rand account</span></h3>
<div class="table-wrap"><table class="data split" data-block="tfsa">{_head(False)}<tbody>{tfsa_rows}{_total(tfsa_amt, tfsa, rate, False)}</tbody></table></div>
<p class="hint">{_cost_note("tfsa")}</p>
<h3 class="plan-sub">USD account <span class="muted">paid in rand, converted to dollars</span></h3>
<div class="table-wrap"><table class="data split" data-block="usd">{_head(not in_dollars())}<tbody>{usd_body(lines, rate)}</tbody></table></div>
<p class="hint">{rate_txt} {_cost_note("usd")}</p>
<p class="hint">EasyEquities Thrive also charges R{costs.THRIVE_MONTHLY_FEE} a month, whatever you buy.</p>
{f'<p class="prose drift-note"><b>{e(report["drift_note"])}</b> <a href="/money">See your split</a></p>' if report.get("drift_note") else ""}
<p class="prose"><b>How the USD money is split:</b> {_fund_names(report.get("strategy"))} {"With no Picks in the split, what's left" if "about" in _fund_names(report.get("strategy")) else "What's left above that"} leans towards
the funds whose options signal says it's a good time to add. Single stocks (your Picks, top two)
get 30%, and that money goes back to the funds when nothing qualifies or single stocks are switched off. No line is under R{allocation.MIN_LINE}: smaller pieces
join a bigger one. VOOG gets nothing new. Put money in every month,
whatever the market does; that matters more than timing.</p></section>"""
