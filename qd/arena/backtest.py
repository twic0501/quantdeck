"""Conservative next-bar execution and purged contiguous walk-forward report."""

from __future__ import annotations

import hashlib
import math

import numpy as np
import pandas as pd

from qd.analysis import indicators as ta
from qd.arena.dsl import signal_mask
from qd.core.config import get_config
from qd.studio.models import BacktestReport, StrategySpec


def _metrics(rs: list[float]) -> dict[str, float]:
    if not rs:
        return {"trades": 0, "expectancy_r": 0, "profit_factor": 0, "max_drawdown_r": 0}
    wins = sum(x for x in rs if x > 0)
    losses = abs(sum(x for x in rs if x <= 0))
    peak = equity = dd = 0.0
    for value in rs:
        equity += value
        peak = max(peak, equity)
        dd = max(dd, peak - equity)
    return {"trades": len(rs), "expectancy_r": sum(rs) / len(rs),
            "profit_factor": wins / losses if losses else 99.0,
            "max_drawdown_r": dd}


def simulate(df: pd.DataFrame, spec: StrategySpec, cost_r: float = .03) -> list[tuple[int, float]]:
    if len(df) < 100:
        return []
    signals = signal_mask(df, spec).to_numpy()
    atr = ta.atr(df).to_numpy()
    highs, lows, opens = df["high"].to_numpy(), df["low"].to_numpy(), df["open"].to_numpy()
    side = 1 if spec.direction != "short" else -1
    stop_mult = float(spec.risk["stop_atr"])
    rr = float(spec.risk["reward_risk"])
    max_bars = int(spec.exit.get("max_bars", 60))
    trades: list[tuple[int, float]] = []
    next_free = 1
    for i in range(60, len(df) - 2):
        if i < next_free or not signals[i] or not np.isfinite(atr[i]) or atr[i] <= 0:
            continue
        entry_i = i + 1  # signal is known only after bar i closes
        entry = opens[entry_i]
        stop = entry - side * stop_mult * atr[i]
        target = entry + side * stop_mult * rr * atr[i]
        result = -cost_r
        end = min(len(df), entry_i + max_bars + 1)
        for j in range(entry_i, end):
            hit_stop = lows[j] <= stop if side > 0 else highs[j] >= stop
            hit_target = highs[j] >= target if side > 0 else lows[j] <= target
            if hit_stop:  # both in one candle is a loss
                result = -1.0 - cost_r
                next_free = j + 1
                break
            if hit_target:
                result = rr - cost_r
                next_free = j + 1
                break
        else:
            exit_px = float(df["close"].iloc[end - 1])
            result = side * (exit_px - entry) / (stop_mult * atr[i]) - cost_r
            next_free = end
        trades.append((entry_i, float(result)))
    return trades


def run_backtest(df: pd.DataFrame, spec: StrategySpec, folds: int = 5) -> BacktestReport:
    cfg = get_config().arena
    errors = spec.validate()
    if errors:
        return BacktestReport(spec.id, 0, 0, 0, 0, 0, [], False, errors, "invalid")
    raw_hash = pd.util.hash_pandas_object(df[["open", "high", "low", "close"]], index=True).values.tobytes()
    dataset_hash = hashlib.sha256(raw_hash).hexdigest()
    trades = simulate(df, spec)
    rs = [r for _, r in trades]
    metrics = _metrics(rs)
    fold_reports: list[dict[str, float]] = []
    fold_size = max(1, len(df) // folds)
    for f in range(folds):
        lo, hi = f * fold_size, len(df) if f == folds - 1 else (f + 1) * fold_size
        purged_lo, purged_hi = lo + 2, max(lo + 2, hi - 2)
        sub = [r for i, r in trades if purged_lo <= i < purged_hi]
        fold_reports.append({"fold": float(f + 1), **_metrics(sub)})
    reasons: list[str] = []
    if metrics["trades"] < 20: reasons.append("Cần ít nhất 20 giao dịch ngoài mẫu")
    if metrics["expectancy_r"] <= cfg.min_expectancy_r: reasons.append("Expectancy không dương")
    if metrics["profit_factor"] < cfg.min_profit_factor: reasons.append("Profit factor dưới ngưỡng")
    if metrics["max_drawdown_r"] > cfg.max_drawdown_r: reasons.append("Drawdown vượt giới hạn")
    populated = [f for f in fold_reports if f["trades"] >= 3]
    if len(populated) < 3: reasons.append("Không đủ giao dịch trên ít nhất ba fold")
    if populated and sum(f["expectancy_r"] > 0 for f in populated) < math.ceil(len(populated) * .6):
        reasons.append("Lợi thế không ổn định giữa các fold")
    # Stress costs at 2x; no promotion if the edge disappears.
    stressed = _metrics([r for _, r in simulate(df, spec, cost_r=.06)])
    if stressed["expectancy_r"] <= 0: reasons.append("Mất lợi thế khi spread/slippage gấp đôi")
    return BacktestReport(
        strategy_id=spec.id, trades=int(metrics["trades"]),
        wins=sum(r > 0 for r in rs), expectancy_r=round(metrics["expectancy_r"], 4),
        profit_factor=round(metrics["profit_factor"], 3),
        max_drawdown_r=round(metrics["max_drawdown_r"], 3), folds=fold_reports,
        passed=not reasons, reasons=reasons or ["Đạt toàn bộ cổng kiểm định"],
        dataset_hash=dataset_hash,
    )
