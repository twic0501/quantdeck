"""Turn-based AI roles with a deterministic validator and promotion gate."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

import pandas as pd

from qd.arena.backtest import run_backtest
from qd.arena.dsl import from_payload
from qd.core.config import get_config
from qd.studio.models import AuditEvent, BacktestReport, NoiseAssessment, StrategySpec
from qd.studio.store import (append_audit, list_audit, save_backtest, save_strategy)

STRATEGY_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string"},
        "direction": {"type": "string", "enum": ["long", "short"]},
        "timeframe": {"type": "string", "enum": ["5m", "15m", "1h", "4h"]},
        "entry": {"type": "array", "minItems": 1, "maxItems": 6, "items": {
            "type": "object", "properties": {
                "indicator": {"type": "string", "enum": ["ema", "rsi", "atr", "adx", "breakout"]},
                "period": {"type": "integer", "minimum": 2, "maximum": 200},
                "left": {"type": "string"}, "operator": {"type": "string"},
                "value": {}, "side": {"type": "string"}},
            "required": ["indicator", "operator", "value"]}},
        "exit": {"type": "object", "properties": {"max_bars": {"type": "integer"}},
                 "required": ["max_bars"]},
        "risk": {"type": "object", "properties": {
            "stop_atr": {"type": "number"}, "reward_risk": {"type": "number"}},
            "required": ["stop_atr", "reward_risk"]},
        "news_filters": {"type": "object"},
    },
    "required": ["name", "direction", "timeframe", "entry", "exit", "risk", "news_filters"],
}


def _fallback() -> StrategySpec:
    return StrategySpec(
        name="EMA pullback + RSI regime", direction="long", timeframe="1h",
        entry=[
            {"indicator": "ema", "period": 20, "left": "close", "operator": ">", "value": "ema:50"},
            {"indicator": "rsi", "period": 14, "operator": ">=", "value": 52},
            {"indicator": "adx", "period": 14, "operator": ">=", "value": 20},
        ],
        exit={"max_bars": 48}, risk={"stop_atr": 1.5, "reward_risk": 2.0},
        news_filters={"blackout": True, "max_noise": 64, "min_news_confidence": .45},
    )


class Arena:
    roles = ("market_scout", "strategist", "builder", "skeptic", "quant_runner", "risk_judge")

    def experiments_today(self) -> int:
        today = datetime.now(timezone.utc).date().isoformat()
        return sum(str(row["at"]).startswith(today) for row in list_audit(1000, "arena.candidate"))

    def _audit_role(self, role: str, payload: dict[str, Any], correlation_id: str) -> None:
        append_audit(AuditEvent(f"arena.{role}", payload, correlation_id=correlation_id,
                                actor=role))

    def run(self, df: pd.DataFrame, noise: NoiseAssessment | None = None,
            news_summary: list[dict] | None = None) -> tuple[StrategySpec, BacktestReport]:
        if self.experiments_today() >= get_config().arena.max_experiments_per_day:
            raise RuntimeError("Đã đạt giới hạn 12 thử nghiệm hôm nay; không được che giấu data snooping")
        corr = AuditEvent("arena.started", {"rows": len(df)}, actor="arena")
        append_audit(corr)
        context = {
            "rows": len(df), "noise": noise.to_dict() if noise else None,
            "news": (news_summary or [])[:5],
        }
        self._audit_role("market_scout", context, corr.correlation_id)
        spec: StrategySpec
        try:
            from qd.llm.ollama import chat, chat_json
            hypothesis = chat(
                "Đề xuất đúng một giả thuyết XAUUSD đo được, ưu tiên bền vững. "
                f"Bối cảnh JSON: {json.dumps(context, ensure_ascii=False, default=str)}",
                system="Bạn là Market Scout. Không bịa dữ liệu, không đưa lệnh live.", num_predict=300)
            self._audit_role("strategist", {"hypothesis": hypothesis}, corr.correlation_id)
            payload = chat_json(
                "Sinh StrategySpec JSON từ giả thuyết sau. Chỉ dùng DSL schema; "
                "không sinh code. value của EMA so sánh có dạng ema:50. " + hypothesis,
                STRATEGY_SCHEMA,
                system="Bạn là Strategy Builder. Thiết kế đơn giản, tối đa 4 điều kiện.",
                num_predict=900, retries=2)
            spec = from_payload(payload)
        except Exception as exc:
            spec = _fallback()
            self._audit_role("builder", {"fallback": True, "error": str(exc)[:200]}, corr.correlation_id)
        errors = spec.validate()
        self._audit_role("builder", {"strategy": spec.to_dict(), "errors": errors}, corr.correlation_id)
        if errors:
            report = BacktestReport(spec.id, 0, 0, 0, 0, 0, [], False, errors, "invalid")
        else:
            complexity = len(spec.entry)
            skeptic = {"complexity": complexity, "warnings": []}
            if complexity > 4: skeptic["warnings"].append("Quá nhiều điều kiện, tăng rủi ro overfit")
            if any(c["indicator"] in {"noise", "news_impact"} for c in spec.entry):
                skeptic["warnings"].append("Điều kiện runtime cần event-study riêng")
            self._audit_role("skeptic", skeptic, corr.correlation_id)
            report = run_backtest(df, spec)
        spec.status = "paper" if report.passed else "rejected"
        save_strategy(spec)
        save_backtest(report)
        self._audit_role("quant_runner", report.to_dict(), corr.correlation_id)
        self._audit_role("risk_judge", {"decision": spec.status, "reasons": report.reasons},
                         corr.correlation_id)
        append_audit(AuditEvent("arena.candidate", {"strategy_id": spec.id,
                    "status": spec.status, "hash": spec.strategy_hash},
                    correlation_id=corr.correlation_id, actor="arena"))
        return spec, report


_ARENA: Arena | None = None


def get_arena() -> Arena:
    global _ARENA
    if _ARENA is None:
        _ARENA = Arena()
    return _ARENA
