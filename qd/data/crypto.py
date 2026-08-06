"""Dữ liệu phái sinh & vi cấu trúc của Binance (chỉ áp dụng cho crypto)."""

from __future__ import annotations

from qd.data.http import cached_json, plain
from qd.data.symbols import SymbolSpec


def funding_rate(spec: SymbolSpec, limit: int = 30) -> list[dict]:
    url = (f"https://fapi.binance.com/fapi/v1/fundingRate"
           f"?symbol={spec.provider_symbol}&limit={limit}")
    return cached_json(f"funding:{spec.provider_symbol}", lambda: plain().get_json(url))


def open_interest(spec: SymbolSpec, period: str = "1h", limit: int = 48) -> list[dict]:
    url = (f"https://fapi.binance.com/futures/data/openInterestHist"
           f"?symbol={spec.provider_symbol}&period={period}&limit={limit}")
    return cached_json(f"oi:{spec.provider_symbol}:{period}", lambda: plain().get_json(url))


def long_short_ratio(spec: SymbolSpec, period: str = "1h", limit: int = 48) -> list[dict]:
    url = (f"https://fapi.binance.com/futures/data/globalLongShortAccountRatio"
           f"?symbol={spec.provider_symbol}&period={period}&limit={limit}")
    return cached_json(f"lsr:{spec.provider_symbol}:{period}", lambda: plain().get_json(url))


def orderbook(spec: SymbolSpec, limit: int = 500) -> dict:
    url = f"https://api.binance.com/api/v3/depth?symbol={spec.provider_symbol}&limit={limit}"
    return cached_json(f"depth:{spec.provider_symbol}", lambda: plain().get_json(url), ttl=30)
