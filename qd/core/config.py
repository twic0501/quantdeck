"""Cấu hình hệ thống — đọc từ config.yaml, có giá trị mặc định hợp lý."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
CACHE_DIR = ROOT / "cache"
DATA_DIR = ROOT / "data"
CONFIG_PATH = ROOT / "config.yaml"


@dataclass
class RiskLimits:
    """Hạn mức của Risk desk. Vượt là veto, không thương lượng."""

    max_risk_per_trade_pct: float = 1.0
    max_risk_per_day_pct: float = 3.0
    max_open_positions: int = 3
    max_drawdown_pct: float = 10.0        # chạm là kill switch
    min_rr: float = 1.5                   # R:R tối thiểu chấp nhận
    news_blackout_minutes: int = 30       # cấm vào lệnh quanh tin lớn
    max_correlated_exposure_pct: float = 2.0


@dataclass
class Weights:
    """Trọng số từng desk trong bảng điểm. Tổng không cần bằng 1, sẽ tự chuẩn hoá."""

    macro: float = 1.3       # với vàng, bối cảnh vĩ mô nặng ký nhất
    research: float = 1.2
    execution: float = 0.8
    risk: float = 1.0
    portfolio: float = 0.6
    data: float = 0.4


@dataclass
class LLMConfig:
    enabled: bool = True
    host: str = "http://localhost:11434"
    model: str = "qwen3.5:9b"
    num_ctx: int = 16384
    timeout: int = 180
    think: bool = False   # bật thinking là model cạn token, trả rỗng


@dataclass
class MT5Config:
    enabled: bool = True
    host: str = "127.0.0.1"
    port: int = 15555
    symbol: str = "XAUUSD"
    stale_seconds: int = 10


@dataclass
class StudioConfig:
    host: str = "127.0.0.1"
    port: int = 8765
    lan: bool = False
    tick_retention_days: int = 90
    ring_size: int = 100_000


@dataclass
class ArenaConfig:
    enabled: bool = True
    max_experiments_per_day: int = 12
    min_profit_factor: float = 1.2
    max_drawdown_r: float = 10.0
    min_expectancy_r: float = 0.0
    paper_min_days: int = 30
    paper_min_trades: int = 50


@dataclass
class PaperConfig:
    enabled: bool = True
    starting_balance: float = 10_000.0
    emergency_news_pause_minutes: int = 15


@dataclass
class NewsConfig:
    poll_seconds: int = 120
    max_age_hours: int = 72
    blackout_before_minutes: int = 30
    blackout_after_minutes: int = 15
    use_embeddings: bool = True


@dataclass
class Config:
    primary_symbol: str = "XAUUSD"
    account_size: float = 10_000.0
    base_currency: str = "USD"
    timezone: str = "Asia/Ho_Chi_Minh"

    ltf: str = "15m"
    mtf: str = "1h"
    htf: str = "4h"

    risk: RiskLimits = field(default_factory=RiskLimits)
    weights: Weights = field(default_factory=Weights)
    llm: LLMConfig = field(default_factory=LLMConfig)
    mt5: MT5Config = field(default_factory=MT5Config)
    studio: StudioConfig = field(default_factory=StudioConfig)
    arena: ArenaConfig = field(default_factory=ArenaConfig)
    paper: PaperConfig = field(default_factory=PaperConfig)
    news: NewsConfig = field(default_factory=NewsConfig)

    cache_ttl_seconds: int = 300
    http_timeout: int = 20

    # Ngưỡng quy đổi điểm -> verdict
    threshold_strong: float = 72.0
    threshold_ok: float = 58.0
    threshold_weak: float = 45.0

    @classmethod
    def load(cls, path: Path | None = None) -> "Config":
        p = path or CONFIG_PATH
        if not p.exists():
            return cls()
        raw: dict[str, Any] = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        cfg = cls()
        for k, v in raw.items():
            if k == "risk" and isinstance(v, dict):
                cfg.risk = RiskLimits(**{**cfg.risk.__dict__, **v})
            elif k == "weights" and isinstance(v, dict):
                cfg.weights = Weights(**{**cfg.weights.__dict__, **v})
            elif k == "llm" and isinstance(v, dict):
                cfg.llm = LLMConfig(**{**cfg.llm.__dict__, **v})
            elif k == "mt5" and isinstance(v, dict):
                cfg.mt5 = MT5Config(**{**cfg.mt5.__dict__, **v})
            elif k == "studio" and isinstance(v, dict):
                cfg.studio = StudioConfig(**{**cfg.studio.__dict__, **v})
            elif k == "arena" and isinstance(v, dict):
                cfg.arena = ArenaConfig(**{**cfg.arena.__dict__, **v})
            elif k == "paper" and isinstance(v, dict):
                cfg.paper = PaperConfig(**{**cfg.paper.__dict__, **v})
            elif k == "news" and isinstance(v, dict):
                cfg.news = NewsConfig(**{**cfg.news.__dict__, **v})
            elif hasattr(cfg, k):
                setattr(cfg, k, v)
        return cfg

    def desk_weight(self, desk_value: str) -> float:
        return float(getattr(self.weights, desk_value, 1.0))


_cfg: Config | None = None


def get_config() -> Config:
    global _cfg
    if _cfg is None:
        _cfg = Config.load()
    return _cfg
