"""Phiên giao dịch — với vàng, giờ trong ngày quyết định tính chất chuyển động.

Quy ước giờ UTC (vàng giao dịch gần như 24/5):
    Á       23:00 - 07:00   biên hẹp, hay tích luỹ, dễ tạo range cho London phá
    London  07:00 - 12:00   mở rộng biên, thường tạo hướng trong ngày
    Overlap 12:00 - 16:00   London + New York, thanh khoản đỉnh, biến động mạnh nhất
    NY      16:00 - 21:00   theo tin Mỹ, hay đảo chiều cuối phiên
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone

import pandas as pd

from qd.core.types import Session

# (giờ bắt đầu, giờ kết thúc) theo UTC
BOUNDS: dict[Session, tuple[int, int]] = {
    Session.ASIA: (23, 7),
    Session.LONDON: (7, 12),
    Session.OVERLAP: (12, 16),
    Session.NY: (16, 21),
}

# Đặc tính từng phiên với VÀNG — dùng để chấm điểm chất lượng thời điểm vào lệnh.
TRAITS: dict[Session, dict] = {
    Session.ASIA: {
        "liquidity": 0.35,
        "note": "Thanh khoan mong, bien hep. Break trong phien A that bai nhieu.",
        "breakout_ok": False,
    },
    Session.LONDON: {
        "liquidity": 0.85,
        "note": "Mo rong bien, thuong dinh huong ngay. Break co do tin cay cao.",
        "breakout_ok": True,
    },
    Session.OVERLAP: {
        "liquidity": 1.0,
        "note": "Thanh khoan dinh, spread hep nhat, chuyen dong manh nhat.",
        "breakout_ok": True,
    },
    Session.NY: {
        "liquidity": 0.75,
        "note": "Chay theo tin My. Hay dao chieu cuoi phien (thanh khoan rut).",
        "breakout_ok": True,
    },
    Session.OFF: {
        "liquidity": 0.15,
        "note": "Ngoai phien chinh. Spread rong, gia de bi keo bat thuong.",
        "breakout_ok": False,
    },
}


def session_at(ts: datetime) -> Session:
    """Phiên nào đang chạy tại thời điểm ts (UTC)."""
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    h = ts.astimezone(timezone.utc).hour
    for sess, (a, b) in BOUNDS.items():
        if a < b:
            if a <= h < b:
                return sess
        else:  # phiên vắt qua nửa đêm (phiên Á)
            if h >= a or h < b:
                return sess
    return Session.OFF


def current_session() -> Session:
    return session_at(datetime.now(timezone.utc))


def minutes_to_next_session(ts: datetime | None = None) -> tuple[Session, int]:
    """(Phiên kế tiếp, số phút còn lại). Dùng cho đồng hồ phiên ở Command Center."""
    ts = ts or datetime.now(timezone.utc)
    cur = session_at(ts)
    order = [Session.ASIA, Session.LONDON, Session.OVERLAP, Session.NY]
    starts = sorted({BOUNDS[s][0] for s in order})
    h, m = ts.hour, ts.minute
    for sh in starts:
        if sh > h or (sh == h and m == 0):
            delta = (sh - h) * 60 - m
            return session_at(ts.replace(hour=sh, minute=0)), max(delta, 0)
    # sang ngày hôm sau
    sh = starts[0]
    delta = (24 - h + sh) * 60 - m
    nxt = session_at((ts + timedelta(days=1)).replace(hour=sh, minute=0))
    return nxt, delta


def tag_sessions(df: pd.DataFrame) -> pd.Series:
    """Gắn nhãn phiên cho từng nến."""
    return pd.Series([session_at(t) for t in df.index], index=df.index)


@dataclass
class SessionRange:
    session: Session
    high: float
    low: float
    open: float
    close: float

    @property
    def width(self) -> float:
        return self.high - self.low


def session_ranges(df: pd.DataFrame, day: pd.Timestamp | None = None
                   ) -> dict[Session, SessionRange]:
    """Biên độ từng phiên của MỘT ngày. Biên phiên Á là mức tham chiếu kinh điển."""
    if df.empty:
        return {}
    idx = df.index
    target = (day or idx[-1]).date()
    sub = df[[d.date() == target for d in idx]]
    if sub.empty:
        return {}
    tags = tag_sessions(sub)
    out: dict[Session, SessionRange] = {}
    for sess in (Session.ASIA, Session.LONDON, Session.OVERLAP, Session.NY):
        part = sub[tags == sess]
        if part.empty:
            continue
        out[sess] = SessionRange(
            session=sess,
            high=float(part["high"].max()),
            low=float(part["low"].min()),
            open=float(part["open"].iloc[0]),
            close=float(part["close"].iloc[-1]),
        )
    return out
