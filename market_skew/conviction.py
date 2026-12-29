"""The conviction mediator: combines all data source signals into a single conviction score
per stock that layers on top of the existing bucket system.

Design decisions:
- The existing skew-based bucket (Contrarian Bid, Fear, etc.) remains the PRIMARY classifier.
  The conviction score adjusts the RANKING within each bucket, not the bucket assignment.
- Each signal source has a weight. Sources with higher signal-to-noise ratio get more weight.
- Missing signals are skipped, a neutral answer counts as zero, and a stock with fewer than MIN_SOURCES answers gets no
  score at all: one source agreeing with itself is not conviction.
- The conviction score is added to the asym ranking to help prioritize picks.
- Market-wide signals (macro, global) apply equally to all stocks as a regime tilt.

This is not financial advice. The conviction score helps organize information, not predict prices."""
WEIGHTS = {
    # Per-stock signals (fetched for candidates only)
    "technicals": 0.15,       # RSI, MACD, Bollinger (from price data, free)
    "analyst": 0.15,          # Analyst ratings + price targets (Yahoo)
    "earnings_rev": 0.15,     # Forward EPS vs trailing, PE compression (Yahoo)
    "insiders": 0.12,         # Insider buying/selling (Yahoo/EDGAR)
    "short_interest": 0.10,   # Short squeeze potential (Yahoo)
    "institutions": 0.08,     # Institutional ownership level (Yahoo)
    "sentiment": 0.08,        # Volume surge, MA position, upgrades (Yahoo)
    "news": 0.07,             # Headline sentiment (Yahoo news)
    "supply_chain": 0.05,     # Margin/debt/size proxy (Yahoo)
    # Market-wide signals (applied as regime tilt to all stocks)
    "global": 0.03,           # International market direction
    "macro": 0.02,            # Fed rate, yield curve, unemployment
}
MIN_SOURCES = 4
assert abs(sum(WEIGHTS.values()) - 1.0) < 0.01


def score_one(signals: dict[str, float], regime: dict | None = None) -> float:
    """Conviction score for one stock. `signals` maps source name -> value in [-1, +1].
    `regime` is {"global": float, "macro": float} for market-wide tilts.

    Returns a score in [-100, +100], same scale as asym so they can be added."""
    regime = regime or {}
    total, weight_sum = 0.0, 0.0

    for source, weight in WEIGHTS.items():
        if source in ("global", "macro"):
            value = regime.get(source, 0.0)
        else:
            if source not in signals:
                continue
            value = signals[source]
        total += weight * value
        weight_sum += weight

    if weight_sum == 0:
        return 0.0

    normalised = total / weight_sum  # in [-1, +1]
    return round(normalised * 100, 1)  # in [-100, +100]


def batch_scores(per_stock: dict[str, dict[str, float]], regime: dict | None = None) -> dict[str, float]:
    """Conviction scores for multiple stocks. `per_stock` maps symbol -> {source: value}.
    Returns symbol -> conviction score."""
    return {symbol: score_one(signals, regime)
            for symbol, signals in per_stock.items()
            if len(signals) >= MIN_SOURCES}


def explain(signals: dict[str, float], regime: dict | None = None) -> list[dict]:
    """Human-readable breakdown of what drove the conviction score. Returns sorted list of contributors."""
    regime = regime or {}
    items = []
    for source, weight in sorted(WEIGHTS.items(), key=lambda x: -x[1]):
        if source in ("global", "macro"):
            value = regime.get(source, 0.0)
        else:
            if source not in signals:
                continue
            value = signals[source]
        if value == 0.0:
            continue
        items.append({
            "source": source,
            "value": round(value, 3),
            "weight": weight,
            "contribution": round(weight * value * 100, 1),
            "direction": "bullish" if value > 0 else "bearish",
        })
    items.sort(key=lambda x: -abs(x["contribution"]))
    return items
