"""Context — gói dữ liệu mà mọi phương pháp phân tích cùng đọc.

Nạp MỘT lần, dùng cho cả 20 phương pháp. Nếu để từng phương pháp tự đi lấy dữ
liệu thì một lần xác minh lệnh sẽ gọi mạng vài chục lần và dính rate limit.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import pandas as pd

from qd.analysis.profile import Profile, daily_profiles
from qd.analysis.regime import RegimeRead
from qd.core.config import Config
from qd.core.types import Feed, Session, TradeIdea
from qd.data.symbols import SymbolSpec


@dataclass
class Context:
    idea: TradeIdea
    spec: SymbolSpec
    cfg: Config

    feeds: dict[Feed, Any] = field(default_factory=dict)
    regime: RegimeRead | None = None
    session: Session | None = None
    profiles: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    now: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    # ---- truy cập nhanh, có kiểm tra ----
    def has(self, *feeds: Feed) -> bool:
        return all(f in self.feeds and self._nonempty(self.feeds[f]) for f in feeds)

    def missing(self, feeds) -> list[Feed]:
        return [f for f in feeds
                if f not in self.feeds or not self._nonempty(self.feeds[f])]

    @staticmethod
    def _nonempty(v: Any) -> bool:
        if v is None:
            return False
        if isinstance(v, pd.DataFrame):
            return not v.empty
        if isinstance(v, (list, dict, tuple, set)):
            return len(v) > 0
        return True

    def df(self, feed: Feed) -> pd.DataFrame:
        v = self.feeds.get(feed)
        return v if isinstance(v, pd.DataFrame) else pd.DataFrame()

    @property
    def ltf(self) -> pd.DataFrame:
        return self.df(Feed.OHLCV_LTF)

    @property
    def mtf(self) -> pd.DataFrame:
        return self.df(Feed.OHLCV_MTF)

    @property
    def htf(self) -> pd.DataFrame:
        return self.df(Feed.OHLCV_HTF)

    @property
    def price(self) -> float:
        """Giá tham chiếu hiện tại. Ưu tiên nến nhỏ nhất còn dữ liệu."""
        for d in (self.ltf, self.mtf, self.htf):
            if not d.empty:
                return float(d["close"].iloc[-1])
        return self.idea.entry

    @property
    def atr_ltf(self) -> float:
        from qd.analysis import indicators as ta
        d = self.ltf
        return ta.last(ta.atr(d), 0.0) if not d.empty else 0.0

    def today_profile(self) -> Profile | None:
        return list(self.profiles.values())[-1] if self.profiles else None

    def yesterday_profile(self) -> Profile | None:
        vals = list(self.profiles.values())
        return vals[-2] if len(vals) >= 2 else None
