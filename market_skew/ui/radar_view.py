"""Radar section: stocks you're watching with thesis, buy triggers and risk notes."""
from .fmt import day, e, money, pct, tone

VERDICT_CLASS = {"buy": "fresh", "wait": "crowded", "skip": "fear"}
VERDICT_LABEL = {"buy": "Worth a look", "wait": "Wait for better price", "skip": "Skip / speculative"}


def _card(r: dict) -> str:
    cls = VERDICT_CLASS.get(r.get("verdict", "wait"), "")
    label = VERDICT_LABEL.get(r.get("verdict", "wait"), "")
    price = ""
    if r.get("close") is not None:
        parts = [f'${money(r["close"])}']
        for key, span in (("ret_1d", "1D"), ("ret_1w", "1W"), ("ret_1m", "1M")):
            v = r.get(key)
            if v is not None:
                parts.append(f'<span class="{tone(v)}">{pct(v)} {span}</span>')
        price = f'<div class="radar-price">{" · ".join(parts)}</div>'
    return (
        f'<div class="radar-card" data-radar-symbol="{e(r["symbol"])}">'
        f'<div class="radar-head"><b>{e(r["symbol"])}</b> <span class="muted">{e(r.get("name", ""))}</span>'
        f'<span class="action {cls}">{e(label)}</span></div>'
        f'{price}'
        f'<div class="radar-body">'
        f'<div class="radar-row"><span class="radar-label">Thesis</span><span>{e(r.get("thesis", ""))}</span></div>'
        f'<div class="radar-row"><span class="radar-label">Buy when</span><span>{e(r.get("buy_when", ""))}</span></div>'
        f'<div class="radar-row"><span class="radar-label">Watch for</span><span class="down">{e(r.get("watch_for", ""))}</span></div>'
        f'</div>'
        f'<div class="radar-foot muted">Added {e(day(r.get("added", "")))}</div>'
        f'</div>')


def section(rows: list[dict]) -> str:
    if not rows:
        return ""
    cards = "".join(_card(r) for r in rows)
    buys = sum(1 for r in rows if r.get("verdict") == "buy")
    waits = sum(1 for r in rows if r.get("verdict") == "wait")
    skips = sum(1 for r in rows if r.get("verdict") == "skip")
    counts = f'{buys} worth a look · {waits} waiting · {skips} skip'
    return (f'<section class="block"><div class="block-head"><h2>Radar</h2>'
            f'<span class="hint">Stocks you\'re watching. Thesis, buy triggers and risks. Edit config/radar.json to add or remove.</span></div>'
            f'<p class="hint">{e(counts)}</p>'
            f'<div class="radar-grid">{cards}</div></section>')
