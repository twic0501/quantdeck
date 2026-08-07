"""Batched Parquet tick writer, intentionally isolated from the hot path."""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path

from qd.core.config import DATA_DIR
from qd.studio.models import TickV1


class TickParquetWriter:
    def __init__(self, root: Path | None = None, batch_size: int = 1_000):
        self.root = root or DATA_DIR / "ticks"
        self.batch_size = batch_size
        self.queue: asyncio.Queue[TickV1 | None] = asyncio.Queue(maxsize=50_000)
        self.task: asyncio.Task | None = None
        self.dropped = 0

    def start(self) -> None:
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self.run(), name="tick-parquet-writer")

    def submit(self, tick: TickV1) -> None:
        try:
            self.queue.put_nowait(tick)
        except asyncio.QueueFull:
            self.dropped += 1

    async def stop(self) -> None:
        if self.task:
            await self.queue.put(None)
            await self.task
            self.task = None

    async def run(self) -> None:
        batch: list[TickV1] = []
        while True:
            try:
                item = await asyncio.wait_for(self.queue.get(), timeout=2.0)
            except asyncio.TimeoutError:
                item = None if False else "flush"
            if isinstance(item, TickV1):
                batch.append(item)
            if batch and (len(batch) >= self.batch_size or item in (None, "flush")):
                payload = batch
                batch = []
                await asyncio.to_thread(self._write, payload)
            if item is None:
                break

    def _write(self, ticks: list[TickV1]) -> None:
        if not ticks:
            return
        import pyarrow as pa
        import pyarrow.parquet as pq

        day = ticks[0].broker_ts
        folder = self.root / f"year={day:%Y}" / f"month={day:%m}" / f"day={day:%d}"
        folder.mkdir(parents=True, exist_ok=True)
        rows = [{
            "symbol": t.symbol, "seq": t.seq,
            "broker_ts": t.broker_ts, "received_at": t.received_at,
            "bid": t.bid, "ask": t.ask, "last": t.last,
            "volume": t.volume, "flags": t.flags,
        } for t in ticks]
        table = pa.Table.from_pylist(rows)
        pq.write_table(table, folder / f"ticks-{day:%H%M%S}-{uuid.uuid4().hex[:8]}.parquet",
                       compression="zstd")
