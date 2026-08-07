"""Evaluates promoted DSL strategies on closed bars and submits paper orders."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

import pandas as pd

from qd.analysis import indicators as ta
from qd.arena.dsl import signal_mask
from qd.data.providers import ohlcv
from qd.data.symbols import resolve
from qd.paper.engine import PaperEngine, PaperRejected
from qd.studio.models import (AuditEvent, Bar, NoiseAssessment, PaperOrder,
                              StrategySpec, parse_time)
from qd.studio.store import append_audit, list_strategies


def _restore(raw: dict[str, Any]) -> StrategySpec:
    keys = {"name", "direction", "timeframe", "entry", "exit", "risk", "news_filters",
            "id", "parent_id", "status", "created_at"}
    data = {k: v for k, v in raw.items() if k in keys}
    data["created_at"] = parse_time(data.get("created_at"))
    return StrategySpec(**data)


class PaperStrategyRunner:
    def __init__(self, paper: PaperEngine, news_events):
        self.paper = paper
        self.news_events = news_events
        self.strategies: dict[str, StrategySpec] = {}
        self.frames: dict[str, pd.DataFrame] = {}
        self.last_refresh = datetime.min.replace(tzinfo=timezone.utc)

    async def refresh(self, force: bool = False) -> None:
        if not force and (datetime.now(timezone.utc) - self.last_refresh).total_seconds() < 60:
            return
        records = await asyncio.to_thread(list_strategies)
        self.strategies = {s.id: s for s in (_restore(r) for r in records) if s.status == "paper"}
        for timeframe in {s.timeframe for s in self.strategies.values()}:
            if timeframe not in self.frames:
                self.frames[timeframe] = await asyncio.to_thread(ohlcv, resolve("XAUUSD"), timeframe)
        self.last_refresh = datetime.now(timezone.utc)

    async def on_bar(self, bar: Bar, history: list[Bar], noise: NoiseAssessment) -> None:
        await self.refresh()
        relevant = [s for s in self.strategies.values() if s.timeframe == bar.timeframe]
        if not relevant:
            return
        frame = self.frames.get(bar.timeframe, pd.DataFrame()).copy()
        row = pd.DataFrame([{"open": bar.open, "high": bar.high, "low": bar.low,
                             "close": bar.close, "volume": bar.volume}],
                           index=pd.DatetimeIndex([bar.start]))
        frame = pd.concat([frame, row])
        frame = frame[~frame.index.duplicated(keep="last")].sort_index().tail(5_000)
        self.frames[bar.timeframe] = frame
        for spec in relevant:
            if any(o.strategy_id == spec.id and o.status in {"pending", "open"}
                   for o in self.paper.orders.values()):
                continue
            if spec.news_filters.get("blackout", True) and noise.news >= 65:
                continue
            if noise.overall > float(spec.news_filters.get("max_noise", 64)):
                continue
            try:
                if not bool(signal_mask(frame, spec).iloc[-1]):
                    continue
                atr = float(ta.atr(frame).iloc[-1])
                tick = self.paper.last_tick
                if not tick or not atr or pd.isna(atr):
                    continue
                side = "sell" if spec.direction == "short" else "buy"
                entry = tick.ask if side == "buy" else tick.bid
                risk = atr * float(spec.risk["stop_atr"])
                rr = float(spec.risk["reward_risk"])
                order = PaperOrder(spec.id, side, "market", .01,
                                   entry - risk if side == "buy" else entry + risk,
                                   entry + risk * rr if side == "buy" else entry - risk * rr)
                self.paper.place(order, noise, self.news_events())
                append_audit(AuditEvent("paper.strategy_signal", {
                    "strategy_id": spec.id, "bar": bar.to_dict(), "order_id": order.id}, actor="paper-runner"))
            except (PaperRejected, ValueError, KeyError) as exc:
                append_audit(AuditEvent("paper.strategy_rejected", {
                    "strategy_id": spec.id, "reason": str(exc)}, actor="paper-runner"))
