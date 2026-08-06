"""Nhận diện regime — việc đầu tiên của Macro desk.

Vì sao quan trọng: một setup thắng đều trong regime xu hướng có thể thua liên
tục trong regime đi ngang, mà chỉ báo thì vẫn cho tín hiệu y hệt. Biết regime
trước rồi mới chọn cách đánh, không làm ngược lại.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from qd.analysis import indicators as ta
from qd.core.types import Regime


@dataclass
class RegimeRead:
    regime: Regime
    confidence: float          # 0..1
    adx: float
    bb_width_pct: float        # phân vị bề rộng Bollinger trong 1 năm gần
    ema_stack: int             # +1 xếp tăng, -1 xếp giảm, 0 rối
    atr_pct: float             # ATR / giá, tính %
    reasons: list[str]

    @property
    def is_trending(self) -> bool:
        return self.regime in (Regime.TREND_UP, Regime.TREND_DOWN)

    @property
    def direction_bias(self) -> int:
        return {Regime.TREND_UP: 1, Regime.TREND_DOWN: -1}.get(self.regime, 0)

    def playbook(self) -> str:
        """Regime nào thì đánh kiểu gì — phần dễ bị bỏ qua nhất."""
        return {
            Regime.TREND_UP: "Mua khi hoi ve EMA/value area. KHONG ban nguoc xu huong.",
            Regime.TREND_DOWN: "Ban khi hoi len khang cu. KHONG bat day.",
            Regime.RANGE: "Fade hai bien, chot nhanh o giua. Break trong range hay that bai.",
            Regime.HIGH_VOL: "Giam khoi luong, noi rong SL. De bi quet stop.",
            Regime.SQUEEZE: "Cho bung. Dat lenh cho hai chieu, dung doan huong truoc.",
        }[self.regime]


def detect(df: pd.DataFrame) -> RegimeRead:
    """Nhận diện regime từ nến khung cao (khuyến nghị dùng 4h hoặc 1d)."""
    reasons: list[str] = []
    if len(df) < 60:
        return RegimeRead(Regime.RANGE, 0.2, 0, 50, 0, 0,
                          ["Khong du nen de ket luan regime."])

    close = df["close"]
    adx_s, di_p, di_m = ta.adx(df)
    adx_v = ta.last(adx_s, 0.0)
    dip, dim = ta.last(di_p, 0.0), ta.last(di_m, 0.0)

    e20, e50, e200 = (ta.last(ta.ema(close, n)) for n in (20, 50, 200))
    px = float(close.iloc[-1])

    stack = 0
    if e20 > e50 > e200:
        stack = 1
    elif e20 < e50 < e200:
        stack = -1

    # Bề rộng Bollinger hiện tại đứng ở phân vị nào của 1 năm gần
    bw = ta.bb_width(close)
    bw_now = ta.last(bw, 0.0)
    tail = bw.dropna().tail(min(len(bw.dropna()), 500))
    bw_pct = float((tail < bw_now).mean() * 100) if len(tail) else 50.0

    atr_v = ta.last(ta.atr(df), 0.0)
    atr_pct = atr_v / px * 100 if px else 0.0
    atr_series = (ta.atr(df) / close * 100).dropna()
    atr_hist_pct = float((atr_series.tail(500) < atr_pct).mean() * 100) if len(atr_series) else 50.0

    squeeze = bool(ta.squeeze_on(df).iloc[-1]) if len(df) > 25 else False

    # --- xếp hạng theo thứ tự ưu tiên ---
    # Nén biến động xét trước: nó cấm mọi lối đánh đoán hướng.
    if squeeze and bw_pct < 25:
        reasons.append(f"Bollinger nam trong Keltner, be rong o phan vi {bw_pct:.0f}% (thap).")
        return RegimeRead(Regime.SQUEEZE, 0.75, adx_v, bw_pct, stack, atr_pct, reasons)

    # Biến động cực cao làm mọi SL thông thường thành vô nghĩa.
    if atr_hist_pct > 90:
        reasons.append(f"ATR/gia = {atr_pct:.2f}%, cao hon {atr_hist_pct:.0f}% lich su.")
        return RegimeRead(Regime.HIGH_VOL, 0.8, adx_v, bw_pct, stack, atr_pct, reasons)

    if adx_v >= 25 and stack != 0:
        up = stack > 0 and dip > dim
        dn = stack < 0 and dim > dip
        if up or dn:
            conf = min(1.0, 0.45 + (adx_v - 25) / 50 + abs(dip - dim) / 100)
            reasons.append(f"ADX={adx_v:.1f} (>25), EMA xep {'tang' if up else 'giam'}, "
                           f"DI+{dip:.0f}/DI-{dim:.0f}.")
            reasons.append(f"Gia {'tren' if px > e50 else 'duoi'} EMA50 ({e50:.2f}).")
            return RegimeRead(Regime.TREND_UP if up else Regime.TREND_DOWN,
                              round(conf, 2), adx_v, bw_pct, stack, atr_pct, reasons)

    reasons.append(f"ADX={adx_v:.1f} chua du manh hoac EMA khong xep hang (stack={stack}).")
    conf = 0.5 + (25 - min(adx_v, 25)) / 100
    return RegimeRead(Regime.RANGE, round(conf, 2), adx_v, bw_pct, stack, atr_pct, reasons)
