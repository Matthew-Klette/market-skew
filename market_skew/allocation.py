"""Splits the monthly USD-account money (in rand) across funds and single stocks. Pure: no network, no disk.

Rules (SPEC story 3):
  - QQQ, SCHD and VOO always get at least 15% each of the amount.
  - Single stocks together get 30% of the amount when there are Picks (the top 2). With no Picks that money goes back to
    the funds.
  - Whatever is left above the floors is tilted between the three funds by signal weight: add 2, wait 1, hold 0.5.
    A fund with no reading counts as wait.
  - VOOG never gets new money.
  - allocate_whole: no line under R500 (MIN_LINE). Stock slices that small go back to the funds, then the smallest funds
    fold into the bigger ones, so a small month is one fund and not five crumbs. Ties keep the broadest fund (VOO).
Amounts are whole rand and add up to the input exactly (largest remainder).
"""
from . import costs, funds

FUND_ORDER = funds.NEW_MONEY
FUND_NAMES = funds.NAMES
FLOOR, STOCK_CAP, PER_MONTH = 0.15, 0.30, 2
MIN_LINE = 500  # rand; smaller pieces are folded into a bigger line
WEIGHTS = {"add": 2.0, "wait": 1.0, "hold": 0.5}


def _largest_remainder(shares: list[float], total: int) -> list[int]:
    raw = [s * total for s in shares]
    floors = [int(x) for x in raw]
    order = sorted(range(len(raw)), key=lambda i: raw[i] - floors[i], reverse=True)
    for i in order[:total - sum(floors)]:
        floors[i] += 1
    return floors


def _fund_reason(signal: dict | None) -> str:
    kind = (signal or {}).get("timing")
    if kind == "add":
        return f"Good time to add: {signal.get('why', '')}".strip()
    if kind == "wait":
        return "OK, but no rush: floor amount plus a standard share of the rest."
    if kind == "hold":
        return "Floor amount: you asked to keep adding to this. Options say don't add extra now."
    return "Floor amount: you asked to keep adding to this. No options reading yet."


def _stock_reason(p: dict) -> str:
    return (f"Pick: buy near ${p['entry']:,.2f}, stop ${p['stop']:,.2f}, target ${p['target']:,.2f}, "
            f"give it until {p['until']}.")


def _line(symbol: str, name: str, kind: str, rand: int, reason: str, rate: float | None) -> dict:
    cost = costs.usd_line(rand)
    return {"symbol": symbol, "name": name, "kind": kind, "rand": rand, "dollars": rand / rate if rate else None,
            "fee": cost["fee"], "invested": cost["invested"], "reason": reason}


def _fund_shares(fund_signals: dict, stock_share: float, tilt: dict | None) -> list[float]:
    """Each fund's share of the amount, in FUND_ORDER: its floor plus its part of what the signals tilt."""
    weights = [WEIGHTS.get((fund_signals.get(s) or {}).get("timing"), WEIGHTS["wait"]) * (tilt or {}).get(s, 1.0) for s in FUND_ORDER]
    pool = 1.0 - stock_share - FLOOR * len(FUND_ORDER)
    return [FLOOR + pool * w / sum(weights) for w in weights]


def allocate(amount: float, fund_signals: dict, candidates: list[dict],
             rate: float | None = None, tilt: dict | None = None) -> list[dict]:
    """`tilt` (optional) multiplies a fund's signal weight, e.g. {"QQQ": 0.5, "VOO": 1.5} when drift says so (rebalance.tilt)."""
    total = max(int(round(float(amount))), 0)
    stocks = list(candidates)[:PER_MONTH]
    stock_share = STOCK_CAP if stocks else 0.0
    fund_shares = _fund_shares(fund_signals, stock_share, tilt)
    stock_shares = [stock_share / len(stocks)] * len(stocks) if stocks else []
    rands = _largest_remainder(fund_shares + stock_shares, total)
    lines = [_line(s, FUND_NAMES[s], "fund", r, _fund_reason(fund_signals.get(s)), rate)
             for s, r in zip(FUND_ORDER, rands)]
    lines += [_line(p["symbol"], p.get("name") or p["symbol"], "stock", r, _stock_reason(p), rate)
              for p, r in zip(stocks, rands[len(FUND_ORDER):])]
    return lines


def allocate_whole(amount: float, fund_signals: dict, candidates: list[dict],
                   rate: float | None = None, tilt: dict | None = None) -> list[dict]:
    """allocate(), with no line under MIN_LINE (one line when the whole amount is smaller than that). Empty for zero."""
    total = max(int(round(float(amount))), 0)
    if not total:
        return []
    lines = allocate(total, fund_signals, candidates, rate, tilt)
    if any(x["kind"] == "stock" and x["rand"] < MIN_LINE for x in lines):
        lines = allocate(total, fund_signals, [], rate, tilt)
    if min(x["rand"] for x in lines) >= MIN_LINE:
        return lines
    stocks = [x for x in lines if x["kind"] == "stock"]  # each is already big enough; only the funds fold together
    left = total - sum(x["rand"] for x in stocks)
    keep = dict(zip(FUND_ORDER, _fund_shares(fund_signals, STOCK_CAP if stocks else 0.0, tilt)))
    while True:
        rands = _largest_remainder([w / sum(keep.values()) for w in keep.values()], left)
        if len(keep) == 1 or min(rands) >= MIN_LINE:
            break
        keep.pop(min(keep, key=keep.get))
    return [_line(s, FUND_NAMES[s], "fund", r, _fund_reason(fund_signals.get(s)), rate) for s, r in zip(keep, rands)] + stocks
