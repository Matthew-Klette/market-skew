"""What has been ticked off this month ("my money is in"). Pure: no network, no disk.

The split follows the latest scan, so it can change from day to day. The first tick of a month therefore keeps the whole list
as it was on screen (a "plan", saved per month), and:
  - the same amount and options show that kept list, ticks and all;
  - a different amount or option leaves what was ticked alone and splits only the rest (_rest below);
  - unticking the last one drops the plan, so the list follows the scan again.
A symbol can be on the list twice: ticked, and once more for money on top of it. Ticking that one too joins them.
"""
from . import allocation, costs, monthly

KEEP = ("account", "symbol", "name", "kind", "rand", "timing", "done")
ACCOUNTS = ("tfsa", "usd")
FUNDS = {s for chosen in allocation.STRATEGIES.values() for s in chosen["funds"]}  # every strategy's, or its ticks would not stick
WHYS = ("full", "month", "cap", "room", "fits")


def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _known(x: dict) -> bool:
    """A fund the app buys in that account, or a single stock in the USD account."""
    if x.get("account") == "tfsa":
        return x.get("kind") == "fund" and x["symbol"] == monthly.TFSA_SYMBOL
    return x.get("account") == "usd" and (x.get("kind") == "stock" or x.get("kind") == "fund" and x["symbol"] in FUNDS)


def _good_line(x) -> bool:
    return (isinstance(x, dict) and _whole(x.get("rand"))
            and all(isinstance(x.get(k), str) and x[k] for k in ("symbol", "name")) and _known(x)
            and (x.get("done") is None or isinstance(x["done"], str)))


def read(saved: dict, month: str) -> dict | None:
    """That month's plan from the settings; None when nothing is ticked or the entry makes no sense."""
    months = saved.get("bought")
    plan = months.get(month) if isinstance(months, dict) else None
    lines = plan.get("lines") if isinstance(plan, dict) else None
    if not isinstance(lines, list) or not all(_good_line(x) for x in lines) or not any(x.get("done") for x in lines):
        return None
    if plan.get("total") != sum(x["rand"] for x in lines) or not isinstance(plan.get("options"), dict) or plan.get("tfsa_why") not in WHYS:
        return None
    return plan


def _key(x: dict) -> tuple[str, str]:
    return x["account"], x["symbol"]


def _sum(lines: list[dict]) -> int:
    return sum(x["rand"] for x in lines)


def _scaled(lines: list[dict], total: int) -> list[dict]:
    rands = allocation._largest_remainder([x["rand"] / _sum(lines) for x in lines], total)
    return [{**x, "rand": r} for x, r in zip(lines, rands)]


def _tfsa_more(done: list[dict], fresh: dict, rest: int) -> int:
    """What still goes into the TFSA: the fresh split's part minus what is already in, with no crumbs on either side."""
    small = allocation.MIN_LINE
    more = min(max(fresh["tfsa"] - _sum([x for x in done if x["account"] == "tfsa"]), 0), rest)
    if 0 < rest - more < small:
        more = rest - small
    return more if more >= small else 0


def _stocks_left(done: list[dict], fresh: dict, usd_total: int) -> list[dict]:
    """Fresh single stocks that still fit: two a month and 30% of the dollar part, counting the ones already bought."""
    mine = [x for x in done if x["kind"] == "stock"]
    room, names = int(allocation.STOCK_CAP * usd_total) - _sum(mine), {x["symbol"] for x in mine}
    out = []
    for x in fresh["lines"]:
        if x["kind"] == "stock" and x["symbol"] not in names and len(mine) + len(out) < allocation.PER_MONTH and x["rand"] <= room:
            out.append(x)
            room -= x["rand"]
    return out


def _rest(done: list[dict], fresh: dict, rest: int, resplit) -> list[dict]:
    """Lines for the money not ticked yet. The funds still to buy share it in the fresh split's proportions; when that leaves a
    piece under MIN_LINE (or nothing is left to buy) it is split from scratch, which can add to something already ticked."""
    more = _tfsa_more(done, fresh, rest)
    tfsa = [{**x, "rand": more} for x in fresh["lines"] if x["account"] == "tfsa"] if more else []
    usd = rest - more
    if not usd:
        return tfsa
    bought = {_key(x) for x in done}
    funds = [x for x in fresh["lines"] if x["account"] == "usd" and x["kind"] == "fund" and _key(x) not in bought]
    stocks = _stocks_left(done, fresh, usd + _sum([x for x in done if x["account"] == "usd"]))
    for picked in (stocks, []):
        left = usd - _sum(picked)
        if funds and left > 0:
            shared = _scaled(funds, left)
            if min(x["rand"] for x in shared) >= allocation.MIN_LINE:
                return tfsa + shared + picked
    return tfsa + [{**x, "account": "usd"} for x in resplit(usd)]


