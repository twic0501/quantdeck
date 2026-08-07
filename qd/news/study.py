"""Point-in-time event study for research and Strategy Arena."""

from __future__ import annotations

import pandas as pd


def event_study(prices: pd.DataFrame, events: list[dict], horizons=(1, 5, 15)) -> list[dict]:
    """Measure close-to-close returns after ingestion, never publication time."""
    if prices.empty:
        return []
    close = prices["close"].sort_index()
    out: list[dict] = []
    for event in events:
        raw_time = event.get("first_ingested_at") or event.get("ingested_at")
        if not raw_time:
            continue
        ts = pd.Timestamp(raw_time)
        ts = ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
        pos = close.index.searchsorted(ts, side="left")
        if pos >= len(close):
            continue
        row = {"event_id": event.get("id"), "ingested_at": ts.isoformat(),
               "base_price": float(close.iloc[pos])}
        for minutes in horizons:
            target = ts + pd.Timedelta(minutes=minutes)
            j = close.index.searchsorted(target, side="left")
            row[f"return_{minutes}m_pct"] = (round((float(close.iloc[j]) / row["base_price"] - 1) * 100, 5)
                                               if j < len(close) else None)
        out.append(row)
    return out
