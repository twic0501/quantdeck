"""Chỉ báo kỹ thuật — thuần pandas/numpy, không phụ thuộc TA-Lib.

Mọi hàm nhận DataFrame chuẩn (open/high/low/close/volume, index UTC) và trả về
Series cùng index. Không hàm nào tự vẽ, tự in, hay tự quyết định gì.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


# ---------------------------------------------------------------- trung bình


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False, min_periods=n).mean()


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n, min_periods=n).mean()


# ---------------------------------------------------------------- biến động


def true_range(df: pd.DataFrame) -> pd.Series:
    prev_close = df["close"].shift(1)
    return pd.concat(
        [
            df["high"] - df["low"],
            (df["high"] - prev_close).abs(),
            (df["low"] - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    """ATR theo Wilder (dùng ewm alpha=1/n, KHÔNG phải SMA)."""
    return true_range(df).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def bollinger(s: pd.Series, n: int = 20, k: float = 2.0):
    mid = sma(s, n)
    sd = s.rolling(n, min_periods=n).std(ddof=0)
    return mid - k * sd, mid, mid + k * sd


def bb_width(s: pd.Series, n: int = 20, k: float = 2.0) -> pd.Series:
    lo, mid, hi = bollinger(s, n, k)
    return (hi - lo) / mid.replace(0, np.nan)


def keltner(df: pd.DataFrame, n: int = 20, mult: float = 1.5):
    mid = ema(df["close"], n)
    rng = atr(df, n) * mult
    return mid - rng, mid, mid + rng


def squeeze_on(df: pd.DataFrame, n: int = 20) -> pd.Series:
    """TTM Squeeze: dải Bollinger nằm LỌT trong dải Keltner -> nén biến động."""
    bl, _, bh = bollinger(df["close"], n, 2.0)
    kl, _, kh = keltner(df, n, 1.5)
    return (bl > kl) & (bh < kh)


def realized_vol(s: pd.Series, n: int = 20, periods_per_year: int = 252) -> pd.Series:
    """Biến động thực hiện, quy về năm."""
    r = np.log(s / s.shift(1))
    return r.rolling(n, min_periods=n).std(ddof=0) * np.sqrt(periods_per_year)


# ---------------------------------------------------------------- động lượng


def rsi(s: pd.Series, n: int = 14) -> pd.Series:
    d = s.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    rs = up / dn.replace(0, np.nan)
    out = 100 - 100 / (1 + rs)
    # Wilder RSI is 100 when there are gains and no losses; filling every
    # divide-by-zero with 50 incorrectly made strong monotonic trends neutral.
    out = out.mask((dn == 0) & (up > 0), 100.0)
    out = out.mask((up == 0) & (dn > 0), 0.0)
    return out.fillna(50.0)


def macd(s: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9):
    line = ema(s, fast) - ema(s, slow)
    sig = line.ewm(span=signal, adjust=False, min_periods=signal).mean()
    return line, sig, line - sig


def stochastic(df: pd.DataFrame, n: int = 14, d: int = 3):
    lo = df["low"].rolling(n, min_periods=n).min()
    hi = df["high"].rolling(n, min_periods=n).max()
    k = 100 * (df["close"] - lo) / (hi - lo).replace(0, np.nan)
    return k, k.rolling(d, min_periods=d).mean()


def adx(df: pd.DataFrame, n: int = 14):
    """ADX + DI. Trả (adx, di_plus, di_minus). ADX > 25 = có xu hướng rõ."""
    up = df["high"].diff()
    dn = -df["low"].diff()
    plus_dm = np.where((up > dn) & (up > 0), up, 0.0)
    minus_dm = np.where((dn > up) & (dn > 0), dn, 0.0)
    tr = true_range(df).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    di_p = 100 * pd.Series(plus_dm, index=df.index).ewm(
        alpha=1 / n, adjust=False, min_periods=n).mean() / tr.replace(0, np.nan)
    di_m = 100 * pd.Series(minus_dm, index=df.index).ewm(
        alpha=1 / n, adjust=False, min_periods=n).mean() / tr.replace(0, np.nan)
    dx = 100 * (di_p - di_m).abs() / (di_p + di_m).replace(0, np.nan)
    return dx.ewm(alpha=1 / n, adjust=False, min_periods=n).mean(), di_p, di_m


# ---------------------------------------------------------------- khối lượng


def obv(df: pd.DataFrame) -> pd.Series:
    sign = np.sign(df["close"].diff()).fillna(0.0)
    return (sign * df["volume"]).cumsum()


def vwap(df: pd.DataFrame) -> pd.Series:
    """VWAP tích luỹ theo NGÀY (reset mỗi phiên) — cách dùng đúng của VWAP."""
    tp = (df["high"] + df["low"] + df["close"]) / 3
    day = df.index.tz_convert("UTC").date
    pv = (tp * df["volume"]).groupby(day).cumsum()
    v = df["volume"].groupby(day).cumsum()
    return pv / v.replace(0, np.nan)


def volume_ratio(df: pd.DataFrame, n: int = 20) -> pd.Series:
    """Khối lượng hiện tại so với trung bình n phiên. >1.5 là đột biến."""
    return df["volume"] / df["volume"].rolling(n, min_periods=n).mean().replace(0, np.nan)


# ---------------------------------------------------------------- cấu trúc giá


def swing_points(df: pd.DataFrame, left: int = 3, right: int = 3):
    """Đỉnh/đáy dao động đã XÁC NHẬN.

    Một đỉnh chỉ được tính khi có `right` nến bên phải thấp hơn — nghĩa là
    nó chỉ hiện ra SAU `right` nến. Không được dùng nến chưa xác nhận để ra
    quyết định, đó là nhìn trước tương lai (lookahead bias).
    """
    n = len(df)
    highs = np.zeros(n, dtype=bool)
    lows = np.zeros(n, dtype=bool)
    h = df["high"].to_numpy()
    lo = df["low"].to_numpy()
    for i in range(left, n - right):
        w_h = h[i - left : i + right + 1]
        w_l = lo[i - left : i + right + 1]
        if h[i] == w_h.max() and (w_h == h[i]).sum() == 1:
            highs[i] = True
        if lo[i] == w_l.min() and (w_l == lo[i]).sum() == 1:
            lows[i] = True
    return pd.Series(highs, index=df.index), pd.Series(lows, index=df.index)


def recent_swings(df: pd.DataFrame, left: int = 3, right: int = 3, count: int = 6):
    """Trả (danh sách đỉnh, danh sách đáy) gần nhất dạng [(thời gian, giá)]."""
    sh, sl = swing_points(df, left, right)
    hs = [(t, float(df.at[t, "high"])) for t in df.index[sh]][-count:]
    ls = [(t, float(df.at[t, "low"])) for t in df.index[sl]][-count:]
    return hs, ls


def donchian(df: pd.DataFrame, n: int = 20):
    return (df["low"].rolling(n, min_periods=n).min(),
            df["high"].rolling(n, min_periods=n).max())


# ---------------------------------------------------------------- tiện ích


def last(s: pd.Series, default: float = float("nan")) -> float:
    """Giá trị hợp lệ cuối cùng. Chỉ báo nào cũng có NaN ở đầu chuỗi."""
    s = s.dropna()
    return float(s.iloc[-1]) if len(s) else default


def slope_pct(s: pd.Series, n: int = 10) -> float:
    """Độ dốc n kỳ gần nhất, tính theo % so với giá trị đầu đoạn."""
    s = s.dropna()
    if len(s) < n + 1:
        return 0.0
    a, b = float(s.iloc[-n - 1]), float(s.iloc[-1])
    return 0.0 if a == 0 else (b - a) / abs(a) * 100
