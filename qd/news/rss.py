"""Lấy tin RSS và lọc theo mã đang xét."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import feedparser

from qd.data.http import plain
from qd.news.feeds import feeds_for, keywords_for
from qd.data.symbols import SymbolSpec

MAX_AGE_HOURS = 72


@dataclass
class NewsItem:
    title: str
    summary: str
    source: str
    url: str
    published: datetime | None
    source_weight: float = 1.0
    relevance: float = 0.0     # 0..1, khớp bao nhiêu từ khoá
    sentiment: float = 0.0     # -1..+1, điền ở bước sau
    impact: str = "thap"       # cao | vua | thap
    ingested_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def age_hours(self) -> float:
        if not self.published:
            return 999.0
        return (datetime.now(timezone.utc) - self.published).total_seconds() / 3600

    @property
    def text(self) -> str:
        return f"{self.title}. {self.summary}"


# Tin loại này làm giá chạy ngay lập tức -> Risk desk cần biết để chặn vào lệnh.
HIGH_IMPACT = re.compile(
    r"\b(fomc|fed|rate (cut|hike|decision)|cpi|inflation|nonfarm|payroll|nfp|"
    r"gdp|ppi|jobless|powell|central bank|war|sanction|tariff)\b", re.I)
MED_IMPACT = re.compile(
    r"\b(treasury|yield|dollar|etf|stimulus|deficit|opec|earnings|pmi|retail sales)\b", re.I)


def _parse_time(entry) -> datetime | None:
    for key in ("published_parsed", "updated_parsed"):
        v = getattr(entry, key, None)
        if v:
            try:
                return datetime(*v[:6], tzinfo=timezone.utc)
            except (TypeError, ValueError):
                continue
    return None


def _strip_html(s: str) -> str:
    return re.sub(r"<[^>]+>", " ", s or "").replace("&nbsp;", " ").strip()


def _has(term: str, blob: str) -> bool:
    """Khớp có ranh giới từ. Thiếu nó thì 'gold' khớp cả trong 'Goldman Sachs'."""
    return re.search(rf"(?<![a-z]){re.escape(term)}(?![a-z])", blob) is not None


def fetch_news(spec: SymbolSpec, limit: int = 30) -> list[NewsItem]:
    """Tin liên quan tới mã, sắp theo (độ liên quan x uy tín nguồn / tuổi tin).

    Nguồn đã đúng chủ đề (Google News theo truy vấn) thì nhận thẳng. Feed tạp
    thì phải qua luật: >=1 từ khoá CHÍNH, hoặc >=2 từ khoá PHỤ.
    """
    prim, sec = keywords_for(spec.canonical)
    cutoff = datetime.now(timezone.utc) - timedelta(hours=MAX_AGE_HOURS)
    out: list[NewsItem] = []
    seen: set[str] = set()

    for name, url, weight, on_topic in feeds_for(spec.canonical, spec.market):
        try:
            raw = plain().get_text(url)
        except Exception:  # noqa: BLE001 - một feed hỏng không chặn các feed khác
            continue
        for e in feedparser.parse(raw).entries[:40]:
            title = _strip_html(getattr(e, "title", ""))
            summary = _strip_html(getattr(e, "summary", ""))[:400]
            key = title.lower()[:90]
            if not title or key in seen:
                continue
            pub = _parse_time(e)
            # Feed có thể trả 200 mà nội dung đứng yên hàng năm -> chặn bằng tuổi.
            if pub and pub < cutoff:
                continue

            blob = f"{title} {summary}".lower()
            n_prim = sum(1 for k in prim if _has(k, blob))
            n_sec = sum(1 for k in sec if _has(k, blob))
            if on_topic:
                relevance = min(1.0, 0.6 + (n_prim * 2 + n_sec) / 6)
            else:
                if n_prim == 0 and n_sec < 2:
                    continue
                relevance = min(1.0, (n_prim * 2 + n_sec) / 4)

            seen.add(key)
            item = NewsItem(
                title=title, summary=summary, source=name,
                url=getattr(e, "link", ""), published=pub,
                source_weight=weight, relevance=relevance,
            )
            if HIGH_IMPACT.search(blob):
                item.impact = "cao"
            elif MED_IMPACT.search(blob):
                item.impact = "vua"
            out.append(item)

    # Ưu tiên tin mới: 24 giờ làm trọng số giảm còn một nửa.
    out.sort(key=lambda i: i.relevance * i.source_weight / (1 + i.age_hours / 24),
             reverse=True)
    return out[:limit]
