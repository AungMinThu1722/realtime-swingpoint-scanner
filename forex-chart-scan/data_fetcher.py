from __future__ import annotations

import os
import time
from typing import Optional

import pandas as pd
import requests

# TradingView is the primary feed: its prices are what the swing rules were
# designed against. The original tvDatafeed project is gone, so we use
# ohlcDatafeed, a maintained drop-in mirror that speaks TradingView's current
# websocket protocol. Yahoo Finance is the fallback for when the mirror
# disappears or TradingView stops responding.
try:
    from ohlcDatafeed import Interval, OhlcDatafeed

    _TV_IMPORT_ERROR: Optional[Exception] = None
except Exception as exc:  # pragma: no cover - depends on install state
    Interval = None  # type: ignore[assignment]
    OhlcDatafeed = None  # type: ignore[assignment]
    _TV_IMPORT_ERROR = exc


# Timeframe strings shared by both feeds.
TV_INTERVAL_NAMES = {
    "5M": "in_5_minute",
    "15M": "in_15_minute",
    "30M": "in_30_minute",
    "1H": "in_1_hour",
    "4H": "in_4_hour",
    "1D": "in_daily",
    "1W": "in_weekly",
    "1M": "in_monthly",
}

# timeframe -> (Yahoo interval, Yahoo range). Ranges are the smallest that
# comfortably cover a dozen bars so responses stay small.
YAHOO_INTERVALS = {
    "5M": ("5m", "5d"),
    "15M": ("15m", "1mo"),
    "30M": ("30m", "1mo"),
    "1H": ("60m", "3mo"),
    "4H": ("60m", "6mo"),  # resampled to 4h below
    "1D": ("1d", "2y"),
    "1W": ("1wk", "10y"),
    "1M": ("1mo", "max"),
}

YAHOO_CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )
}

SUPPORTED_TIMEFRAMES = tuple(TV_INTERVAL_NAMES)

# After this many consecutive TradingView failures, stop trying it for the
# rest of the process and let Yahoo handle the scan instead of paying a
# websocket timeout for every pair.
MAX_TV_CONSECUTIVE_FAILURES = 3


def _check_timeframe(timeframe: str) -> str:
    key = timeframe.upper()
    if key not in TV_INTERVAL_NAMES:
        raise ValueError(f"Unsupported timeframe '{timeframe}'.")
    return key


def _to_tv_interval(timeframe: str):
    if Interval is None:
        raise RuntimeError("TradingView mirror (ohlcDatafeed) is not installed")
    return getattr(Interval, TV_INTERVAL_NAMES[timeframe])


def _to_yahoo_symbol(symbol: str) -> str:
    """FOREXCOM pair names map to Yahoo FX tickers, e.g. EURUSD -> EURUSD=X."""
    symbol = symbol.strip().upper()
    if symbol.endswith("=X"):
        return symbol
    return f"{symbol}=X"


