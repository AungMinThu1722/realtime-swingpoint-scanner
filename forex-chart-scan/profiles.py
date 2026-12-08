from __future__ import annotations

import pandas as pd


def _clean(df: pd.DataFrame) -> pd.DataFrame:
    renamed = df.copy()
    renamed.columns = [c.lower() for c in renamed.columns]
    return renamed


def _confirmed_swing_lows(data: pd.DataFrame, confirm_bars: int = 2) -> list[int]:
    """Indices of confirmed swing lows (classic fractal).

    A swing low at ``i`` is confirmed only when ``confirm_bars`` *closed*
    candles on each side have a higher low. The forming candle is never
    used: callers must trim it before calling.
    """
    lows = data["low"]
    n = len(data)
    out: list[int] = []
    for i in range(confirm_bars, n - confirm_bars):
        if all(lows.iloc[i] < lows.iloc[i - k] for k in range(1, confirm_bars + 1)) and all(
            lows.iloc[i] < lows.iloc[i + k] for k in range(1, confirm_bars + 1)
        ):
            out.append(i)
    return out


def _confirmed_swing_highs(data: pd.DataFrame, confirm_bars: int = 2) -> list[int]:
    """Indices of confirmed swing highs (classic fractal)."""
    highs = data["high"]
    n = len(data)
    out: list[int] = []
    for i in range(confirm_bars, n - confirm_bars):
        if all(highs.iloc[i] > highs.iloc[i - k] for k in range(1, confirm_bars + 1)) and all(
            highs.iloc[i] > highs.iloc[i + k] for k in range(1, confirm_bars + 1)
        ):
            out.append(i)
    return out


def detect_aim_for_range_low(df: pd.DataFrame, min_sweep: float = 0.0, confirm_bars: int = 2) -> pd.Series:
    """Aim Low: the latest closed candle swept the most recent *confirmed*
    swing high and closed back below it.

    The swept level must be a real swing point (lower highs on both sides,
    closed candles only) — not just the previous candle's high. A level the
    next candle already broke is not a swing and can never trigger.
    """
    if df is None or len(df) == 0:
        return pd.Series(dtype=bool)
    data = _clean(df)
    cond = pd.Series(False, index=data.index)
    swings = _confirmed_swing_highs(data, confirm_bars)
    if not swings:
        return cond
    level = data["high"].iloc[swings[-1]]
    last = data.iloc[-1]
    swept = (last["high"] - level) > min_sweep
    reclaimed = last["close"] < level
    if swept and reclaimed:
        cond.iloc[-1] = True
    return cond.fillna(False)


def detect_aim_for_range_high(df: pd.DataFrame, min_sweep: float = 0.0, confirm_bars: int = 2) -> pd.Series:
    """Aim High: the latest closed candle swept the most recent *confirmed*
    swing low and closed back above it.

    The swept level must be a real swing point (higher lows on both sides,
    closed candles only) — not just the previous candle's low. A level the
    next candle already broke is not a swing and can never trigger.
    """
    if df is None or len(df) == 0:
        return pd.Series(dtype=bool)
    data = _clean(df)
    cond = pd.Series(False, index=data.index)
    swings = _confirmed_swing_lows(data, confirm_bars)
    if not swings:
        return cond
    level = data["low"].iloc[swings[-1]]
    last = data.iloc[-1]
    swept = (level - last["low"]) > min_sweep
    reclaimed = last["close"] > level
    if swept and reclaimed:
        cond.iloc[-1] = True
    return cond.fillna(False)
