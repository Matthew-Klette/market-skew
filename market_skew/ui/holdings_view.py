"""My holdings: two-panel display (Core vs Active), the editor, and the drift / cash-flow rebalance block."""
import datetime as dt

from .. import categories, rebalance
from .fmt import e, rand, ticker_link

PROMPT = "Add how many units you own to see your split."
CAT_OPTIONS = "".join(f'<option value="{e(c)}">{e(c)}</option>' for c in categories.ALL)


def _num(value) -> str:
    return "" if value is None else f"{value:g}"


def _dollar(value) -> str:
    if value is None:
        return "–"
    return f"${value:,.2f}" if value < 1000 else f"${value:,.0f}"


def _days_left(h: dict) -> str:
    until = h.get("until")
    if not until:
        return "–"
    try:
        end = dt.date.fromisoformat(until)
    except ValueError:
        return "–"
    left = (end - dt.date.today()).days
    if left < 0:
        return '<span class="down">expired</span>'
    if left == 0:
        return '<span class="down">today</span>'
    return f"{left}d"


def _input(name: str, value, label: str, step: str = "any", extra: str = "") -> str:
    return (f'<input type="number" min="0" step="{step}" inputmode="decimal" data-f="{name}" value="{_num(value)}" '
            f'aria-label="{e(label)}"{extra}>')


# --- Two-panel display (read-only) ---

def _group_by_category(rows: list[dict]) -> list[tuple[str, list[dict]]]:
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault(r["_cat"], []).append(r)
    return sorted(groups.items())


def _core_row(r: dict) -> str:
    units = f'{r.get("units"):g}' if r.get("units") is not None else "–"
    val = rand(r["_value"]) if r["_value"] else "–"
    return f'<tr><td>{ticker_link(r["symbol"])}</td><td>{units}</td><td class="value">{val}</td></tr>'


_CORE_HEAD = "<thead><tr><th>Ticker</th><th>Units</th><th>Value</th></tr></thead>"


def _core_group(cat: str, items: list[dict], first: bool = False) -> str:
    rows = "".join(_core_row(r) for r in items)
    return f'<div class="panel-group"><div class="panel-cat">{e(cat)}</div><table class="data compact core">{_CORE_HEAD if first else ""}<tbody>{rows}</tbody></table></div>'


def _active_row(r: dict) -> str:
    entry = _dollar(r.get("avg_price"))
    stop = f'<span class="down">{_dollar(r.get("stop"))}</span>' if r.get("stop") else "–"
    target = f'<span class="up">{_dollar(r.get("target"))}</span>' if r.get("target") else "–"
    days = _days_left(r)
    val = rand(r["_value"]) if r["_value"] else "–"
    return f'<tr><td>{ticker_link(r["symbol"])}</td><td class="value">{entry}</td><td class="value">{stop}</td><td class="value">{target}</td><td class="value">{days}</td><td class="value">{val}</td></tr>'


def _active_group(cat: str, items: list[dict]) -> str:
    rows = "".join(_active_row(r) for r in items)
    return (f'<div class="panel-group"><div class="panel-cat">{e(cat)}</div>'
            f'<table class="data compact"><thead><tr><th>Ticker</th><th>Entry</th><th>Stop</th><th>Target</th><th>Left</th><th>Value</th></tr></thead>'
            f'<tbody>{rows}</tbody></table></div>')


def panels(holdings: list[dict], vals: list[dict], sectors: dict | None = None) -> str:
    """Two-panel read-only display: Core (ETFs, hold forever) and Active (swing trades with targets)."""
    if not holdings:
        return ""
    by = {(v["symbol"], v["account"]): v["rand"] for v in vals}
    core, active = [], []
    for h in holdings:
        k = categories.kind_of(h)
        cat = categories.category_of(h, (sectors or {}).get(h["symbol"]))
        value = by.get((h["symbol"], h["account"]))
        row = {**h, "_kind": k, "_cat": cat, "_value": value}
        (core if k == "core" else active).append(row)
    parts = []
    if core:
        groups = _group_by_category(core)
        total = sum(r["_value"] or 0 for r in core)
        body = "".join(_core_group(cat, items, i == 0) for i, (cat, items) in enumerate(groups))
        parts.append(f'<div class="panel"><div class="panel-head"><h3>Core holdings</h3>'
                     f'<span class="hint">Hold. No sell targets.</span></div>{body}'
                     f'<div class="panel-total">{rand(total)}</div></div>')
    if active:
        groups = _group_by_category(active)
        total = sum(r["_value"] or 0 for r in active)
        body = "".join(_active_group(cat, items) for cat, items in groups)
        has_plan = any(r.get("stop") or r.get("target") for r in active)
        hint = "Set limit orders and walk away." if has_plan else "Add stop and target prices in the editor below."
        parts.append(f'<div class="panel"><div class="panel-head"><h3>Active positions</h3>'
                     f'<span class="hint">{hint}</span></div>{body}'
                     f'<div class="panel-total">{rand(total)}</div></div>')
    if not parts:
        return ""
    old = [e(v["symbol"]) for v in vals if v.get("at_cost") and v.get("rand")]
    note = (f'<p class="hint">{", ".join(old)}: no price in the last scan, so counted at the price you paid.</p>' if old else "")
    return f'<div class="panels">{"".join(parts)}</div>{note}'


