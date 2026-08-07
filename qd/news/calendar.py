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
import re
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from html import unescape
from pathlib import Path
from zoneinfo import ZoneInfo

from qd.core.types import Market
from qd.core.config import CACHE_DIR, get_config
from qd.data.http import plain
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
    source: str = "fallback"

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


def _cached_text(name: str, url: str, ttl_hours: int = 12) -> str:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = CACHE_DIR / name
    now = datetime.now(timezone.utc).timestamp()
    if path.exists() and now - path.stat().st_mtime < ttl_hours * 3600:
        return path.read_text(encoding="utf-8")
    try:
        text = plain().get_text(url)
        path.write_text(text, encoding="utf-8")
        return text
    except Exception:
        return path.read_text(encoding="utf-8") if path.exists() else ""


def _bls_official() -> list[Event]:
    """Parse the official BLS iCalendar; empty means caller must use fallback."""
    raw = _cached_text("bls-release-calendar.ics",
                       "https://www.bls.gov/schedule/news_release/bls.ics", 24)
    if not raw:
        return []
    raw = re.sub(r"\r?\n[ \t]", "", raw)  # iCalendar folded lines
    eastern = ZoneInfo("America/New_York")
    out: list[Event] = []
    for block in re.findall(r"BEGIN:VEVENT(.*?)END:VEVENT", raw, re.S):
        dtm = re.search(r"DTSTART(?:;[^:]*)?:(\d{8}T\d{6})", block)
        summary = re.search(r"SUMMARY:(.+)", block)
        if not dtm or not summary:
            continue
        title = summary.group(1).strip().replace("\\,", ",")
        low = title.lower()
        if "consumer price index" in low:
            name, impact = "CPI - Lam phat My", "cao"
        elif "employment situation" in low:
            name, impact = "NFP - Bang luong phi nong nghiep My", "cao"
        elif "producer price index" in low:
            name, impact = "PPI - Chi so gia san xuat My", "cao"
        else:
            continue
        local = datetime.strptime(dtm.group(1), "%Y%m%dT%H%M%S").replace(tzinfo=eastern)
        out.append(Event(name, local.astimezone(timezone.utc), impact,
                         "Lich cong bo chinh thuc cua BLS.", "bls.gov"))
    return out


def _bea_official() -> list[Event]:
    """Extract national PCE releases from BEA's server-rendered schedule."""
    raw = _cached_text("bea-release-schedule.html",
                       "https://www.bea.gov/news/schedule/full", 12)
    if not raw:
        return []
    year_m = re.search(r"<th[^>]*>Year\s+(\d{4})</th>", raw, re.I)
    year = int(year_m.group(1)) if year_m else datetime.now().year
    eastern = ZoneInfo("America/New_York")
    out: list[Event] = []
    rows = re.findall(r"<tr class=\"scheduled-releases-type-press\">(.*?)</tr>", raw, re.S)
    for row in rows:
        if not re.search(r"Personal Income and Outlays", row, re.I):
            continue
        dm = re.search(r'<div class="release-date">([^<]+)</div>', row)
        tm = re.search(r'<small class="text-muted">([^<]+)</small>', row)
        if not dm or not tm:
            continue
        try:
            local = datetime.strptime(f"{dm.group(1)} {year} {tm.group(1)}",
                                      "%B %d %Y %I:%M %p").replace(tzinfo=eastern)
        except ValueError:
            continue
        out.append(Event("PCE - Chi so gia tieu dung ca nhan My",
                         local.astimezone(timezone.utc), "cao",
                         "Lich cong bo chinh thuc cua BEA.", "bea.gov"))
    return out


def upcoming_events(spec: SymbolSpec, days: int = 14) -> list[Event]:
    """Sự kiện trong `days` ngày tới, có ảnh hưởng tới mã đang xét."""
    macro_markets = (Market.COMMODITY, Market.FOREX, Market.INDEX, Market.US_STOCK)
    if spec.market not in macro_markets:
        return []

    now = datetime.now(timezone.utc)
    end = now + timedelta(days=days)
    evs: list[Event] = _bls_official() + _bea_official()

    m_cursor = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    for _ in range(3):  # tháng này + 2 tháng tới
        y, m = m_cursor.year, m_cursor.month
        last_day = pycal.monthrange(y, m)[1]

        # Only use deterministic approximations when the official BLS calendar
        # is unavailable. The source is explicit so UI never presents it as exact.
        if not any(e.source == "bls.gov" and e.when.year == y and e.when.month == m for e in evs):
            evs.append(Event("NFP - Bang luong phi nong nghiep My",
                             _at(_first_friday(y, m), 12, 30), "cao",
                             "Ngay uoc luong; BLS calendar dang khong truy cap duoc."))
            evs.append(Event("CPI - Lam phat My",
                             _at(datetime(y, m, min(12, last_day), tzinfo=timezone.utc), 12, 30),
                             "cao", "Ngay uoc luong; can doi chieu BLS."))
            evs.append(Event("PPI - Chi so gia san xuat My",
                             _at(datetime(y, m, min(15, last_day), tzinfo=timezone.utc), 12, 30),
                             "vua", "Ngay uoc luong; can doi chieu BLS."))

        m_cursor = (m_cursor + timedelta(days=32)).replace(day=1)

    for (y, m, d) in FOMC_DATES_2026:
        evs.append(Event("FOMC - Quyet dinh lai suat Fed",
                         _at(datetime(y, m, d, tzinfo=timezone.utc), 18, 0), "cao",
                         "Su kien tac dong manh nhat len vang. Nen dung giao dich quanh moc nay.",
                         "federalreserve.gov"))

    # Include the just-released window so Risk can enforce the post-event pause.
    recent_start = now - timedelta(minutes=get_config().news.blackout_after_minutes)
    fut = [e for e in evs if recent_start <= e.when <= end]
    return sorted(fut, key=lambda e: e.when)


def nearest_high_impact(spec: SymbolSpec) -> Event | None:
    evs = [e for e in upcoming_events(spec, days=7) if e.impact == "cao"]
    return evs[0] if evs else None
