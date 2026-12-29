"""Technical analysis signals computed from price and volume data already downloaded. No network calls.

Each function returns a dict[str, float] mapping symbol to a signal in roughly [-1, +1].
Positive = bullish, negative = bearish. None or missing = no opinion."""
import numpy as np
import pandas as pd


def rsi(close: pd.DataFrame, period: int = 14) -> dict[str, float]:
    """RSI mapped to [-1, +1]: below 30 is bullish (oversold), above 70 is bearish (overbought)."""
    if len(close) < period + 1:
        return {}
    delta = close.diff()
    gain = delta.clip(lower=0).rolling(period).mean()
    loss = (-delta.clip(upper=0)).rolling(period).mean()
    rs = gain / loss.replace(0, np.nan)
    raw_rsi = 100 - 100 / (1 + rs)
    last = raw_rsi.iloc[-1]
    out = {}
    for symbol in last.index:
        v = last[symbol]
        if np.isnan(v):
            continue
        if v < 30:
            out[symbol] = (30 - v) / 30  # 0 to +1
        elif v > 70:
            out[symbol] = (70 - v) / 30  # 0 to -1
        else:
            out[symbol] = 0.0
    return out


def macd_signal(close: pd.DataFrame) -> dict[str, float]:
    """MACD histogram sign: positive histogram = bullish, negative = bearish. Scaled by magnitude."""
    if len(close) < 35:
        return {}
    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    macd_line = ema12 - ema26
    signal_line = macd_line.ewm(span=9, adjust=False).mean()
    histogram = macd_line - signal_line
    last_hist = histogram.iloc[-1]
    last_price = close.iloc[-1]
    normalised = (last_hist / last_price.replace(0, np.nan)).dropna()
    if normalised.empty:
        return {}
    cap = normalised.abs().quantile(0.95)
    if cap == 0:
        return {}
    return {s: float(np.clip(v / cap, -1, 1)) for s, v in normalised.items()}


def bollinger_position(close: pd.DataFrame, period: int = 20) -> dict[str, float]:
    """Where price sits in the Bollinger Band: near lower band = bullish (mean reversion), near upper = bearish."""
    if len(close) < period:
        return {}
    sma = close.rolling(period).mean()
    std = close.rolling(period).std()
    upper = sma + 2 * std
    lower = sma - 2 * std
    last_close = close.iloc[-1]
    band_width = (upper.iloc[-1] - lower.iloc[-1]).replace(0, np.nan)
    position = (last_close - lower.iloc[-1]) / band_width  # 0 at lower, 1 at upper
    out = {}
    for symbol in position.index:
        v = position[symbol]
        if np.isnan(v):
            continue
        if v < 0.2:
            out[symbol] = 0.2 - v  # near lower = bullish, up to +0.2
        elif v > 0.8:
            out[symbol] = 0.8 - v  # near upper = bearish, down to -0.2
        else:
            out[symbol] = 0.0
    return out


def volume_trend(close: pd.DataFrame, volume: pd.DataFrame, days: int = 5) -> dict[str, float]:
    """Rising volume on up days vs down days over the last `days` sessions. Accumulation = bullish, distribution = bearish."""
    if len(close) < days + 1 or len(volume) < days + 1:
        return {}
    returns = close.diff().iloc[-days:]
    vol = volume.iloc[-days:]
    up_vol = (vol * (returns > 0).astype(float)).sum()
    down_vol = (vol * (returns < 0).astype(float)).sum()
    total = up_vol + down_vol
    ratio = ((up_vol - down_vol) / total.replace(0, np.nan)).dropna()
    return {s: float(np.clip(v, -1, 1)) for s, v in ratio.items()}


def support_resistance(close: pd.DataFrame, lookback: int = 60) -> dict[str, float]:
    """Proximity to recent support (bullish) or resistance (bearish). Uses rolling highs and lows."""
    if len(close) < lookback:
        return {}
    window = close.iloc[-lookback:]
    high = window.max()
    low = window.min()
    last = close.iloc[-1]
    rng = (high - low).replace(0, np.nan)
    position = (last - low) / rng  # 0 at support, 1 at resistance
    out = {}
    for symbol in position.index:
        v = position[symbol]
        if np.isnan(v):
            continue
        if v < 0.15:
            out[symbol] = min(0.15 - v, 0.15)  # near support
        elif v > 0.85:
            out[symbol] = max(0.85 - v, -0.15)  # near resistance
        else:
            out[symbol] = 0.0
    return out


def combined(close: pd.DataFrame, volume: pd.DataFrame) -> dict[str, float]:
    """Weighted average of all technical signals. Returns symbol -> score in [-1, +1]."""
    weights = {"rsi": 0.25, "macd": 0.25, "bollinger": 0.20, "volume": 0.15, "support": 0.15}
    signals = {
        "rsi": rsi(close),
        "macd": macd_signal(close),
        "bollinger": bollinger_position(close),
        "volume": volume_trend(close, volume),
        "support": support_resistance(close),
    }
    all_symbols = set()
    for s in signals.values():
        all_symbols.update(s.keys())
    out = {}
    for symbol in all_symbols:
        total, w = 0.0, 0.0
        for name, sig in signals.items():
            if symbol in sig:
                total += weights[name] * sig[symbol]
                w += weights[name]
        if w > 0:
            out[symbol] = round(total / w, 4)
    return out
