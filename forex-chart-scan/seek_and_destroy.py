from __future__ import annotations

import pandas as pd

from profiles import _confirmed_swing_highs, _confirmed_swing_lows, _most_recent_intact_swing


def _clean(df: pd.DataFrame) -> pd.DataFrame:
    renamed = df.copy()
    renamed.columns = [c.lower() for c in renamed.columns]
    return renamed


def detect_seek_and_destroy(df: pd.DataFrame, tolerance: float = 0.0, min_sweep: float = 0.0, confirm_bars: int = 2) -> pd.Series:
    """
    Vectorized Seek and Destroy detection, anchored to confirmed swings.

    Rules (latest closed candle vs the most recent *intact* confirmed
    swing high and swing low — classic fractal, closed candles only):
    - latest high > swing high + tolerance
    - latest low < swing low - tolerance
    - (latest high - swing high) > min_sweep
    - (swing low - latest low) > min_sweep
    - latest close inside [swing low, swing high]

    The swept levels must be real swing points, not just the previous
    candle's high/low, and their liquidity must still be untaken: no
    earlier candle may have traded beyond either level. A level the
    market already broke can never trigger again.
    """
    if df is None or len(df) == 0:
        return pd.Series(dtype=bool)

    data = _clean(df)
    cond = pd.Series(False, index=data.index)
    high_swings = _confirmed_swing_highs(data, confirm_bars)
    low_swings = _confirmed_swing_lows(data, confirm_bars)
    if not high_swings or not low_swings:
        return cond

    _, swing_high = _most_recent_intact_swing(data, high_swings, "high", is_low=False)
    _, swing_low = _most_recent_intact_swing(data, low_swings, "low", is_low=True)
    if swing_high is None or swing_low is None:
        return cond
    last = data.iloc[-1]

    swept = (
        (last["high"] > swing_high + tolerance)
        & (last["low"] < swing_low - tolerance)
        & ((last["high"] - swing_high) > min_sweep)
        & ((swing_low - last["low"]) > min_sweep)
        & (swing_low <= last["close"] <= swing_high)
    )
    if bool(swept):
        cond.iloc[-1] = True
    return cond.fillna(False)