def _ordered(lines: list[dict]) -> list[dict]:
    return sorted(lines, key=lambda x: (x["account"] != "tfsa", x["kind"] == "stock", -x["rand"], not x.get("done")))


def apply(plan: dict | None, fresh: dict, options: dict, resplit) -> dict:
    """The split to show: `fresh` (monthly.split) when nothing is ticked, else the plan. Adds "done", the rand ticked off, and
    "floored" when the amount asked for is less than that (the total then stays at what is already in)."""
    if not plan:
        return {**fresh, "done": 0, "floored": False}
    ticked = [x for x in plan["lines"] if x.get("done")]
    into = _sum(ticked)
    tfsa_in = _sum([x for x in ticked if x["account"] == "tfsa"])
    tfsa_open = _sum([x for x in plan["lines"] if x["account"] == "tfsa"]) - tfsa_in
    fits = not tfsa_open or tfsa_in + tfsa_open <= fresh["tfsa"]  # the TFSA room can shrink after the first tick
    if fresh["total"] == plan["total"] and options == plan["options"] and fits:
        lines, why = plan["lines"], plan.get("tfsa_why")
    else:
        rest = max(fresh["total"] - into, 0)
        lines = _ordered(ticked + (_rest(ticked, fresh, rest, resplit) if rest else []))
        why = plan.get("tfsa_why") if any(x["account"] == "tfsa" for x in ticked) else fresh["tfsa_why"]
    tfsa = _sum([x for x in lines if x["account"] == "tfsa"])
    return {**fresh, "total": _sum(lines), "tfsa": tfsa, "usd": _sum(lines) - tfsa, "tfsa_why": why, "lines": lines, "done": into,
            "floored": fresh["total"] < into}


def priced(lines: list[dict], signals: dict, picks: list[dict], rate: float | None) -> list[dict]:
    """Saved lines hold only what was bought, so the costs, dollars and reasons the pages show are worked out here."""
    by_symbol = {p["symbol"]: p for p in picks}
    out = []
    for x in lines:
        cost = (costs.tfsa_line if x["account"] == "tfsa" else costs.usd_line)(x["rand"])
        pick = by_symbol.get(x["symbol"])
        if x["kind"] == "fund":
            reason = allocation._fund_reason(signals.get(x["symbol"]))
        else:
            reason = allocation._stock_reason(pick) if pick else "A pick from earlier this month. The latest scan no longer has it."
        out.append({**x, "fee": cost["fee"], "invested": cost["invested"], "reason": reason, "in_picks": pick is not None,
                    "dollars": x["rand"] / rate if rate and x["account"] == "usd" else None})
    return out


def _joined(lines: list[dict]) -> list[dict]:
    """Two lines of the same symbol in the same state (both ticked, or both not) become one."""
    out: dict = {}
    for x in lines:
        key = (*_key(x), bool(x["done"]))
        old = out.get(key)
        out[key] = {**old, "rand": old["rand"] + x["rand"], "done": max(old["done"], x["done"]) if x["done"] else None} if old else x
    return list(out.values())


def mark(shown: dict, options: dict, account: str, symbol: str, rand: int, done: str | None) -> tuple[bool, dict | None]:
    """Tick (`done` is the date) or untick one line of the split on screen. Returns (found, plan): not found means the line is no
    longer there for that amount; the plan is None once nothing is ticked."""
    at = next((i for i, x in enumerate(shown["lines"])
               if _key(x) == (account, symbol) and x["rand"] == rand and bool(x.get("done")) != bool(done)), None)
    if at is None:
        return False, None
    lines = _joined([{**{k: x.get(k) for k in KEEP}, "done": done if i == at else x.get("done")} for i, x in enumerate(shown["lines"])])
    if not any(x["done"] for x in lines):
        return True, None
    return True, {"total": _sum(lines), "options": dict(options), "tfsa_why": shown["tfsa_why"], "lines": lines}
