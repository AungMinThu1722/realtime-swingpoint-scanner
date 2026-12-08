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


def _most_recent_intact_swing(data: pd.DataFrame, swings: list[int], column: str, is_low: bool):
    """Most recent confirmed swing whose liquidity is still untaken.

    A swing level is intact only when no candle after it (before the
    latest) traded beyond it — a wick through it already took the
    liquidity, a close beyond it already broke it. A level an earlier
    candle already spent can never trigger again, however far the latest
    candle sweeps past it. Falls back to an older intact swing when the
    newest confirmed one is spent. Returns (index, level) or (None, None).
    """
    for idx in reversed(swings):
        level = data[column].iloc[idx]
        between = data.iloc[idx + 1 : -1]
        if len(between) == 0:
            return idx, level
        if is_low:
            if bool((between["low"] >= level).all()):
                return idx, level
        else:
            if bool((between["high"] <= level).all()):
                return idx, level
    return None, None


def detect_aim_for_range_low(df: pd.DataFrame, min_sweep: float = 0.0, confirm_bars: int = 2) -> pd.Series:
    """Aim Low: the latest closed candle swept the most recent *intact*
    confirmed swing high and closed back below it.

    The swept level must be a real swing point (lower highs on both sides,
    closed candles only) — not just the previous candle's high — and its
    liquidity must still be untaken: no earlier candle may have traded
    beyond it. A level the market already broke is not a swing to sweep
    again, however far the latest candle runs past it.
    """
    if df is None or len(df) == 0:
        return pd.Series(dtype=bool)
    data = _clean(df)
    cond = pd.Series(False, index=data.index)
    swings = _confirmed_swing_highs(data, confirm_bars)
    if not swings:
        return cond
    _, level = _most_recent_intact_swing(data, swings, "high", is_low=False)
    if level is None:
        return cond
    last = data.iloc[-1]
    swept = (last["high"] - level) > min_sweep
    reclaimed = last["close"] < level
    if swept and reclaimed:
        cond.iloc[-1] = True
    return cond.fillna(False)


def detect_aim_for_range_high(df: pd.DataFrame, min_sweep: float = 0.0, confirm_bars: int = 2) -> pd.Series:
    """Aim High: the latest closed candle swept the most recent *intact*
    confirmed swing low and closed back above it.

    The swept level must be a real swing point (higher lows on both sides,
    closed candles only) — not just the previous candle's low — and its
    liquidity must still be untaken: no earlier candle may have traded
    beyond it. A level the market already broke is not a swing to sweep
    again, however far the latest candle runs past it.
    """
    if df is None or len(df) == 0:
        return pd.Series(dtype=bool)
    data = _clean(df)
    cond = pd.Series(False, index=data.index)
    swings = _confirmed_swing_lows(data, confirm_bars)
    if not swings:
        return cond
    _, level = _most_recent_intact_swing(data, swings, "low", is_low=True)
    if level is None:
        return cond
    last = data.iloc[-1]
    swept = (level - last["low"]) > min_sweep
    reclaimed = last["close"] > level
    if swept and reclaimed:
        cond.iloc[-1] = True
    return cond.fillna(False)
