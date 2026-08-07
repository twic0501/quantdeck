"""Daily/regime-change arena scheduling and paper champion evaluation."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from qd.analysis.regime import detect
from qd.arena import get_arena
from qd.core.config import get_config
from qd.data.providers import ohlcv
from qd.data.symbols import resolve
from qd.studio.models import AuditEvent
from qd.studio.store import (append_audit, list_paper_orders, list_strategies,
                             update_strategy_status)


class ArenaScheduler:
    def __init__(self, noise, news):
        self.noise = noise
        self.news = news
        self.running = False
        self.task: asyncio.Task | None = None
        self.last_day = datetime.now(timezone.utc).date()
        self.last_regime: str | None = None

    async def _stable_regime(self) -> str | None:
        df = await asyncio.to_thread(ohlcv, resolve("XAUUSD"), "4h")
        if len(df) < 100:
            return None
        reads = [detect(df.iloc[:len(df) - offset]) for offset in (2, 1, 0)]
        if len({r.regime.value for r in reads}) == 1 and min(r.confidence for r in reads) >= .75:
            return reads[-1].regime.value
        return None

    async def _run_arena(self, trigger: str) -> None:
        try:
            df = await asyncio.to_thread(ohlcv, resolve("XAUUSD"), "1h")
            spec, report = await asyncio.to_thread(get_arena().run, df, self.noise(), self.news())
            append_audit(AuditEvent("arena.scheduled", {"trigger": trigger,
                "strategy_id": spec.id, "passed": report.passed}, actor="arena-scheduler"))
        except Exception as exc:
            append_audit(AuditEvent("arena.schedule_error", {"trigger": trigger,
                         "error": str(exc)[:300]}, actor="arena-scheduler"))

    def evaluate_champions(self) -> None:
        cfg = get_config().arena
        orders = list_paper_orders(10_000)
        now = datetime.now(timezone.utc)
        for strategy in (s for s in list_strategies() if s.get("status") == "paper"):
            closed = [o for o in orders if o.get("strategy_id") == strategy["id"] and
                      o.get("status") == "closed" and o.get("pnl_r") is not None]
            opened = [parse for parse in (o.get("opened_at") for o in closed) if parse]
            if len(closed) < cfg.paper_min_trades or not opened:
                continue
            first = datetime.fromisoformat(min(opened).replace("Z", "+00:00"))
            if (now - first).days < cfg.paper_min_days:
                continue
            if sum(float(o["pnl_r"]) for o in closed) / len(closed) <= 0:
                continue
            update_strategy_status(strategy["id"], "champion")
            append_audit(AuditEvent("arena.champion", {"strategy_id": strategy["id"],
                         "trades": len(closed)}, actor="risk-judge"))

    async def run(self) -> None:
        self.running = True
        while self.running:
            now = datetime.now(timezone.utc)
            if now.date() != self.last_day:
                self.last_day = now.date()
                await self._run_arena("daily")
                await asyncio.to_thread(self.evaluate_champions)
            try:
                regime = await self._stable_regime()
                if self.last_regime is None:
                    self.last_regime = regime
                elif regime and regime != self.last_regime:
                    self.last_regime = regime
                    await self._run_arena("regime_change")
            except Exception as exc:
                append_audit(AuditEvent("arena.regime_error", {"error": str(exc)[:200]},
                                        actor="arena-scheduler"))
            await asyncio.sleep(300)

    def start(self) -> None:
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self.run(), name="arena-scheduler")

    async def stop(self) -> None:
        self.running = False
        if self.task:
            self.task.cancel()
            try: await self.task
            except asyncio.CancelledError: pass
            self.task = None
