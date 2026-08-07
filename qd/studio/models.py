"""Versioned, JSON-safe contracts shared by ingest, API, paper and research."""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def parse_time(value: Any, default: datetime | None = None) -> datetime:
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, (int, float)):
        # MT5 emits milliseconds; tolerate seconds for replay fixtures.
        dt = datetime.fromtimestamp(value / (1000 if value > 10_000_000_000 else 1), timezone.utc)
    elif isinstance(value, str) and value:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    else:
        return default or utcnow()
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


class JsonMixin:
    def to_dict(self) -> dict[str, Any]:
        def clean(v: Any) -> Any:
            if isinstance(v, datetime):
                return v.astimezone(timezone.utc).isoformat()
            if isinstance(v, Enum):
                return v.value
            if isinstance(v, dict):
                return {str(k): clean(x) for k, x in v.items()}
            if isinstance(v, (list, tuple)):
                return [clean(x) for x in v]
            return v
        return clean(asdict(self))


@dataclass(slots=True)
class TickV1(JsonMixin):
    symbol: str
    bid: float
    ask: float
    broker_ts: datetime
    seq: int = 0
    last: float = 0.0
    volume: float = 0.0
    flags: int = 0
    received_at: datetime = field(default_factory=utcnow)
    version: int = 1

    def __post_init__(self) -> None:
        self.symbol = self.symbol.upper()
        self.broker_ts = parse_time(self.broker_ts)
        self.received_at = parse_time(self.received_at)
        if self.bid <= 0 or self.ask <= 0 or self.ask < self.bid:
            raise ValueError("tick requires 0 < bid <= ask")
        if not self.last:
            self.last = (self.bid + self.ask) / 2

    @property
    def mid(self) -> float:
        return (self.bid + self.ask) / 2

    @property
    def spread(self) -> float:
        return self.ask - self.bid

    @classmethod
    def from_mapping(cls, raw: dict[str, Any]) -> "TickV1":
        return cls(
            symbol=str(raw.get("symbol") or "XAUUSD"),
            bid=float(raw["bid"]), ask=float(raw["ask"]),
            broker_ts=parse_time(raw.get("broker_ts") or raw.get("time_msc")),
            seq=int(raw.get("seq") or 0), last=float(raw.get("last") or 0),
            volume=float(raw.get("volume") or raw.get("volume_real") or 0),
            flags=int(raw.get("flags") or 0),
        )


@dataclass(slots=True)
class Bar(JsonMixin):
    symbol: str
    timeframe: str
    start: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0
    ticks: int = 0
    spread_mean: float = 0.0


class NoiseLabel(str, Enum):
    CLEAN = "clean"
    NOISY = "noisy"
    DANGEROUS = "dangerous"
    MISSING = "missing_data"


@dataclass(slots=True)
class NoiseAssessment(JsonMixin):
    market: float
    data: float
    news: float
    disagreement: float
    overall: float
    label: NoiseLabel
    evidence: list[str] = field(default_factory=list)
    confidence: float = 0.0
    at: datetime = field(default_factory=utcnow)


class NewsDirection(str, Enum):
    POSITIVE = "positive"
    NEGATIVE = "negative"
    MIXED = "mixed"
    UNCONFIRMED = "unconfirmed"


@dataclass(slots=True)
class NewsArticle(JsonMixin):
    id: str
    title: str
    summary: str
    source: str
    url: str
    published_at: datetime | None
    ingested_at: datetime
    source_weight: float
    relevance: float
    impact: str
    sentiment: float
    channel: str = "other"
    fingerprint: str = ""

    def __post_init__(self) -> None:
        if not self.fingerprint:
            key = " ".join(self.title.lower().split())[:240]
            self.fingerprint = hashlib.sha256(key.encode()).hexdigest()[:24]


