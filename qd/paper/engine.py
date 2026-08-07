"""Paper execution using executable bid/ask prices and hard safety guards."""

from __future__ import annotations

from datetime import datetime, timezone

from qd.core.config import get_config
from qd.studio.models import (AuditEvent, NewsEvent, NoiseAssessment, NoiseLabel,
                              PaperOrder, TickV1)
from qd.studio.store import append_audit, save_paper_order


class PaperRejected(ValueError):
    pass


class PaperEngine:
    def __init__(self):
        self.orders: dict[str, PaperOrder] = {}
        self.last_tick: TickV1 | None = None

    @property
    def open_orders(self) -> list[PaperOrder]:
        return [o for o in self.orders.values() if o.status in {"pending", "open"}]

    def place(self, order: PaperOrder, noise: NoiseAssessment | None,
              news_events: list[NewsEvent] | None = None) -> PaperOrder:
        cfg = get_config()
        if not cfg.paper.enabled:
            raise PaperRejected("Paper trading đang tắt")
        if order.side not in {"buy", "sell"} or order.order_type not in {"market", "limit", "stop"}:
            raise PaperRejected("Loại lệnh paper không hợp lệ")
        if order.quantity <= 0 or order.stop <= 0 or order.target <= 0:
            raise PaperRejected("Khối lượng, stop và target phải dương")
        if len(self.open_orders) >= cfg.risk.max_open_positions:
            raise PaperRejected("Đã đạt số vị thế tối đa")
        if noise is None or noise.label in {NoiseLabel.DANGEROUS, NoiseLabel.MISSING}:
            raise PaperRejected("Noise guard chặn lệnh: dữ liệu thiếu hoặc thị trường nguy hiểm")
        recent_danger = [e for e in (news_events or [])
                         if abs(e.impact.score) >= 65 and
                         (datetime.now(timezone.utc) - e.first_ingested_at).total_seconds()
                         <= cfg.paper.emergency_news_pause_minutes * 60]
        if recent_danger:
            raise PaperRejected("News guard chặn lệnh do tin tác động cao vừa xuất hiện")
        self.orders[order.id] = order
        if order.order_type == "market" and self.last_tick:
            self._fill(order, self.last_tick)
        else:
            save_paper_order(order)
        append_audit(AuditEvent("paper.placed", order.to_dict(), actor="paper"))
        return order

    def on_tick(self, tick: TickV1, noise: NoiseAssessment) -> None:
        self.last_tick = tick
        for order in list(self.open_orders):
            if order.status == "pending":
                trigger = order.order_type == "market"
                if order.order_type == "limit":
                    trigger = tick.ask <= float(order.requested_price) if order.side == "buy" else tick.bid >= float(order.requested_price)
                elif order.order_type == "stop":
                    trigger = tick.ask >= float(order.requested_price) if order.side == "buy" else tick.bid <= float(order.requested_price)
                if trigger:
                    self._fill(order, tick)
            if order.status == "open":
                self._maybe_close(order, tick)

    def _fill(self, order: PaperOrder, tick: TickV1) -> None:
        order.fill_price = tick.ask if order.side == "buy" else tick.bid
        order.opened_at = tick.received_at
        order.status = "open"
        save_paper_order(order)
        append_audit(AuditEvent("paper.filled", order.to_dict(), actor="paper"))

    def _maybe_close(self, order: PaperOrder, tick: TickV1) -> None:
        executable = tick.bid if order.side == "buy" else tick.ask
        hit_stop = executable <= order.stop if order.side == "buy" else executable >= order.stop
        hit_target = executable >= order.target if order.side == "buy" else executable <= order.target
        if not (hit_stop or hit_target):
            return
        fill = float(order.fill_price or executable)
        risk = abs(fill - order.stop)
        sign = 1 if order.side == "buy" else -1
        order.pnl_r = round(sign * (executable - fill) / risk, 4) if risk else 0.0
        order.closed_at = tick.received_at
        order.status = "closed"
        order.reason = "stop" if hit_stop else "target"
        save_paper_order(order)
        append_audit(AuditEvent("paper.closed", order.to_dict(), actor="paper"))

    def summary(self) -> dict:
        orders = list(self.orders.values())
        closed = [o for o in orders if o.status == "closed"]
        return {"pending": sum(o.status == "pending" for o in orders),
                "open": sum(o.status == "open" for o in orders),
                "closed": len(closed), "total_r": round(sum(o.pnl_r or 0 for o in closed), 3),
                "orders": [o.to_dict() for o in orders[-100:]]}


_PAPER: PaperEngine | None = None


def get_paper_engine() -> PaperEngine:
    global _PAPER
    if _PAPER is None:
        _PAPER = PaperEngine()
    return _PAPER
