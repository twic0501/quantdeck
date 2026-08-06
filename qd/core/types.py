"""Kiểu dữ liệu dùng chung cho toàn hệ thống.

Nguyên tắc: mọi phương pháp phân tích đều trả về cùng một dạng `MethodResult`,
nhờ đó bảng điểm (`verdict/scorecard.py`) không cần biết bên trong phương pháp
làm gì. Thêm phương pháp mới không phải sửa bảng điểm.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


# --------------------------------------------------------------------------
# Bàn nghiệp vụ (desk) — mô hình tổ chức của một quỹ
# --------------------------------------------------------------------------


class Desk(str, Enum):
    MACRO = "macro"          # regime, bối cảnh phiên, Market Profile
    RESEARCH = "research"    # giả thuyết, feature, backtest
    EXECUTION = "execution"  # order flow, slippage, TWAP/VWAP
    RISK = "risk"            # limit, VaR, drawdown, kill switch
    PORTFOLIO = "portfolio"  # phân bổ vốn giữa các chiến lược
    DATA = "data"            # pipeline, lưu trữ, alt data

    @property
    def vi(self) -> str:
        return {
            "macro": "Macro / Strategist",
            "research": "Research (Quant)",
            "execution": "Execution Desk",
            "risk": "Risk",
            "portfolio": "Portfolio Mgmt",
            "data": "Data Engineering",
        }[self.value]

    @property
    def icon(self) -> str:
        return {
            "macro": "MACRO", "research": "RSRCH", "execution": "EXEC",
            "risk": "RISK", "portfolio": "PORTF", "data": "DATA",
        }[self.value]


# --------------------------------------------------------------------------
# Khoá dữ liệu đầu vào (feed keys)
# --------------------------------------------------------------------------
# Mỗi phương pháp khai báo nó cần feed nào. Bộ nạp chỉ đi lấy feed có người
# dùng tới -> không tốn mạng. Thiếu feed thì phương pháp bị BỎ QUA chứ không bị
# chấm 0 điểm oan.


class Feed(str, Enum):
    # --- Giá ---
    OHLCV_LTF = "ohlcv_ltf"            # khung vào lệnh
    OHLCV_MTF = "ohlcv_mtf"            # khung xác nhận
    OHLCV_HTF = "ohlcv_htf"            # khung xu hướng chủ đạo
    OHLCV_INTRADAY = "ohlcv_intraday"  # 5m/30m cho Market Profile & phiên

    # --- Macro / liên thị trường ---
    INTERMARKET = "intermarket"  # DXY, US10Y, TIP (real yield), VIX, SPX
    CALENDAR = "calendar"        # sự kiện vĩ mô tác động cao sắp tới
    COT = "cot"                  # CFTC Commitments of Traders
    ETF_FLOW = "etf_flow"        # dòng vốn quỹ ETF vàng (GLD)

    # --- Alt data ---
    NEWS = "news"

    # --- Vi cấu trúc / Execution ---
    ORDERBOOK = "orderbook"
    SPREAD = "spread"

    # --- Phái sinh (crypto) ---
    FUNDING = "funding"
    OPEN_INTEREST = "open_interest"
    LONG_SHORT_RATIO = "long_short_ratio"

    # --- Cơ bản (cổ phiếu) ---
    FUNDAMENTALS = "fundamentals"


class Direction(str, Enum):
    LONG = "long"
    SHORT = "short"

    @property
    def sign(self) -> int:
        return 1 if self is Direction.LONG else -1

    @property
    def vi(self) -> str:
        return "MUA / LONG" if self is Direction.LONG else "BÁN / SHORT"


class Market(str, Enum):
    COMMODITY = "commodity"  # XAUUSD, XAGUSD, dầu — trọng tâm dự án
    FOREX = "forex"
    CRYPTO = "crypto"
    US_STOCK = "us_stock"
    VN_STOCK = "vn_stock"
    INDEX = "index"


class Status(str, Enum):
    OK = "ok"            # chạy được, có kết luận
    SKIPPED = "skipped"  # thiếu dữ liệu -> KHÔNG tính vào điểm
    ERROR = "error"      # lỗi khi chạy -> KHÔNG tính vào điểm


class Regime(str, Enum):
    """Chế độ thị trường — Macro desk xác định, các desk khác đọc theo."""

    TREND_UP = "trend_up"
    TREND_DOWN = "trend_down"
    RANGE = "range"
    HIGH_VOL = "high_vol"
    SQUEEZE = "squeeze"

    @property
    def vi(self) -> str:
        return {
            "trend_up": "Xu hướng TĂNG",
            "trend_down": "Xu hướng GIẢM",
            "range": "Đi ngang / tích luỹ",
            "high_vol": "Biến động CAO",
            "squeeze": "Nén biến động (sắp bung)",
        }[self.value]


class Session(str, Enum):
    """Phiên giao dịch — quyết định thanh khoản, spread, tính chất chuyển động."""

    ASIA = "asia"
    LONDON = "london"
    NY = "ny"
    OVERLAP = "overlap"
    OFF = "off"

    @property
    def vi(self) -> str:
        return {
            "asia": "Phiên Á",
            "london": "Phiên London",
            "ny": "Phiên New York",
            "overlap": "Giao London–New York (thanh khoản đỉnh)",
            "off": "Ngoài phiên chính",
        }[self.value]


# --------------------------------------------------------------------------
# Ý định vào lệnh của người dùng
# --------------------------------------------------------------------------


@dataclass
class TradeIdea:
    """Lệnh người dùng định vào, cần được xác minh."""

    symbol: str
    direction: Direction
    entry: float
    stop: float
    targets: list[float] = field(default_factory=list)
    market: Market | None = None
    ltf: str = "15m"
    mtf: str = "1h"
    htf: str = "4h"
    account_size: float | None = None
    risk_pct: float = 1.0
    note: str = ""

    @property
    def risk_per_unit(self) -> float:
        return abs(self.entry - self.stop)

    @property
    def rr(self) -> float:
        """Reward:Risk tới mục tiêu đầu tiên."""
        if not self.targets or self.risk_per_unit == 0:
            return 0.0
        return abs(self.targets[0] - self.entry) / self.risk_per_unit

    @property
    def rr_final(self) -> float:
        """Reward:Risk tới mục tiêu xa nhất."""
        if not self.targets or self.risk_per_unit == 0:
            return 0.0
        far = max(self.targets, key=lambda t: abs(t - self.entry))
        return abs(far - self.entry) / self.risk_per_unit

    @property
    def stop_pct(self) -> float:
        return self.risk_per_unit / self.entry * 100 if self.entry else 0.0

    def validate(self) -> list[str]:
        """Lỗi logic của chính ý định lệnh (chưa cần dữ liệu thị trường)."""
        errs: list[str] = []
        if self.entry <= 0:
            errs.append("Giá vào lệnh phải > 0.")
        if self.stop <= 0:
            errs.append("Giá cắt lỗ phải > 0.")
        if self.risk_per_unit == 0:
            errs.append("Cắt lỗ trùng giá vào lệnh — không có rủi ro xác định.")
        if self.direction is Direction.LONG and self.stop >= self.entry:
            errs.append("Lệnh MUA nhưng cắt lỗ nằm TRÊN giá vào — đặt ngược.")
        if self.direction is Direction.SHORT and self.stop <= self.entry:
            errs.append("Lệnh BÁN nhưng cắt lỗ nằm DƯỚI giá vào — đặt ngược.")
        for t in self.targets:
            if self.direction is Direction.LONG and t <= self.entry:
                errs.append(f"Lệnh MUA nhưng mục tiêu {t:g} nằm dưới giá vào.")
            if self.direction is Direction.SHORT and t >= self.entry:
                errs.append(f"Lệnh BÁN nhưng mục tiêu {t:g} nằm trên giá vào.")
        if not 0 < self.risk_pct <= 100:
            errs.append("Rủi ro mỗi lệnh phải trong khoảng (0, 100] %.")
        return errs


# --------------------------------------------------------------------------
# Kết quả của một phương pháp phân tích
# --------------------------------------------------------------------------


@dataclass
class Evidence:
    """Một mẩu bằng chứng cụ thể, CÓ SỐ. Người dùng đọc để tự kiểm lại."""

    label: str
    detail: str
    stance: int = 0  # +1 ủng hộ lệnh, -1 phản đối, 0 trung tính


@dataclass
class MethodResult:
    key: str
    name: str
    desk: Desk
    status: Status = Status.OK

    # score: -1 (phản đối mạnh) .. 0 (trung tính) .. +1 (ủng hộ mạnh),
    # ĐÃ quy chiếu theo hướng lệnh người dùng định vào.
    score: float = 0.0
    # confidence: 0..1 — dữ liệu có đủ/sạch để tin kết luận này không.
    confidence: float = 1.0

    summary: str = ""
    evidence: list[Evidence] = field(default_factory=list)

    # Phủ quyết cứng: bất kể điểm chung cao đến đâu, một veto là KHÔNG VÀO.
    veto: bool = False
    veto_reason: str = ""

    detail: dict[str, Any] = field(default_factory=dict)

    @property
    def counts(self) -> bool:
        return self.status is Status.OK


# --------------------------------------------------------------------------
# Kết luận cuối
# --------------------------------------------------------------------------


class Verdict(str, Enum):
    STRONG = "strong"
    OK = "ok"
    WEAK = "weak"
    NO = "no"
    VETO = "veto"

    @property
    def vi(self) -> str:
        return {
            "strong": "VÀO ĐƯỢC — tín hiệu đồng thuận",
            "ok": "VÀO ĐƯỢC — nhưng giảm khối lượng",
            "weak": "CHƯA ĐỦ CĂN CỨ — nên chờ",
            "no": "KHÔNG VÀO",
            "veto": "PHỦ QUYẾT — không vào bằng mọi giá",
        }[self.value]

    @property
    def color(self) -> str:
        return {
            "strong": "bold green", "ok": "green", "weak": "yellow",
            "no": "red", "veto": "bold white on red",
        }[self.value]


@dataclass
class Scorecard:
    verdict: Verdict
    score: float  # 0..100
    results: list[MethodResult]
    vetoes: list[MethodResult] = field(default_factory=list)
    idea: TradeIdea | None = None
    regime: Regime | None = None
    session: Session | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    notes: list[str] = field(default_factory=list)

    @property
    def counted(self) -> list[MethodResult]:
        return [r for r in self.results if r.counts]

    @property
    def skipped(self) -> list[MethodResult]:
        return [r for r in self.results if not r.counts]

    def by_desk(self) -> dict[Desk, list[MethodResult]]:
        out: dict[Desk, list[MethodResult]] = {}
        for r in self.results:
            out.setdefault(r.desk, []).append(r)
        return out
