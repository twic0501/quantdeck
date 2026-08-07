"""Deterministic market/data/news/model-disagreement noise assessment."""

from __future__ import annotations

import math
import statistics
from datetime import datetime, timezone
from typing import Any

from qd.core.config import get_config
from qd.studio.models import NoiseAssessment, NoiseLabel, TickV1


def _clamp(value: float) -> float:
    return max(0.0, min(100.0, float(value)))


def _market_noise(ticks: list[TickV1]) -> tuple[float, list[str]]:
    if len(ticks) < 20:
        return 70.0, [f"Chỉ có {len(ticks)} tick, chưa đủ mẫu vi cấu trúc"]
    sample = ticks[-300:]
    prices = [t.mid for t in sample]
    spreads = [t.spread for t in sample]
    moves = [prices[i] - prices[i - 1] for i in range(1, len(prices))]
    path = sum(abs(x) for x in moves)
    efficiency = abs(prices[-1] - prices[0]) / path if path else 0.0
    nonzero = [1 if x > 0 else -1 for x in moves if x]
    if nonzero:
        p = nonzero.count(1) / len(nonzero)
        entropy = 0.0
        for x in (p, 1 - p):
            if x:
                entropy -= x * math.log2(x)
    else:
        entropy = 1.0
    spread_med = statistics.median(spreads) or 1e-9
    spread_ratio = spreads[-1] / spread_med
    reversals = sum(1 for a, b in zip(nonzero, nonzero[1:]) if a != b)
    reversal_rate = reversals / max(1, len(nonzero) - 1)
    score = 45 * (1 - efficiency) + 25 * entropy + 20 * min(1, reversal_rate / .65)
    if spread_ratio > 1.5:
        score += min(25, (spread_ratio - 1) * 20)
    evidence = [
        f"Hiệu suất chuyển động {efficiency:.0%} (thấp = giá đi zích-zắc)",
        f"Entropy hướng tick {entropy:.2f}, đảo chiều {reversal_rate:.0%}",
        f"Spread hiện tại bằng {spread_ratio:.2f} lần trung vị {len(sample)} tick",
    ]
    return _clamp(score), evidence


def _news_noise(events: list[Any]) -> tuple[float, list[str]]:
    if not events:
        return 15.0, ["Chưa có sự kiện tin mới được xác nhận"]
    recent = events[:20]
    contradictions = sum(int(getattr(e, "contradictions", 0) if not isinstance(e, dict)
                             else e.get("contradictions", 0)) for e in recent)
    unconfirmed = 0
    high = 0
    for e in recent:
        impact = e.impact if not isinstance(e, dict) else e.get("impact", {})
        direction = getattr(impact, "direction", None) if not isinstance(impact, dict) else impact.get("direction")
        direction = getattr(direction, "value", direction)
        score = getattr(impact, "score", 0) if not isinstance(impact, dict) else impact.get("score", 0)
        if direction == "unconfirmed":
            unconfirmed += 1
        if abs(float(score or 0)) >= 65:
            high += 1
    score = min(100, 15 + contradictions * 12 + unconfirmed * 10 + high * 15)
    return score, [f"{unconfirmed} sự kiện chưa xác nhận, {contradictions} mâu thuẫn, {high} tác động cao"]


def assess_noise(ticks: list[TickV1], news_events: list[Any] | None = None,
                 signal_votes: list[float] | None = None, sequence_gaps: int = 0,
                 writer_drops: int = 0, now: datetime | None = None) -> NoiseAssessment:
    now = now or datetime.now(timezone.utc)
    market, market_ev = _market_noise(ticks)
    missing = not ticks
    stale = (now - ticks[-1].received_at).total_seconds() if ticks else float("inf")
    data = min(100.0, sequence_gaps * 2 + writer_drops * 5)
    data_ev = [f"Gap sequence {sequence_gaps}, tick ghi đĩa bị bỏ {writer_drops}"]
    if stale > get_config().mt5.stale_seconds:
        data = max(data, 80)
        data_ev.append(f"Tick cuối đã cũ {stale:.1f} giây")
        missing = True
    news, news_ev = _news_noise(news_events or [])
    votes = [max(-1.0, min(1.0, float(x))) for x in (signal_votes or [])]
    disagreement = statistics.pstdev(votes) * 100 if len(votes) > 1 else 10.0
    disagree_ev = [f"Độ phân tán {len(votes)} thuật toán: {disagreement:.1f}/100"]
    overall = max(market, data, news, disagreement)
    if missing or len(ticks) < 3:
        label = NoiseLabel.MISSING
    elif overall >= 65:
        label = NoiseLabel.DANGEROUS
    elif overall >= 30:
        label = NoiseLabel.NOISY
    else:
        label = NoiseLabel.CLEAN
    confidence = min(1.0, len(ticks) / 100) * (0.6 + min(len(news_events or []), 5) * .08)
    return NoiseAssessment(
        market=round(market, 1), data=round(data, 1), news=round(news, 1),
        disagreement=round(disagreement, 1), overall=round(overall, 1), label=label,
        evidence=(market_ev + data_ev + news_ev + disagree_ev),
        confidence=round(min(1.0, confidence), 2), at=now,
    )
