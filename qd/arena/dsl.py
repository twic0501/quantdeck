"""Compiler/evaluator for the deliberately small, non-executable strategy DSL."""

from __future__ import annotations

from typing import Any
import re

import numpy as np
import pandas as pd

from qd.analysis import indicators as ta
from qd.studio.models import StrategySpec


def _series(df: pd.DataFrame, cond: dict[str, Any]) -> pd.Series:
    name = cond["indicator"]
    if name == "ema":
        return ta.ema(df["close"], int(cond.get("period", 20)))
    if name == "rsi":
        return ta.rsi(df["close"], int(cond.get("period", 14)))
    if name == "atr":
        return ta.atr(df, int(cond.get("period", 14)))
    if name == "adx":
        return ta.adx(df, int(cond.get("period", 14)))[0]
    if name == "breakout":
        period = int(cond.get("period", 20))
        side = cond.get("side", "high")
        source = df["high"] if side == "high" else df["low"]
        return source.shift(1).rolling(period).max() if side == "high" else source.shift(1).rolling(period).min()
    # news_impact/noise are evaluated by live guards, not invented for historical bars.
    return pd.Series(np.nan, index=df.index)


def _rhs(df: pd.DataFrame, cond: dict[str, Any]) -> pd.Series | float:
    value = cond.get("value", 0)
    if isinstance(value, str) and ":" in value:
        name, period = value.split(":", 1)
        return _series(df, {"indicator": name, "period": int(period)})
    if value == "close":
        return df["close"]
    return float(value)


def signal_mask(df: pd.DataFrame, spec: StrategySpec) -> pd.Series:
    mask = pd.Series(True, index=df.index)
    for cond in spec.entry:
        # Runtime-only guards remain neutral in price-only historical tests; the
        # backtester records this limitation and event-study tests cover them.
        if cond["indicator"] in {"news_impact", "noise"}:
            continue
        left = df["close"] if cond.get("left") == "close" else _series(df, cond)
        right = _rhs(df, cond)
        op = cond["operator"]
        if op == ">": current = left > right
        elif op == ">=": current = left >= right
        elif op == "<": current = left < right
        elif op == "<=": current = left <= right
        elif op == "==": current = left == right
        elif op == "crosses_above": current = (left > right) & (left.shift(1) <= right.shift(1) if isinstance(right, pd.Series) else left.shift(1) <= right)
        elif op == "crosses_below": current = (left < right) & (left.shift(1) >= right.shift(1) if isinstance(right, pd.Series) else left.shift(1) >= right)
        else: current = pd.Series(False, index=df.index)
        mask &= current.fillna(False)
    return mask


def from_payload(payload: dict[str, Any]) -> StrategySpec:
    for wrapper in ("strategy", "strategy_spec", "StrategySpec", "spec"):
        if isinstance(payload.get(wrapper), dict):
            payload = payload[wrapper]
            break
    allowed = {"name", "direction", "timeframe", "entry", "exit", "risk",
               "news_filters", "parent_id"}
    clean = {k: v for k, v in payload.items() if k in allowed}
    missing = {"name", "direction", "timeframe", "entry", "exit", "risk"} - clean.keys()
    if missing:
        clean = _normalize_loose_ai_payload(payload)
        missing = {"name", "direction", "timeframe", "entry", "exit", "risk"} - clean.keys()
        if missing:
            raise ValueError("StrategySpec thieu khoa: " + ", ".join(sorted(missing)))
    clean.setdefault("news_filters", {"blackout": True, "max_noise": 64})
    return StrategySpec(**clean)


def _normalize_loose_ai_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Compile descriptive model output into the allow-listed DSL.

    Some local Ollama builds treat JSON Schema as a hint. We never execute that
    prose; this normalizer extracts only known numeric knobs and discards every
    unknown field.
    """
    name = str(payload.get("strategy_name") or payload.get("name") or "AI candidate")[:100]
    raw_tf = payload.get("timeframe_recommended") or payload.get("timeframe") or "1h"
    if isinstance(raw_tf, list): raw_tf = raw_tf[0] if raw_tf else "1h"
    tf = str(raw_tf).lower().replace("h1", "1h").replace("h4", "4h").replace("m15", "15m")
    if tf not in {"5m", "15m", "1h", "4h"}: tf = "1h"
    blob = str(payload).lower()
    direction = "short" if "open sell" in blob and "open buy" not in blob else "long"
    indicators = payload.get("indicators") if isinstance(payload.get("indicators"), dict) else {}
    entry: list[dict[str, Any]] = []
    ema_period = indicators.get("ema_period") or indicators.get("ema")
    if ema_period:
        try:
            period = max(5, min(200, int(ema_period)))
            entry.append({"indicator": "ema", "period": period, "left": "close",
                          "operator": ">" if direction == "long" else "<",
                          "value": f"ema:{period}"})
        except (TypeError, ValueError):
            pass
    rsi_period = indicators.get("rsi_period")
    if rsi_period:
        entry.append({"indicator": "rsi", "period": max(2, min(50, int(rsi_period))),
                      "operator": ">" if direction == "long" else "<",
                      "value": 52 if direction == "long" else 48})
    if not entry:
        entry = [{"indicator": "ema", "period": 20, "left": "close",
                  "operator": ">" if direction == "long" else "<", "value": "ema:50"}]
    stop_match = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*x?\s*atr", blob)
    rr_match = re.search(r"(?:1\s*[:/]\s*|risk.?reward[^0-9]*)([0-9]+(?:\.[0-9]+)?)", blob)
    stop_atr = max(.5, min(5, float(stop_match.group(1)))) if stop_match else 1.5
    rr = max(1, min(8, float(rr_match.group(1)))) if rr_match else 2.0
    return {"name": name, "direction": direction, "timeframe": tf, "entry": entry,
            "exit": {"max_bars": 48}, "risk": {"stop_atr": stop_atr, "reward_risk": rr},
            "news_filters": {"blackout": True, "max_noise": 64, "min_news_confidence": .45}}
