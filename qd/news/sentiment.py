"""Chấm sắc thái tin bằng từ điển — TẤT ĐỊNH, không gọi LLM.

Vì sao không để LLM chấm điểm: cùng một tin, model local chấm mỗi lần một khác,
nên điểm không so sánh được giữa các lần và không backtest được. LLM có việc
riêng của nó ở `llm/devil.py` — diễn giải và phản biện, không bỏ phiếu.

Điểm quy chiếu theo TÀI SẢN, không theo "tốt/xấu" chung chung. Với vàng:
lạm phát tăng, căng thẳng địa chính trị, Fed hạ lãi suất -> TỐT cho vàng.
"""

from __future__ import annotations

import re

from qd.news.rss import NewsItem

# (regex, điểm) — điểm dương = tốt cho tài sản trú ẩn/vàng
GOLD_BULL = [
    (r"\b(rate cut|cut rates|dovish|easing|lower rates)\b", 0.8),
    (r"\b(inflation (rises|surges|jumps|accelerat)|hot inflation|cpi (beat|rises))\b", 0.7),
    (r"\b(safe haven|haven demand|flight to safety)\b", 0.8),
    (r"\b(war|conflict|attack|escalat|sanction|tension|strike[sd]? on)\b", 0.6),
    (r"\b(weak(er|ens)? dollar|dollar (falls|slips|drops|weakens))\b", 0.7),
    (r"\b(central bank(s)? (buy|purchas|add))\b", 0.7),
    (r"\b(etf inflow|inflows into gold|gold demand (rises|surges))\b", 0.6),
    (r"\b(recession|slowdown|downgrade|default)\b", 0.4),
    (r"\b(gold (rises|surges|climbs|jumps|rallies|gains|hits record|higher))\b", 0.5),
    (r"\b(record high|all-time high)\b", 0.4),
]

GOLD_BEAR = [
    (r"\b(rate hike|hike rates|hawkish|tighten(ing)?|higher for longer)\b", -0.8),
    (r"\b(strong(er)? dollar|dollar (rises|surges|climbs|strengthens))\b", -0.7),
    (r"\b(yields? (rise|surge|climb|jump)|higher yields)\b", -0.6),
    (r"\b(inflation (cools|eases|slows)|cpi (miss|falls))\b", -0.5),
    (r"\b(risk[- ]on|equities rally|stocks surge)\b", -0.4),
    (r"\b(etf outflow|outflows from gold|gold demand (falls|drops))\b", -0.6),
    (r"\b(gold (falls|drops|slips|declines|retreats|lower|sinks))\b", -0.5),
    (r"\b(profit[- ]taking|correction)\b", -0.3),
]

GENERIC_BULL = [
    (r"\b(surge|rally|jump|soar|gain|beat|upgrade|bullish|record high|inflow)\b", 0.5),
    (r"\b(approve|adopt|partnership|breakthrough)\b", 0.4),
]
GENERIC_BEAR = [
    (r"\b(plunge|crash|slump|tumble|drop|fall|miss|downgrade|bearish|outflow)\b", -0.5),
    (r"\b(ban|lawsuit|hack|fraud|investigation|halt)\b", -0.6),
]


def _rules(canonical: str):
    if canonical in ("XAUUSD", "XAGUSD"):
        return GOLD_BULL + GOLD_BEAR
    if canonical == "DXY":
        # DXY chạy ngược vàng gần như hoàn toàn -> lật dấu bộ luật vàng
        return [(p, -s) for p, s in (GOLD_BULL + GOLD_BEAR)]
    return GENERIC_BULL + GENERIC_BEAR


def score_item(item: NewsItem, canonical: str) -> float:
    """Sắc thái một tin, -1..+1."""
    blob = item.text.lower()
    total = 0.0
    for pat, val in _rules(canonical):
        if re.search(pat, blob):
            total += val
    return max(-1.0, min(1.0, total))


def score_all(items: list[NewsItem], canonical: str) -> tuple[float, list[NewsItem]]:
    """(Sắc thái tổng hợp, danh sách tin đã điền điểm).

    Tổng hợp có trọng số: tin mới, đúng chủ đề, nguồn uy tín thì nói to hơn.
    """
    if not items:
        return 0.0, []
    num = den = 0.0
    for it in items:
        it.sentiment = score_item(it, canonical)
        w = it.relevance * it.source_weight / (1 + it.age_hours / 24)
        if it.impact == "cao":
            w *= 1.6
        elif it.impact == "vua":
            w *= 1.2
        num += it.sentiment * w
        den += w
    return (num / den if den else 0.0), items
