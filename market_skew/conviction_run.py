"""Scan integration for the conviction layer. Fetches all 11 data sources and computes conviction scores
for the stocks that survive the initial skew filter.

Runs AFTER the skew scan and quality scores, so it only fetches expensive per-stock data for
the ~50-100 candidates that made it through, not the full 2000-stock universe.

The technical analysis and global signals are computed from data already downloaded (zero network cost).
The Yahoo per-stock calls are sequential to stay within rate limits. FRED macro is a few aggregate calls.
Capped at MAX_SECONDS, because the report is only saved after this step."""
import time

import pandas as pd

from . import (analyst, conviction, earnings_revisions, global_signals,
               insiders, institutions, macro, news_signal, sentiment,
               short_interest, supply_chain, technicals, yahoo_info)

MAX_SECONDS = 150
MAX_REFUSED = 5


def candidate_symbols(body: dict, scored: pd.DataFrame, limit: int = 100) -> list[str]:
    """The stocks worth running deep analysis on: picks + watchlist + top asym Contrarian Bids."""
    picks = [t["symbol"] for t in body.get("swing", [])]
    near = [t["symbol"] for t in body.get("swing_near", [])]
    watch = scored.loc[scored.get("watch", pd.Series(dtype=bool)).fillna(False), "symbol"].tolist() if "watch" in scored.columns else []
    top = scored.loc[scored["bucket"] == "Contrarian Bid"].head(50)["symbol"].tolist() if "bucket" in scored.columns else []
    seen = set()
    result = []
    for s in picks + near + watch + top:
        if s not in seen:
            seen.add(s)
            result.append(s)
        if len(result) >= limit:
            break
    return result


def _fetch_yahoo_signals(symbols: list[str], spots: dict[str, float], clock=time.monotonic) -> dict[str, dict[str, float]]:
    """Per-stock signals from Yahoo Finance, one stock at a time so the picks (first in the list) are complete even when time
    runs out. Stops after MAX_SECONDS, or when Yahoo refuses several stocks in a row. Returns symbol -> {source: value}."""
    yahoo_info.forget()
    per_stock: dict[str, dict[str, float]] = {s: {} for s in symbols}
    sources = [
        ("analyst", lambda syms: analyst.batch_signals(syms, spots)),
        ("earnings_rev", earnings_revisions.batch_signals),
        ("insiders", insiders.batch_signals),
        ("short_interest", short_interest.batch_signals),
        ("institutions", institutions.batch_signals),
        ("sentiment", sentiment.batch_signals),
        ("news", news_signal.batch_signals),
        ("supply_chain", supply_chain.batch_signals),
    ]
    end, refused = clock() + MAX_SECONDS, 0
    for symbol in symbols:
        if clock() > end or refused >= MAX_REFUSED:
            print(f"conviction: stopped early at {symbol}", flush=True)
            break
        for name, fetch_fn in sources:
            try:
                per_stock[symbol].update({name: v for v in fetch_fn([symbol]).values()})
            except Exception as error:
                print(f"conviction: {name} skipped for {symbol} ({error})"[:200], flush=True)
        refused = 0 if per_stock[symbol] else refused + 1
    return per_stock


def run(body: dict, scored: pd.DataFrame, close: pd.DataFrame, volume: pd.DataFrame,
        spots: dict[str, float], log=print) -> dict:
    """Compute conviction scores for candidate stocks and add them to the report body.

    Returns the conviction data dict (also added to body["conviction"]).
    A failure never fails the scan."""
    try:
        symbols = candidate_symbols(body, scored)
        if not symbols:
            return {}
        log(f"conviction: analysing {len(symbols)} candidates across 11 data sources")

        # Phase 1: free signals from already-downloaded data
        tech_signals = technicals.combined(close[close.columns.intersection(symbols)],
                                           volume[volume.columns.intersection(symbols)])

        # Phase 2: market-wide signals (a few network calls, not per-stock)
        global_regime = global_signals.regime()
        macro.refresh()
        macro_data = macro.signals()

        regime = {
            "global": global_regime.get("direction", 0.0),
            "macro": macro_data.get("risk_score", 0.0),
        }

        # Phase 3: per-stock Yahoo signals (the expensive part)
        per_stock = _fetch_yahoo_signals(symbols, spots)

        # Merge technical signals in
        for symbol in symbols:
            if symbol in tech_signals:
                per_stock.setdefault(symbol, {})["technicals"] = tech_signals[symbol]

        # Phase 4: compute conviction scores
        scores = conviction.batch_scores(per_stock, regime)

        answered = {source for symbol in scores for source in per_stock[symbol]}
        answered |= {"global"} if global_regime.get("detail") else set()
        answered |= {"macro"} if macro_data.get("detail") else set()

        # Build the conviction data for the report
        result = {
            "scores": {s: round(v, 1) for s, v in sorted(scores.items(), key=lambda x: -x[1])},
            "regime": {
                "global": global_regime,
                "macro": macro_data,
            },
            "candidates": len(scores),
            "sources": len(answered),
        }

        # Add explanations for top picks
        for trade in body.get("swing", []):
            symbol = trade["symbol"]
            if symbol in scores:
                trade["conviction"] = scores[symbol]
                trade["conviction_detail"] = conviction.explain(per_stock.get(symbol, {}), regime)

        body["conviction"] = result
        log(f"conviction: scored {len(scores)} stocks, regime: global={global_regime['label']}, macro={macro_data.get('regime', 'unknown')}")
        return result

    except Exception as error:
        log(f"conviction step skipped: {error}"[:300])
        return {}
