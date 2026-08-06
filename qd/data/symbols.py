"""Nhận diện mã: từ chuỗi người dùng gõ -> thị trường + mã của từng nhà cung cấp."""

from __future__ import annotations

from dataclasses import dataclass

from qd.core.types import Market


@dataclass
class SymbolSpec:
    canonical: str          # tên chuẩn trong hệ thống
    market: Market
    provider: str           # yahoo | binance | dnse
    provider_symbol: str
    display: str
    pip: float              # bước giá nhỏ nhất dùng để tính rủi ro
    contract_size: float = 1.0   # 1 lot = bao nhiêu đơn vị
    quote: str = "USD"


# Bảng mã ưu tiên. Vàng đứng đầu vì là trọng tâm dự án.
KNOWN: dict[str, SymbolSpec] = {
    "XAUUSD": SymbolSpec("XAUUSD", Market.COMMODITY, "yahoo", "GC=F",
                         "Vang (XAU/USD)", pip=0.01, contract_size=100),
    "XAGUSD": SymbolSpec("XAGUSD", Market.COMMODITY, "yahoo", "SI=F",
                         "Bac (XAG/USD)", pip=0.001, contract_size=5000),
    "WTI": SymbolSpec("WTI", Market.COMMODITY, "yahoo", "CL=F",
                      "Dau WTI", pip=0.01, contract_size=1000),
    "EURUSD": SymbolSpec("EURUSD", Market.FOREX, "yahoo", "EURUSD=X",
                         "EUR/USD", pip=0.0001, contract_size=100_000),
    "GBPUSD": SymbolSpec("GBPUSD", Market.FOREX, "yahoo", "GBPUSD=X",
                         "GBP/USD", pip=0.0001, contract_size=100_000),
    "USDJPY": SymbolSpec("USDJPY", Market.FOREX, "yahoo", "USDJPY=X",
                         "USD/JPY", pip=0.01, contract_size=100_000),
    "DXY": SymbolSpec("DXY", Market.INDEX, "yahoo", "DX-Y.NYB",
                      "Chi so USD", pip=0.001),
    "SPX": SymbolSpec("SPX", Market.INDEX, "yahoo", "^GSPC", "S&P 500", pip=0.01),
    "VIX": SymbolSpec("VIX", Market.INDEX, "yahoo", "^VIX", "VIX", pip=0.01),
    "US10Y": SymbolSpec("US10Y", Market.INDEX, "yahoo", "^TNX",
                        "Loi suat TPCP My 10 nam", pip=0.001),
}

# Bí danh người dùng hay gõ
ALIAS: dict[str, str] = {
    "GOLD": "XAUUSD", "VANG": "XAUUSD", "XAU": "XAUUSD", "GC=F": "XAUUSD",
    "GC": "XAUUSD", "XAUUSD=X": "XAUUSD",
    "SILVER": "XAGUSD", "BAC": "XAGUSD", "XAG": "XAGUSD",
    "OIL": "WTI", "CL=F": "WTI", "DAU": "WTI",
    "USDX": "DXY", "DX-Y.NYB": "DXY",
    "SP500": "SPX", "^GSPC": "SPX",
}

VN_TICKERS = {
    "FPT", "VNM", "HPG", "VCB", "TCB", "MWG", "VIC", "VHM", "MSN", "SSI",
    "VND", "STB", "MBB", "ACB", "CTG", "BID", "GAS", "PLX", "POW", "REE",
    "DGC", "DCM", "DPM", "PNJ", "SAB", "VRE", "VJC", "HDB", "VPB", "SHB",
}


def resolve(symbol: str) -> SymbolSpec:
    """Chuỗi người dùng gõ -> SymbolSpec. Không đoán mò kiểu thị trường sai."""
    s = symbol.strip().upper().replace("/", "").replace("-", "")
    s = ALIAS.get(s, s)

    if s in KNOWN:
        return KNOWN[s]

    # Crypto: đuôi USDT/USDC/BUSD là quy ước Binance
    if s.endswith(("USDT", "USDC", "BUSD", "FDUSD")):
        return SymbolSpec(s, Market.CRYPTO, "binance", s, s, pip=0.01)

    # Cổ phiếu VN: 3 chữ cái và nằm trong danh sách sàn
    if len(s) == 3 and s.isalpha() and s in VN_TICKERS:
        return SymbolSpec(s, Market.VN_STOCK, "dnse", s, f"{s} (HOSE/HNX)", pip=1.0)

    # Đuôi .VN ép về sàn Việt Nam
    if s.endswith(".VN"):
        base = s[:-3]
        return SymbolSpec(base, Market.VN_STOCK, "dnse", base, f"{base} (HOSE/HNX)", pip=1.0)

    # Còn lại: coi là cổ phiếu Mỹ
    return SymbolSpec(s, Market.US_STOCK, "yahoo", s, s, pip=0.01)
