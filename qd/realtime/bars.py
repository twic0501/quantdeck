"""Incremental multi-timeframe bars; no pandas work occurs on the tick path."""

from __future__ import annotations

from collections import deque
from datetime import datetime, timezone

from qd.studio.models import Bar, TickV1

TIMEFRAMES = {"1s": 1, "1m": 60, "5m": 300, "15m": 900, "1h": 3600, "4h": 14400}


def bucket_start(ts: datetime, seconds: int) -> datetime:
    epoch = int(ts.timestamp())
    return datetime.fromtimestamp(epoch - epoch % seconds, timezone.utc)


class BarAggregator:
    def __init__(self, history_size: int = 5_000):
        self.current: dict[str, Bar] = {}
        self.completed = {tf: deque(maxlen=history_size) for tf in TIMEFRAMES}

    def update(self, tick: TickV1) -> list[Bar]:
        closed: list[Bar] = []
        px = tick.mid
        for tf, seconds in TIMEFRAMES.items():
            start = bucket_start(tick.broker_ts, seconds)
            bar = self.current.get(tf)
            if bar is None or start > bar.start:
                if bar is not None:
                    self.completed[tf].append(bar)
                    closed.append(bar)
                self.current[tf] = Bar(
                    symbol=tick.symbol, timeframe=tf, start=start,
                    open=px, high=px, low=px, close=px,
                    volume=tick.volume, ticks=1, spread_mean=tick.spread,
                )
                continue
            # Ignore out-of-order ticks for OHLC mutation, but the engine still audits them.
            if start < bar.start:
                continue
            bar.high = max(bar.high, px)
            bar.low = min(bar.low, px)
            bar.close = px
            bar.volume += tick.volume
            bar.spread_mean += (tick.spread - bar.spread_mean) / (bar.ticks + 1)
            bar.ticks += 1
        return closed

    def snapshot(self) -> dict[str, dict]:
        return {tf: bar.to_dict() for tf, bar in self.current.items()}
