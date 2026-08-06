"""Nhà cung cấp dữ liệu giá. Mọi provider trả về CÙNG một dạng DataFrame.

Chuẩn DataFrame OHLCV:
    index  : DatetimeIndex UTC, tăng dần, không trùng
    cột    : open, high, low, close, volume  (float)

Nhờ chuẩn này, mọi phương pháp phân tích viết một lần chạy cho cả 4 thị trường.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd

from qd.data.http import HttpError, cached_json, plain, yahoo
from qd.data.symbols import SymbolSpec

COLUMNS = ["open", "high", "low", "close", "volume"]

# Khung thời gian -> số phút. Dùng để resample và để tính tuổi dữ liệu.
TF_MINUTES: dict[str, int] = {
    "1m": 1, "3m": 3, "5m": 5, "15m": 15, "30m": 30,
    "1h": 60, "2h": 120, "4h": 240, "6h": 360, "12h": 720,
    "1d": 1440, "1w": 10080,
}


def tf_minutes(tf: str) -> int:
    if tf not in TF_MINUTES:
        raise ValueError(f"Khung thoi gian khong ho tro: {tf}")
    return TF_MINUTES[tf]


def _empty() -> pd.DataFrame:
    df = pd.DataFrame(columns=COLUMNS, dtype="float64")
    df.index = pd.DatetimeIndex([], tz="UTC", name="ts")
    return df


def _finalize(df: pd.DataFrame) -> pd.DataFrame:
    """Dọn: bỏ nến rỗng, ép kiểu, sắp xếp, khử trùng lặp."""
    if df.empty:
        return _empty()
    df = df[COLUMNS].astype("float64")
    df = df[df["close"].notna() & (df["close"] > 0)]
    df = df[~df.index.duplicated(keep="last")].sort_index()
    df.index.name = "ts"
    return df


def resample(df: pd.DataFrame, tf: str) -> pd.DataFrame:
    """Gộp nến lên khung cao hơn (vd 1h -> 4h). Yahoo không có sẵn khung 4h."""
    if df.empty:
        return df
    rule = f"{tf_minutes(tf)}min"
    out = df.resample(rule, label="left", closed="left").agg(
        {"open": "first", "high": "max", "low": "min",
         "close": "last", "volume": "sum"}
    )
    return _finalize(out.dropna(subset=["open", "close"]))


# --------------------------------------------------------------------------
# Yahoo Finance — vàng, forex, cổ phiếu Mỹ, chỉ số
# --------------------------------------------------------------------------

# Yahoo chỉ có các interval này; khung khác phải gộp lại từ khung nhỏ hơn.
_YAHOO_NATIVE = {"1m", "5m", "15m", "30m", "1h", "1d", "1w"}
_YAHOO_INTERVAL = {"1m": "1m", "5m": "5m", "15m": "15m", "30m": "30m",
                   "1h": "60m", "1d": "1d", "1w": "1wk"}
# Yahoo giới hạn: interval dưới 1 ngày chỉ lấy được tối đa 60 ngày gần nhất.
_YAHOO_RANGE = {"1m": "7d", "5m": "1mo", "15m": "1mo", "30m": "2mo",
                "1h": "6mo", "1d": "5y", "1w": "10y"}


def _yahoo_fetch(provider_symbol: str, tf: str) -> pd.DataFrame:
    interval = _YAHOO_INTERVAL[tf]
    rng = _YAHOO_RANGE[tf]
    url = (
        f"https://query2.finance.yahoo.com/v8/finance/chart/{provider_symbol}"
        f"?range={rng}&interval={interval}&includePrePost=false"
    )
    raw = cached_json(f"yahoo:{provider_symbol}:{tf}", lambda: yahoo().get_json(url))

    result = (raw.get("chart") or {}).get("result")
    if not result:
        err = (raw.get("chart") or {}).get("error")
        raise HttpError(f"Yahoo khong tra du lieu cho {provider_symbol}: {err}")
    node = result[0]
    ts = node.get("timestamp") or []
    quote = (node.get("indicators", {}).get("quote") or [{}])[0]
    if not ts:
        return _empty()

    df = pd.DataFrame(
        {
            "open": quote.get("open", []),
            "high": quote.get("high", []),
            "low": quote.get("low", []),
            "close": quote.get("close", []),
            "volume": quote.get("volume", []),
        },
        index=pd.to_datetime(ts, unit="s", utc=True),
    )
    df["volume"] = df["volume"].fillna(0.0)
    return _finalize(df)


# --------------------------------------------------------------------------
# Binance — crypto (public, không cần API key)
# --------------------------------------------------------------------------

_BINANCE_NATIVE = {"1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "6h", "12h", "1d", "1w"}


def _binance_fetch(provider_symbol: str, tf: str, limit: int = 1000) -> pd.DataFrame:
    url = (
        f"https://api.binance.com/api/v3/klines"
        f"?symbol={provider_symbol}&interval={tf}&limit={limit}"
    )
    raw = cached_json(f"binance:{provider_symbol}:{tf}", lambda: plain().get_json(url))
    if not raw:
        return _empty()
    df = pd.DataFrame(
        [[float(k[1]), float(k[2]), float(k[3]), float(k[4]), float(k[5])] for k in raw],
        columns=COLUMNS,
        index=pd.to_datetime([k[0] for k in raw], unit="ms", utc=True),
    )
    return _finalize(df)


# --------------------------------------------------------------------------
# DNSE — cổ phiếu Việt Nam (public chart API)
# --------------------------------------------------------------------------

_DNSE_RESOLUTION = {"15m": "15", "30m": "30", "1h": "1H", "1d": "1D", "1w": "1W"}


def _dnse_fetch(provider_symbol: str, tf: str) -> pd.DataFrame:
    res = _DNSE_RESOLUTION.get(tf)
    if res is None:
        raise ValueError(f"DNSE khong ho tro khung {tf}")
    now = int(datetime.now(timezone.utc).timestamp())
    days = 1500 if tf in ("1d", "1w") else 120
    frm = int((datetime.now(timezone.utc) - timedelta(days=days)).timestamp())
    url = (
        f"https://api.dnse.com.vn/chart-api/v2/ohlcs/stock"
        f"?symbol={provider_symbol}&from={frm}&to={now}&resolution={res}"
    )
    raw = cached_json(f"dnse:{provider_symbol}:{tf}", lambda: plain().get_json(url))
    if not raw or not raw.get("t"):
        return _empty()
    df = pd.DataFrame(
        {
            "open": raw.get("o", []),
            "high": raw.get("h", []),
            "low": raw.get("l", []),
            "close": raw.get("c", []),
            "volume": raw.get("v", []),
        },
        index=pd.to_datetime(raw["t"], unit="s", utc=True),
    )
    return _finalize(df)


# --------------------------------------------------------------------------
# Điều phối
# --------------------------------------------------------------------------

# Khung không có sẵn -> lấy khung nguồn rồi gộp lên.
_DERIVE_FROM = {"4h": "1h", "2h": "1h", "12h": "1h", "6h": "1h", "3m": "1m"}


def ohlcv(spec: SymbolSpec, tf: str) -> pd.DataFrame:
    """Lấy nến của một mã ở một khung. Tự gộp khung nếu nguồn không có sẵn."""
    if spec.provider == "binance":
        if tf in _BINANCE_NATIVE:
            return _binance_fetch(spec.provider_symbol, tf)
        src = _DERIVE_FROM.get(tf, "1h")
        return resample(_binance_fetch(spec.provider_symbol, src), tf)

    if spec.provider == "dnse":
        if tf in _DNSE_RESOLUTION:
            return _dnse_fetch(spec.provider_symbol, tf)
        src = _DERIVE_FROM.get(tf, "1h")
        return resample(_dnse_fetch(spec.provider_symbol, src), tf)

    # yahoo
    if tf in _YAHOO_NATIVE:
        return _yahoo_fetch(spec.provider_symbol, tf)
    src = _DERIVE_FROM.get(tf, "1h")
    return resample(_yahoo_fetch(spec.provider_symbol, src), tf)


def last_price(spec: SymbolSpec) -> float | None:
    """Giá đóng cửa gần nhất ở khung nhỏ nhất còn dùng được."""
    for tf in ("15m", "1h", "1d"):
        try:
            df = ohlcv(spec, tf)
            if not df.empty:
                return float(df["close"].iloc[-1])
        except Exception:  # noqa: BLE001 - thử khung tiếp theo
            continue
    return None
