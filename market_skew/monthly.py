"""One monthly amount in, the lines to buy out. Pure: no network, no disk.

It only joins rules that already live elsewhere: the TFSA limits (money_rules) and the USD split (allocation).
  1. TFSA first, all into STX500: up to a twelfth of the yearly limit (money_rules.TFSA_MONTH), or the user's own monthly
     maximum, and never more than the TFSA room left.
  2. The rest goes to the USD account, split by allocation.allocate_whole.
  3. No line under allocation.MIN_LINE: a leftover that small joins the other account's money instead.
Every line is whole rand and the lines add up to the amount.
"""
import datetime as dt
import math
import re

from . import allocation, costs, money_rules

TFSA_SYMBOL, TFSA_NAME = "STX500", "Satrix S&P 500"
MAX_AMOUNT = 1e9
NOT_AN_AMOUNT = "Type an amount in rand, like 5000."
_PLAIN = re.compile(r"\d+(?:[.,]\d{1,2})?")
_GROUPED = re.compile(r"\d{1,3}(?:([.,])\d{3})(?:\1\d{3})*(?:(?!\1)[.,]\d{1,2})?")


def parse_amount(raw) -> float | None:
    """What someone typed ("5000", "R5 000", "5,000.50") as a number; None when blank. ValueError with a plain message otherwise."""
    if raw is None:
        return None
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        number = float(raw)
    elif isinstance(raw, str):
        text = re.sub(r"\s", "", raw).removeprefix("R").removeprefix("r")
        if not text:
            return None
        if not text.isascii():
            raise ValueError(NOT_AN_AMOUNT)
        if _GROUPED.fullmatch(text):
            sep = re.search(r"[.,]", text).group()
            number = float(text.replace(sep, "").replace(",", "."))
        elif _PLAIN.fullmatch(text):
            number = float(text.replace(",", "."))
        else:
            raise ValueError(NOT_AN_AMOUNT)
    else:
        raise ValueError(NOT_AN_AMOUNT)
    if not math.isfinite(number) or number < 0:
        raise ValueError(NOT_AN_AMOUNT)
    if number > MAX_AMOUNT:
        raise ValueError("That's too big to split here.")
    return number


def _tfsa_part(total: int, room: int, cap: float | None) -> tuple[int, str]:
    """Rand for the TFSA, and which limit set it: full, month, cap, room or fits."""
    if room <= 0:
        return 0, "full"
    most = money_rules.TFSA_MONTH if cap is None else int(cap)
    part = min(total, room, most)
    rest = total - part
    small = allocation.MIN_LINE
    if 0 < rest < small:
        if cap is None and total <= room:
            part = total                       # a small leftover stays in the TFSA
        else:
            part = total - small               # or the USD line is topped up to a whole one
    if part < min(small, total):
        part = 0                               # too small to be its own line
    why = "fits" if part == total else "room" if part == room else "cap" if cap is not None else "month"
    return part, why


def split(amount: float, fund_signals: dict, picks: list[dict], rate: float | None, *, money: dict, tilt: dict | None = None,
          stocks: bool = True, tfsa_max: float | None = None, strategy: str | None = None, today: dt.date | None = None) -> dict:
    """{"total", "tfsa", "usd", "tfsa_why", "room", "lines"}. Each line has account, symbol, name, kind, rand, dollars, fee, invested."""
    total = max(int(round(float(amount))), 0)
    room = int(money_rules.tfsa(money, 0.0, today)["room"])
    tfsa, why = _tfsa_part(total, room, tfsa_max)
    lines = []
    if tfsa:
        cost = costs.tfsa_line(tfsa)
        lines.append({"account": "tfsa", "symbol": TFSA_SYMBOL, "name": TFSA_NAME, "kind": "fund", "rand": tfsa, "dollars": None,
                      "fee": cost["fee"], "invested": cost["invested"]})
    usd = allocation.allocate_whole(total - tfsa, fund_signals, picks if stocks else [], rate, tilt, strategy)
    usd = sorted(usd, key=lambda x: (x["kind"] == "stock", -x["rand"]))  # funds first, biggest at the top
    timing = {s: (f or {}).get("timing") for s, f in fund_signals.items()}
    lines += [{**x, "account": "usd", "timing": timing.get(x["symbol"])} for x in usd]
    return {"total": total, "tfsa": tfsa, "usd": total - tfsa, "tfsa_why": why, "room": room, "lines": lines}