def _normalize_tradingview(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out.columns = [str(c).lower() for c in out.columns]
    if "datetime" in out.columns:
        out["datetime"] = pd.to_datetime(out["datetime"])
        out = out.set_index("datetime")
    out = out.drop(columns=[c for c in ("symbol",) if c in out.columns])
    return out.sort_index()


def _fetch_yahoo(symbol: str, timeframe: str, bars: int) -> pd.DataFrame:
    interval, yahoo_range = YAHOO_INTERVALS[timeframe]
    response = requests.get(
        YAHOO_CHART_URL.format(symbol=_to_yahoo_symbol(symbol)),
        params={"interval": interval, "range": yahoo_range},
        headers=HTTP_HEADERS,
        timeout=30,
    )
    response.raise_for_status()
    payload = response.json()
    results = (payload.get("chart") or {}).get("result") or []
    if not results:
        return pd.DataFrame()

    node = results[0]
    timestamps = node.get("timestamp") or []
    if not timestamps:
        return pd.DataFrame()

    quote = ((node.get("indicators") or {}).get("quote") or [{}])[0]
    df = pd.DataFrame(
        {
            "open": quote.get("open"),
            "high": quote.get("high"),
            "low": quote.get("low"),
            "close": quote.get("close"),
            "volume": quote.get("volume"),
        },
        index=pd.to_datetime(timestamps, unit="s", utc=True),
    )
    df = df.dropna(subset=["open", "high", "low", "close"])
    df["volume"] = df["volume"].fillna(0)

    if timeframe == "4H" and len(df):
        df = (
            df.resample("4h")
            .agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
            .dropna(subset=["open", "high", "low", "close"])
        )
    return df.tail(bars)


class TVDataFetcher:
    """OHLCV fetcher: TradingView first, Yahoo Finance fallback.

    DATA_FEED env var: ``auto`` (default), ``tradingview`` (strict) or
    ``yahoo`` (skip TradingView entirely).
    """

    def __init__(
        self,
        username: Optional[str] = None,
        password: Optional[str] = None,
        auth_token: Optional[str] = None,
        source: Optional[str] = None,
    ):
        self.source = (source or os.getenv("DATA_FEED", "auto")).strip().lower()
        if self.source not in {"auto", "tradingview", "yahoo"}:
            raise ValueError(
                f"Unsupported DATA_FEED '{self.source}'. Use auto, tradingview or yahoo."
            )
        self._tv = None
        self._tv_failures = 0
        if self.source in {"auto", "tradingview"}:
            try:
                self._tv = self._build_tradingview_client(username, password, auth_token)
            except Exception as exc:
                print(f"warning: TradingView client init failed - {exc}")
                self._tv = None
        if self.source == "tradingview" and self._tv is None:
            detail = f" ({_TV_IMPORT_ERROR})" if _TV_IMPORT_ERROR else ""
            raise RuntimeError(
                "DATA_FEED=tradingview but no TradingView client is available" + detail
            )

    @staticmethod
    def _build_tradingview_client(
        username: Optional[str],
        password: Optional[str],
        auth_token: Optional[str],
    ):
        if OhlcDatafeed is None:
            return None
        kwargs = {}
        token = (
            auth_token
            or os.getenv("TV_AUTH_TOKEN")
            or os.getenv("TRADINGVIEW_AUTH_TOKEN")
        )
        username = username or os.getenv("TV_USERNAME") or os.getenv("TRADINGVIEW_USERNAME")
        password = password or os.getenv("TV_PASSWORD") or os.getenv("TRADINGVIEW_PASSWORD")
        if token:
            # A browser sessionid cookie is the most reliable login method:
            # TradingView's password login can trigger reCAPTCHA.
            kwargs["auth_token"] = token
        elif username and password:
            kwargs["username"] = username
            kwargs["password"] = password
        return OhlcDatafeed(**kwargs)

    def _fetch_tradingview(
        self, symbol: str, exchange: str, timeframe: str, bars: int
    ) -> pd.DataFrame:
        try:
            df = self._tv.get_hist(
                symbol=symbol,
                exchange=exchange,
                interval=_to_tv_interval(timeframe),
                n_bars=bars,
            )
        except Exception as exc:
            print(f"warning: TradingView fetch failed for {exchange}:{symbol} {timeframe} - {exc}")
            return pd.DataFrame()
        if df is None or len(df) == 0:
            print(f"warning: TradingView returned no data for {exchange}:{symbol} {timeframe}")
            return pd.DataFrame()
        return _normalize_tradingview(df)

    @staticmethod
    def _fetch_yahoo_safe(symbol: str, timeframe: str, bars: int) -> pd.DataFrame:
        try:
            return _fetch_yahoo(symbol, timeframe, bars)
        except Exception as exc:
            print(f"warning: Yahoo fetch failed for {symbol} {timeframe} - {exc}")
            return pd.DataFrame()

    def fetch(
        self,
        symbol: str,
        exchange: str = "FOREXCOM",
        timeframe: str = "1D",
        bars: int = 5,
    ) -> pd.DataFrame:
        timeframe = _check_timeframe(timeframe)
        # One retry: an empty fetch must not silently drop a pair from the scan.
        for attempt in range(2):
            if self._tv is not None and self._tv_failures < MAX_TV_CONSECUTIVE_FAILURES:
                df = self._fetch_tradingview(symbol, exchange, timeframe, bars)
                if len(df):
                    self._tv_failures = 0
                    return df
                self._tv_failures += 1
            if self.source != "tradingview":
                df = self._fetch_yahoo_safe(symbol, timeframe, bars)
                if len(df):
                    return df
            if attempt == 0:
                time.sleep(5)
        return pd.DataFrame()
