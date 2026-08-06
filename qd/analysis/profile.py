"""Market Profile — TPO & Volume Profile.

Ý tưởng gốc (Steidlmayer): thị trường đi tìm giá "công bằng". Vùng giá được
giao dịch NHIỀU THỜI GIAN nhất là vùng chấp nhận (value area); giá ra khỏi đó
là bị từ chối và thường quay lại. Với vàng, POC và biên value area hôm trước là
những mức phản ứng đáng tin hơn nhiều so với Fibonacci vẽ tay.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

VALUE_AREA_PCT = 0.70  # value area chuẩn = 70% thời gian/khối lượng


@dataclass
class Profile:
    poc: float                      # Point of Control - giá có mật độ cao nhất
    vah: float                      # Value Area High
    val: float                      # Value Area Low
    high: float
    low: float
    ib_high: float | None = None    # Initial Balance = 1 giờ đầu phiên
    ib_low: float | None = None
    day_type: str = ""
    bins: pd.Series = field(default_factory=pd.Series)

    @property
    def value_width(self) -> float:
        return self.vah - self.val

    def location(self, price: float) -> str:
        """Giá đang nằm đâu so với vùng giá trị — câu hỏi đầu tiên của Market Profile."""
        if price > self.vah:
            return "tren_value"
        if price < self.val:
            return "duoi_value"
        return "trong_value"


def _bin_size(df: pd.DataFrame, target_bins: int = 40) -> float:
    rng = float(df["high"].max() - df["low"].min())
    if rng <= 0:
        return 0.01
    return rng / target_bins


def build_profile(df: pd.DataFrame, use_volume: bool = True,
                  target_bins: int = 40) -> Profile | None:
    """Dựng profile từ các nến trong khoảng.

    Mỗi nến rải "phiếu" đều lên các mức giá mà nó đi qua. use_volume=True thì
    phiếu là khối lượng (Volume Profile), False thì mỗi nến 1 phiếu (TPO).
    """
    if df.empty or len(df) < 3:
        return None

    lo_all = float(df["low"].min())
    hi_all = float(df["high"].max())
    if hi_all <= lo_all:
        return None

    step = _bin_size(df, target_bins)
    edges = np.arange(lo_all, hi_all + step, step)
    if len(edges) < 2:
        return None
    centers = edges[:-1] + step / 2
    counts = np.zeros(len(centers))

    has_vol = use_volume and float(df["volume"].sum()) > 0
    for _, row in df.iterrows():
        lo, hi = float(row["low"]), float(row["high"])
        w = float(row["volume"]) if has_vol else 1.0
        if w <= 0:
            w = 1.0
        i0 = max(int((lo - lo_all) / step), 0)
        i1 = min(int((hi - lo_all) / step), len(centers) - 1)
        if i1 < i0:
            i1 = i0
        counts[i0 : i1 + 1] += w / (i1 - i0 + 1)

    total = counts.sum()
    if total <= 0:
        return None

    poc_i = int(counts.argmax())
    poc = float(centers[poc_i])

    # Mở rộng đối xứng từ POC cho tới khi gom đủ 70% — cách dựng value area chuẩn.
    lo_i = hi_i = poc_i
    acc = counts[poc_i]
    while acc < total * VALUE_AREA_PCT and (lo_i > 0 or hi_i < len(centers) - 1):
        below = counts[lo_i - 1] if lo_i > 0 else -1.0
        above = counts[hi_i + 1] if hi_i < len(centers) - 1 else -1.0
        if above >= below:
            hi_i += 1
            acc += counts[hi_i]
        else:
            lo_i -= 1
            acc += counts[lo_i]

    return Profile(
        poc=poc,
        vah=float(centers[hi_i]),
        val=float(centers[lo_i]),
        high=hi_all,
        low=lo_all,
        bins=pd.Series(counts, index=np.round(centers, 4)),
    )


def initial_balance(df_day: pd.DataFrame, minutes: int = 60) -> tuple[float, float] | None:
    """Initial Balance — biên giá của giờ đầu phiên. Cả ngày thường xoay quanh nó."""
    if df_day.empty:
        return None
    t0 = df_day.index[0]
    ib = df_day[df_day.index < t0 + pd.Timedelta(minutes=minutes)]
    if ib.empty:
        return None
    return float(ib["high"].max()), float(ib["low"].min())


def classify_day(df_day: pd.DataFrame, prof: Profile) -> str:
    """Phân loại ngày theo Market Profile — quyết định nên đánh break hay fade."""
    ib = initial_balance(df_day)
    if ib is None:
        return "khong_ro"
    ib_hi, ib_lo = ib
    ib_w = ib_hi - ib_lo
    day_w = prof.high - prof.low
    if ib_w <= 0 or day_w <= 0:
        return "khong_ro"
    ext = day_w / ib_w
    if ext < 1.15:
        return "range_hep"        # giá bị nhốt trong IB -> fade biên, đừng đuổi break
    if ext < 1.8:
        return "binh_thuong"      # Normal day
    if ext < 3.0:
        return "mo_rong"          # Normal variation - break có giá trị
    return "xu_huong"             # Trend day - đừng bắt dao rơi, đi theo


def daily_profiles(df: pd.DataFrame, days: int = 10) -> dict:
    """Profile của từng ngày gần nhất. Dùng cho 'POC hôm qua', 'VAH hôm qua'."""
    if df.empty:
        return {}
    out = {}
    by_day = df.groupby(df.index.tz_convert("UTC").date)
    for d, sub in list(by_day)[-days:]:
        p = build_profile(sub)
        if p is None:
            continue
        ib = initial_balance(sub)
        if ib:
            p.ib_high, p.ib_low = ib
        p.day_type = classify_day(sub, p)
        out[d] = p
    return out


def naked_poc(profiles: dict, current_price: float) -> list[float]:
    """POC của các ngày cũ mà giá CHƯA quay lại chạm — nam châm hút giá."""
    items = sorted(profiles.items())
    naked: list[float] = []
    for i, (_, p) in enumerate(items[:-1]):
        later = items[i + 1 :]
        touched = any(q.low <= p.poc <= q.high for _, q in later)
        if not touched:
            naked.append(p.poc)
    return sorted(naked, key=lambda x: abs(x - current_price))
