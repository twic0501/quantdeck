from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from qd.analysis.noise import assess_noise
from qd.realtime.bars import BarAggregator
from qd.realtime.engine import RealtimeEngine
from qd.studio.models import NoiseLabel, TickV1


def tick(seq: int, px: float = 4400, ms: int = 0) -> TickV1:
    ts = datetime(2026, 8, 7, 10, 0, tzinfo=timezone.utc) + timedelta(milliseconds=ms)
    return TickV1("XAUUSD", px, px + .2, ts, seq=seq, received_at=ts)


def test_tick_validation_and_bar_aggregation():
    try:
        TickV1("XAUUSD", 2, 1, datetime.now(timezone.utc))
        assert False, "invalid spread accepted"
    except ValueError:
        pass
    agg = BarAggregator()
    agg.update(tick(1, 4400, 0))
    agg.update(tick(2, 4402, 500))
    closed = agg.update(tick(3, 4399, 1100))
    one_second = next(x for x in closed if x.timeframe == "1s")
    assert one_second.open == 4400.1
    assert one_second.high == 4402.1
    assert one_second.ticks == 2


def test_noise_is_deterministic_and_reports_sequence_data():
    ticks = [tick(i, 4400 + ((i % 2) * .2), i * 10) for i in range(1, 101)]
    a = assess_noise(ticks, sequence_gaps=3, now=ticks[-1].received_at)
    b = assess_noise(ticks, sequence_gaps=3, now=ticks[-1].received_at)
    assert a.to_dict() == b.to_dict()
    assert a.market >= 65
    assert a.data == 6


def test_engine_replay_and_latency():
    async def run():
        engine = RealtimeEngine(persist_ticks=False)
        base = datetime.now(timezone.utc)
        for i in range(1, 1001):
            px = 4400 + i * .001
            await engine.process(TickV1("XAUUSD", px, px + .1,
                                base + timedelta(milliseconds=i), seq=i))
        return engine
    a = asyncio.run(run())
    assert a.snapshot().tick_count == 1000
    assert a.latency_stats()["p99_ms"] < 10
    assert a.sequence_gaps == 0
