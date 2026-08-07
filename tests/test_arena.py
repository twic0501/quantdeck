from __future__ import annotations

import numpy as np
import pandas as pd

from qd.arena.backtest import run_backtest, simulate
from qd.arena.dsl import from_payload, signal_mask
from qd.studio.models import StrategySpec


def frame(n: int = 500) -> pd.DataFrame:
    idx = pd.date_range("2025-01-01", periods=n, freq="h", tz="UTC")
    close = 3000 + np.arange(n) * .5 + np.sin(np.arange(n) / 5) * 2
    return pd.DataFrame({"open": close - .1, "high": close + 1,
                         "low": close - 1, "close": close, "volume": 1}, index=idx)


def valid_spec() -> StrategySpec:
    return StrategySpec("trend", "long", "1h", [
        {"indicator": "ema", "period": 10, "left": "close", "operator": ">", "value": "ema:30"},
        {"indicator": "rsi", "period": 14, "operator": ">", "value": 50},
    ], {"max_bars": 10}, {"stop_atr": 1, "reward_risk": 1.5})


def test_dsl_rejects_arbitrary_indicator():
    spec = valid_spec()
    spec.entry[0]["indicator"] = "exec_python"
    assert spec.validate()
    spec.entry = ["price > ema"]  # type: ignore[list-item]
    assert "each entry condition must be an object" in spec.validate()


def test_builder_wrapper_is_safely_unwrapped():
    base = valid_spec().to_dict()
    assert from_payload({"strategy_spec": base}).name == "trend"


def test_verbose_ai_output_is_compiled_not_executed():
    spec = from_payload({"strategy_name": "EMA idea", "timeframe_recommended": ["H1"],
                         "indicators": {"ema_period": 50},
                         "logic_rules": [{"action": "Open Buy Order",
                                           "stop_loss_rule": "1.5x ATR",
                                           "take_profit_rule": "Risk:Reward 1:2"}],
                         "malicious": "__import__('os').system('no')"})
    assert spec.timeframe == "1h" and spec.entry[0]["indicator"] == "ema"
    assert "malicious" not in spec.to_dict()


def test_signal_and_next_bar_backtest_are_stable():
    df = frame()
    spec = valid_spec()
    mask = signal_mask(df, spec)
    assert mask.sum() > 0
    first_signal = int(np.flatnonzero(mask.to_numpy())[0])
    trades = simulate(df, spec)
    assert trades and trades[0][0] >= first_signal + 1
    a = run_backtest(df, spec)
    b = run_backtest(df, spec)
    aa, bb = a.to_dict(), b.to_dict()
    aa.pop("created_at"); bb.pop("created_at")
    assert aa == bb
    assert a.dataset_hash != "invalid"