# --- Editor ---

def _cat_select(current: str) -> str:
    opts = "".join(
        f'<option value="{e(c)}"{" selected" if c == current else ""}>{e(c)}</option>'
        for c in categories.ALL
    )
    blank = f'<option value=""{"" if current else " selected"}>Automatic</option>'
    if current and current not in categories.ALL:
        blank += f'<option value="{e(current)}" selected>{e(current)}</option>'
    return f'<select data-f="category" aria-label="Category">{blank}{opts}</select>'


def holding_row(h: dict, value: float | None = None) -> str:
    sym, acct = e(h.get("symbol", "")), h.get("account", "usd")
    cat = h.get("category", "")
    acct_options = "".join(f'<option value="{k}"{" selected" if acct == k else ""}>{n}</option>' for k, n in (("usd", "USD account"), ("tfsa", "TFSA")))
    return (f'<tr data-holding data-kind="{e(h.get("kind", ""))}">'
            f'<td data-label="Ticker"><input type="text" data-f="symbol" value="{sym}" maxlength="7" size="7" autocapitalize="characters" aria-label="Ticker"></td>'
            f'<td data-label="Account"><select data-f="account" aria-label="Account">{acct_options}</select></td>'
            f'<td data-label="Category">{_cat_select(cat)}</td>'
            f'<td data-label="Units">{_input("units", h.get("units"), "Units owned")}</td>'
            f'<td data-label="Avg price">{_input("avg_price", h.get("avg_price"), "Average buy price")}</td>'
            f'<td data-label="Last buy">{_input("last_buy", h.get("last_buy"), "Last buy price")}</td>'
            f'<td data-label="Stop">{_input("stop", h.get("stop"), "Stop price")}</td>'
            f'<td data-label="Target">{_input("target", h.get("target"), "Target price")}</td>'
            f'<td data-label="Until"><input type="date" data-f="until" value="{e(h.get("until", ""))}" aria-label="Hold until"></td>'
            f'<td data-label="New money"><input type="checkbox" data-f="new_money" aria-label="Add new money"{"" if h.get("new_money") is False else " checked"}></td>'
            f'<td class="value" data-label="Value">{rand(value) if value else "–"}</td>'
            f'<td><button type="button" class="quiet small" data-remove-row aria-label="Remove {sym}">Remove</button></td></tr>')


def editor(holdings: list[dict], vals: list[dict]) -> str:
    by = {(v["symbol"], v["account"]): v["rand"] for v in vals}
    rows = "".join(holding_row(h, by.get((h["symbol"], h["account"]))) for h in holdings)
    blank = holding_row({"symbol": "", "account": "usd"})
    missing = f'<p class="notice" role="note">{PROMPT}</p>' if any(h.get("units") is None for h in holdings) else ""
    return f"""<section class="block" data-holdings><div class="block-head"><h2>Edit holdings</h2><span class="hint">Prices are the last saved ones, in rand. Average and last buy prices are in the holding's own currency (dollars for USD, rand for TFSA). Stop, target and until are for active (swing) positions only.</span></div>
{missing}<div class="table-wrap"><table class="data holdings-edit stack"><thead><tr><th>Ticker</th><th>Account</th><th>Category</th><th>Units</th><th>Avg price</th>
<th>Last buy</th><th>Stop</th><th>Target</th><th>Until</th><th>New money</th><th>Value</th><th></th></tr></thead><tbody data-rows>{rows}</tbody></table></div>
<template data-row-template>{blank}</template>
<p class="actions"><button type="button" class="quiet" data-add-row>Add row</button> <button type="button" data-save-holdings>Save holdings</button> <span class="hint" data-holdings-status></span></p></section>"""


# --- Balance meters (unchanged) ---

