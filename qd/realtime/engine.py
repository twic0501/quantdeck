"""In-memory market engine with bounded fan-out and latency instrumentation."""

from __future__ import annotations

import asyncio
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any, Callable

from qd.core.config import get_config
from qd.realtime.bars import BarAggregator
from qd.realtime.storage import TickParquetWriter
from qd.studio.models import AuditEvent, MarketSnapshot, NoiseAssessment, TickV1
from qd.studio.store import append_audit


class RealtimeEngine:
    def __init__(self, ring_size: int | None = None, persist_ticks: bool = True):
        cfg = get_config()
        self.ticks: deque[TickV1] = deque(maxlen=ring_size or cfg.studio.ring_size)
        self.bars = BarAggregator()
        self.writer = TickParquetWriter() if persist_ticks else None
        self.listeners: set[asyncio.Queue] = set()
        self.signal_votes: list[float] = []
        self.news_events: list[Any] = []
        self.noise: NoiseAssessment | None = None
        self.last_seq = 0
        self.sequence_gaps = 0
        self.out_of_order = 0
        self.latencies_ms: deque[float] = deque(maxlen=10_000)
        self.on_tick: list[Callable[[TickV1, NoiseAssessment], Any]] = []
        self.on_bar: list[Callable[[Any, list[Any], NoiseAssessment], Any]] = []
        self._news_baselines: dict[str, float] = {}
        self._news_reactions_done: set[tuple[str, str]] = set()

    def start(self) -> None:
        if self.writer:
            self.writer.start()

    async def stop(self) -> None:
        if self.writer:
            await self.writer.stop()

    async def process(self, tick: TickV1) -> MarketSnapshot:
        started = time.perf_counter_ns()
        if self.last_seq and tick.seq:
            if tick.seq <= self.last_seq:
                self.out_of_order += 1
            elif tick.seq > self.last_seq + 1:
                self.sequence_gaps += tick.seq - self.last_seq - 1
        self.last_seq = max(self.last_seq, tick.seq)
        self.ticks.append(tick)
        closed_bars = self.bars.update(tick)
        if self.writer:
            self.writer.submit(tick)
        self._update_news_reactions(tick)

        from qd.analysis.noise import assess_noise
        # Noise uses a bounded microstructure window; runtime stays O(1) as the
        # 90-day ring grows.
        recent_ticks = list(self.ticks)[-300:]
        self.noise = assess_noise(
            recent_ticks, self.news_events, self.signal_votes,
            sequence_gaps=self.sequence_gaps,
            writer_drops=self.writer.dropped if self.writer else 0,
        )
        for callback in self.on_tick:
            result = callback(tick, self.noise)
            if asyncio.iscoroutine(result):
                await result
        for bar in closed_bars:
            for callback in self.on_bar:
                result = callback(bar, [], self.noise)
                if asyncio.iscoroutine(result):
                    await result

        snapshot = self.snapshot()
        latency = (time.perf_counter_ns() - started) / 1_000_000
        self.latencies_ms.append(latency)
        await self._publish({"type": "snapshot", "data": snapshot.to_dict(),
                             "engine_latency_ms": round(latency, 3)})
        return snapshot

    def _update_news_reactions(self, tick: TickV1) -> None:
        """Attach causal post-ingest returns; never uses published_at/look-ahead."""
        from qd.studio.store import save_news_event
        for event in self.news_events[:100]:
            if tick.received_at < event.first_ingested_at:
                continue
            baseline = self._news_baselines.setdefault(event.id, tick.mid)
            elapsed = (tick.received_at - event.first_ingested_at).total_seconds()
            for label, seconds in (("1m", 60), ("5m", 300), ("15m", 900)):
                key = (event.id, label)
                if elapsed >= seconds and key not in self._news_reactions_done:
                    event.price_reaction[label] = round((tick.mid / baseline - 1) * 100, 5)
                    self._news_reactions_done.add(key)
                    # Threshold transitions are rare; persistence is dispatched
                    # off-path and never awaited by tick processing.
                    try:
                        asyncio.get_running_loop().run_in_executor(None, save_news_event, event)
                    except RuntimeError:
                        pass

    def snapshot(self) -> MarketSnapshot:
        tick = self.ticks[-1] if self.ticks else None
        stale = True
        if tick:
            stale = (datetime.now(timezone.utc) - tick.received_at).total_seconds() > get_config().mt5.stale_seconds
        return MarketSnapshot(
            symbol=tick.symbol if tick else get_config().primary_symbol,
            bid=tick.bid if tick else None, ask=tick.ask if tick else None,
            spread=tick.spread if tick else None,
            last_tick_at=tick.received_at if tick else None,
            tick_count=len(self.ticks), bars=self.bars.snapshot(), noise=self.noise,
            feed_status="stale" if tick and stale else "live" if tick else "waiting",
        )

    def subscribe(self, maxsize: int = 2) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=maxsize)
        self.listeners.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self.listeners.discard(q)

    async def _publish(self, message: dict) -> None:
        for q in tuple(self.listeners):
            if q.full():
                try:
                    q.get_nowait()  # UI wants latest state, never backpressure ticks.
                except asyncio.QueueEmpty:
                    pass
            try:
                q.put_nowait(message)
            except asyncio.QueueFull:
                pass

    def latency_stats(self) -> dict[str, float | int]:
        values = sorted(self.latencies_ms)
        if not values:
            return {"samples": 0, "p50_ms": 0, "p99_ms": 0}
        at = lambda p: values[min(len(values) - 1, int((len(values) - 1) * p))]
        return {"samples": len(values), "p50_ms": round(at(.5), 3),
                "p99_ms": round(at(.99), 3), "max_ms": round(values[-1], 3),
                "sequence_gaps": self.sequence_gaps, "out_of_order": self.out_of_order,
                "writer_drops": self.writer.dropped if self.writer else 0}


_ENGINE: RealtimeEngine | None = None


def get_engine() -> RealtimeEngine:
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = RealtimeEngine()
    return _ENGINE
