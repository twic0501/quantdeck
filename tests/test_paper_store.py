from __future__ import annotations

from datetime import datetime, timezone

from qd.paper.engine import PaperEngine, PaperRejected
from qd.studio.models import (AuditEvent, NoiseAssessment, NoiseLabel, PaperOrder,
                              TickV1)
from qd.studio.store import append_audit, list_audit


def noise(label=NoiseLabel.CLEAN):
    return NoiseAssessment(10, 0, 10, 10, 10, label, [], 1)


def test_paper_uses_ask_to_open_and_bid_to_close(monkeypatch):
    monkeypatch.setattr("qd.paper.engine.save_paper_order", lambda order: None)
    monkeypatch.setattr("qd.paper.engine.append_audit", lambda event: 1)
    engine = PaperEngine()
    first = TickV1("XAUUSD", 100, 101, datetime.now(timezone.utc), seq=1)
    engine.on_tick(first, noise())
    order = PaperOrder("s1", "buy", "market", 1, stop=99, target=103)
    engine.place(order, noise())
    assert order.fill_price == 101
    engine.on_tick(TickV1("XAUUSD", 103, 104, datetime.now(timezone.utc), seq=2), noise())
    assert order.status == "closed" and order.reason == "target"
    assert order.pnl_r == 1


def test_dangerous_noise_blocks_paper():
    engine = PaperEngine()
    order = PaperOrder("s1", "buy", "market", 1, stop=99, target=103)
    try:
        engine.place(order, noise(NoiseLabel.DANGEROUS))
        assert False, "dangerous entry accepted"
    except PaperRejected:
        pass


def test_audit_is_append_only(tmp_path):
    path = tmp_path / "journal.db"
    first = append_audit(AuditEvent("test.one", {"x": 1}), path)
    second = append_audit(AuditEvent("test.two", {"x": 2}), path)
    rows = list_audit(path=path)
    assert second > first and [x["kind"] for x in rows] == ["test.two", "test.one"]