@dataclass(slots=True)
class NewsImpactAssessment(JsonMixin):
    direction: NewsDirection
    score: float
    confidence: float
    horizon_minutes: int
    channel: str
    reasons: list[str] = field(default_factory=list)


@dataclass(slots=True)
class NewsEvent(JsonMixin):
    id: str
    title: str
    article_ids: list[str]
    sources: list[str]
    first_published_at: datetime | None
    first_ingested_at: datetime
    impact: NewsImpactAssessment
    corroborations: int = 0
    contradictions: int = 0
    price_reaction: dict[str, float | None] = field(default_factory=dict)
    updated_at: datetime = field(default_factory=utcnow)


@dataclass(slots=True)
class MarketSnapshot(JsonMixin):
    symbol: str
    bid: float | None
    ask: float | None
    spread: float | None
    last_tick_at: datetime | None
    tick_count: int
    bars: dict[str, dict[str, Any]]
    noise: NoiseAssessment | None = None
    feed_status: str = "waiting"


ALLOWED_INDICATORS = {"ema", "rsi", "atr", "adx", "breakout", "news_impact", "noise"}
ALLOWED_OPERATORS = {">", ">=", "<", "<=", "==", "crosses_above", "crosses_below"}


@dataclass(slots=True)
class StrategySpec(JsonMixin):
    name: str
    direction: str
    timeframe: str
    entry: list[dict[str, Any]]
    exit: dict[str, Any]
    risk: dict[str, Any]
    news_filters: dict[str, Any] = field(default_factory=dict)
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    parent_id: str | None = None
    status: str = "candidate"
    created_at: datetime = field(default_factory=utcnow)

    def validate(self) -> list[str]:
        errors: list[str] = []
        if self.direction not in {"long", "short", "both"}:
            errors.append("direction must be long, short or both")
        if self.timeframe not in {"1m", "5m", "15m", "1h", "4h"}:
            errors.append("unsupported timeframe")
        if not self.entry or len(self.entry) > 12:
            errors.append("entry requires 1..12 conditions")
        for cond in self.entry:
            if not isinstance(cond, dict):
                errors.append("each entry condition must be an object")
                continue
            if cond.get("indicator") not in ALLOWED_INDICATORS:
                errors.append(f"indicator not allowed: {cond.get('indicator')}")
            if cond.get("operator") not in ALLOWED_OPERATORS:
                errors.append(f"operator not allowed: {cond.get('operator')}")
        sl = float(self.risk.get("stop_atr", 0))
        rr = float(self.risk.get("reward_risk", 0))
        if not 0.5 <= sl <= 5:
            errors.append("stop_atr must be in [0.5, 5]")
        if not 1 <= rr <= 8:
            errors.append("reward_risk must be in [1, 8]")
        return errors

    @property
    def strategy_hash(self) -> str:
        stable = self.to_dict()
        for key in ("id", "created_at", "status"):
            stable.pop(key, None)
        return hashlib.sha256(json.dumps(stable, sort_keys=True).encode()).hexdigest()


@dataclass(slots=True)
class BacktestReport(JsonMixin):
    strategy_id: str
    trades: int
    wins: int
    expectancy_r: float
    profit_factor: float
    max_drawdown_r: float
    folds: list[dict[str, float]]
    passed: bool
    reasons: list[str]
    dataset_hash: str
    created_at: datetime = field(default_factory=utcnow)


@dataclass(slots=True)
class PaperOrder(JsonMixin):
    strategy_id: str
    side: str
    order_type: str
    quantity: float
    stop: float
    target: float
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    status: str = "pending"
    requested_price: float | None = None
    fill_price: float | None = None
    opened_at: datetime | None = None
    closed_at: datetime | None = None
    pnl_r: float | None = None
    reason: str = ""


@dataclass(slots=True)
class AuditEvent(JsonMixin):
    kind: str
    payload: dict[str, Any]
    correlation_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    actor: str = "system"
    at: datetime = field(default_factory=utcnow)
    id: int | None = None
