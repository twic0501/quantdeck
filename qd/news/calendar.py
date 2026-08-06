"""Lịch sự kiện vĩ mô tác động cao.

Không có nguồn lịch miễn phí nào ổn định và không chặn bot, nên dùng cách bền
hơn: suy ra lịch từ QUY LUẬT công bố của các cơ quan thống kê Mỹ. Các mốc này
cố định nhiều năm nay:

    NFP  - thứ Sáu đầu tiên của tháng, 12:30 UTC
    CPI  - khoảng ngày 10-15, 12:30 UTC
    FOMC - 8 cuộc họp/năm, thông báo 18:00 UTC (ngày lấy từ bảng dưới)
    PPI  - vài ngày sau CPI, 12:30 UTC

Ngày FOMC là dữ liệu cứng, phải cập nhật tay mỗi năm — đổi lại nó không bao giờ
hỏng vì nguồn ngoài thay đổi. Vàng phản ứng mạnh nhất với đúng bốn loại tin này.
"""

from __future__ import annotations

import calendar as pycal
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone

from qd.core.types import Market
from qd.data.symbols import SymbolSpec

# Lịch họp FOMC — cập nhật tay hằng năm từ federalreserve.gov.
FOMC_DATES_2026 = [
    (2026, 1, 28), (2026, 3, 18), (2026, 4, 29), (2026, 6, 17),
    (2026, 7, 29), (2026, 9, 16), (2026, 11, 4), (2026, 12, 16),
]


@dataclass
class Event:
    name: str
    when: datetime
    impact: str            # cao | vua
    note: str = ""

    @property
    def minutes_away(self) -> float:
        return (self.when - datetime.now(timezone.utc)).total_seconds() / 60

    @property
    def is_past(self) -> bool:
        return self.minutes_away < 0


def _first_friday(y: int, m: int) -> datetime:
    for d in range(1, 8):
        dt = datetime(y, m, d, tzinfo=timezone.utc)
        if dt.weekday() == 4:
            return dt
    return datetime(y, m, 1, tzinfo=timezone.utc)


def _at(d: datetime, hh: int, mm: int) -> datetime:
    return d.replace(hour=hh, minute=mm, second=0, microsecond=0)


def upcoming_events(spec: SymbolSpec, days: int = 14) -> list[Event]:
    """Sự kiện trong `days` ngày tới, có ảnh hưởng tới mã đang xét."""
    macro_markets = (Market.COMMODITY, Market.FOREX, Market.INDEX, Market.US_STOCK)
    if spec.market not in macro_markets:
        return []

    now = datetime.now(timezone.utc)
    end = now + timedelta(days=days)
    evs: list[Event] = []

    m_cursor = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    for _ in range(3):  # tháng này + 2 tháng tới
        y, m = m_cursor.year, m_cursor.month
        last_day = pycal.monthrange(y, m)[1]

        evs.append(Event("NFP - Bang luong phi nong nghiep My",
                         _at(_first_friday(y, m), 12, 30), "cao",
                         "Vang bien dong manh nhat trong 15 phut dau."))
        evs.append(Event("CPI - Lam phat My",
                         _at(datetime(y, m, min(12, last_day), tzinfo=timezone.utc), 12, 30),
                         "cao", "CPI cao -> ky vong lai suat tang -> ap luc len vang."))
        evs.append(Event("PPI - Chi so gia san xuat My",
                         _at(datetime(y, m, min(15, last_day), tzinfo=timezone.utc), 12, 30),
                         "vua"))

        m_cursor = (m_cursor + timedelta(days=32)).replace(day=1)

    for (y, m, d) in FOMC_DATES_2026:
        evs.append(Event("FOMC - Quyet dinh lai suat Fed",
                         _at(datetime(y, m, d, tzinfo=timezone.utc), 18, 0), "cao",
                         "Su kien tac dong manh nhat len vang. Nen dung giao dich quanh moc nay."))

    fut = [e for e in evs if now <= e.when <= end]
    return sorted(fut, key=lambda e: e.when)


def nearest_high_impact(spec: SymbolSpec) -> Event | None:
    evs = [e for e in upcoming_events(spec, days=7) if e.impact == "cao"]
    return evs[0] if evs else None