def meter_pair(row: dict) -> str:
    s = row["sleeve"]
    word = "at least" if row["kind"] == "min" else "no more than"
    state = {"under": "Under target", "over": "Over target", "ok": "Within target"}[row["state"]]
    gap = f'{row["drift"] * 100:+.0f}pp'
    return (f'<div class="meter" data-status="{"ok" if row["state"] == "ok" else "high" if row["state"] == "over" else "low"}">'
            f'<div class="meter-head"><b>{e(rebalance.SLEEVE_NAMES[s])}</b><span class="muted">{row["actual"] * 100:.0f}% now, {word} {row["target"] * 100:.0f}%</span></div>'
            f'<div class="meter-track" role="img" aria-label="{e(rebalance.SLEEVE_NAMES[s])}: {row["actual"] * 100:.0f} percent, target {row["target"] * 100:.0f} percent">'
            f'<span class="meter-fill" style="width:{min(row["actual"], 1) * 100:.1f}%"></span><span class="meter-mark" style="left:{row["target"] * 100:.1f}%"></span></div>'
            f'<div class="meter-note">{state} ({gap}) · {e(rebalance.SLEEVE_FUNDS[s])}</div></div>')


def _target_fields(targets: dict) -> str:
    return "".join(f'<label class="money-field"><span>{e(rebalance.SLEEVE_NAMES[s])}</span><span class="amount-box"><input type="number" min="0" max="100" step="1" '
                   f'name="{s}" value="{targets[s] * 100:.0f}" aria-label="{e(rebalance.SLEEVE_NAMES[s])} target percent"> %</span></label>' for s in rebalance.SLEEVES)


def drift_block(ctx: dict) -> str:
    w, targets = ctx["weights"], ctx["targets"]
    form = (f'<form class="money-form" data-targets-form>{_target_fields(targets)}<button type="submit">Save targets</button> '
            f'<span class="hint" data-targets-status></span></form>'
            '<p class="hint">Broad ETFs are a floor, growth funds and single stocks are ceilings. The three should add up to 100%.</p>')
    if not w["weights"]:
        return (f'<section class="block"><div class="block-head"><h2>Drift and this month\'s money</h2><span class="hint">Your split against your targets.</span></div>'
                f'{form}<p class="prose">{PROMPT}</p></section>')
    bars = "".join(meter_pair(r) for r in ctx["drift"])
    sugg = "".join(f'<tr><td><b>{e(rebalance.SLEEVE_NAMES[x["sleeve"]])}</b><div class="line-why">{e(rebalance.SLEEVE_FUNDS[x["sleeve"]])}</div></td>'
                   f'<td>{rand(x["rand"])}</td></tr>' for x in ctx["suggestion"])
    note = f'<p class="prose">{e(ctx["note"])}</p>' if ctx.get("note") else ""
    return f"""<section class="block"><div class="block-head"><h2>Drift and this month's money</h2><span class="hint">Valued at about {rand(w["total"])} with the saved prices and rand rate.</span></div>
{form}<div class="meters">{bars}</div>{note}
<h3 class="plan-sub">If you put in {rand(ctx["cash"])} this month</h3>
<p class="hint">It goes to the most underweight sleeves first. Nothing is ever sold. This sits beside the plan on Picks and does not change its numbers, except a small lean towards the funds when a sleeve is over 5pp off.</p>
<div class="table-wrap"><table class="data split"><tbody>{sugg}</tbody></table></div></section>"""


ETF_NOTES = {"low": "Below the rule of thumb: more in single stocks than the rule suggests", "ok": "Inside the rule of thumb",
             "high": "Above the rule of thumb: more in ETFs than the rule suggests"}


def etf_block(share: dict | None) -> str:
    low, high = rebalance.ETF_RULE_LOW, rebalance.ETF_RULE_HIGH
    rule = f"A common rule of thumb is {low * 100:.0f} to {high * 100:.0f}% of what you hold in ETFs, the rest in single stocks."
    if not share:
        body = f'<p class="prose">{PROMPT}</p>'
    else:
        now = f"{share['share'] * 100:.0f}%"
        body = (f'<div class="meter" data-status="{share["status"]}"><div class="meter-head"><b>ETFs share of holdings</b><span class="muted">{now} of {rand(share["total"])}</span></div>'
                f'<div class="meter-track" role="img" aria-label="ETFs are {now} of holdings; rule of thumb {low * 100:.0f} to {high * 100:.0f} percent">'
                f'<span class="meter-fill" style="width:{min(share["share"], 1) * 100:.1f}%"></span>'
                f'<span class="meter-mark" style="left:{low * 100:.1f}%"></span><span class="meter-mark" style="left:{high * 100:.1f}%"></span></div>'
                f'<div class="meter-note">{e(ETF_NOTES[share["status"]])} · {low * 100:.0f} to {high * 100:.0f}%</div></div>')
    return (f'<section class="block"><div class="block-head"><h2>ETF share</h2><span class="hint">{e(rule)}</span></div>{body}'
            f'<p class="hint">Counted as ETFs: {e(", ".join(rebalance.ETFS))}. Everything else counts as a single stock. Not advice.</p></section>')


def balance(ctx: dict) -> str:
    return etf_block(rebalance.etf_share(ctx["values"])) + drift_block(ctx)
