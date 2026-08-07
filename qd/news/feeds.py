"""Nguồn tin RSS + từ khoá lọc.

Bài học khi kiểm nguồn (2026-08-07): **feed RSS có thể đứng yên mà vẫn trả HTTP
200.** Feed WSJ Markets trả đủ 20 mục, đúng định dạng, nhưng mục mới nhất đề
ngày 27/01/2025 — cũ hơn 13.000 giờ. Nếu chỉ kiểm mã trạng thái thì tưởng nguồn
còn sống. Vì vậy `rss.py` có ngưỡng tuổi và `qd doctor` báo tuổi mục mới nhất
của từng feed.

Trục chính là **Google News RSS theo truy vấn**: nó tổng hợp từ hàng trăm báo,
luôn tươi, và quan trọng nhất là lọc được ĐÚNG chủ đề ngay từ nguồn thay vì kéo
tin tạp rồi lọc bằng từ khoá ở phía mình.
"""

from __future__ import annotations

from urllib.parse import quote

from qd.core.types import Market

GOOGLE_NEWS = ("https://news.google.com/rss/search"
               "?q={q}&hl=en-US&gl=US&ceid=US:en")


def google_feed(query: str, days: int = 2) -> str:
    return GOOGLE_NEWS.format(q=quote(f"{query} when:{days}d"))


# Truy vấn Google News riêng cho từng mã — nguồn tin chính, luôn tươi.
QUERIES: dict[str, tuple[str, ...]] = {
    "XAUUSD": ('"gold price" OR bullion OR XAUUSD',
               'Federal Reserve interest rate OR inflation CPI'),
    "XAGUSD": ('"silver price" OR XAGUSD',),
    "WTI": ('"oil price" OR "crude oil" OR OPEC',),
    "EURUSD": ('EURUSD OR "euro dollar" OR ECB rate',),
    "DXY": ('"dollar index" OR DXY OR "US dollar" Federal Reserve',),
    "BTCUSDT": ('bitcoin price OR BTC',),
}

# Feed tĩnh giữ lại — đã kiểm còn cập nhật.
STATIC: list[tuple[str, str, float, tuple[Market, ...]]] = [
    ("Fed - thong cao tien te", "https://www.federalreserve.gov/feeds/press_monetary.xml",
     1.0, (Market.COMMODITY, Market.FOREX, Market.US_STOCK, Market.INDEX)),
    ("Fed - bai phat bieu", "https://www.federalreserve.gov/feeds/speeches.xml",
     1.0, (Market.COMMODITY, Market.FOREX, Market.US_STOCK, Market.INDEX)),
    ("BEA - du lieu kinh te", "https://apps.bea.gov/rss/rss.xml",
     1.0, (Market.COMMODITY, Market.FOREX, Market.US_STOCK, Market.INDEX)),
    ("CNBC Finance", "https://www.cnbc.com/id/100003114/device/rss/rss.html",
     0.8, (Market.COMMODITY, Market.FOREX, Market.US_STOCK, Market.INDEX)),
    ("MarketWatch", "https://www.marketwatch.com/rss/topstories",
     0.6, (Market.COMMODITY, Market.FOREX, Market.US_STOCK, Market.INDEX)),
    ("Mining.com", "https://www.mining.com/feed/",
     0.6, (Market.COMMODITY,)),
    ("CoinDesk", "https://www.coindesk.com/arc/outboundfeeds/rss/",
     0.8, (Market.CRYPTO,)),
    ("Cointelegraph", "https://cointelegraph.com/rss",
     0.6, (Market.CRYPTO,)),
    ("CafeF - chung khoan", "https://cafef.vn/thi-truong-chung-khoan.rss",
     0.7, (Market.VN_STOCK,)),
    ("VnEconomy - chung khoan", "https://vneconomy.vn/chung-khoan.rss",
     0.7, (Market.VN_STOCK,)),
]

# Hai bậc từ khoá dùng để lọc feed TĨNH (feed Google đã đúng chủ đề sẵn).
#   PRIMARY  - nhắc thẳng tới tài sản. Một từ là đủ.
#   SECONDARY- yếu tố chi phối gián tiếp. Phải >= 2 từ mới giữ.
# Chia hai bậc vì tin "billion-dollar movie" khớp chữ "dollar" nhưng không liên
# quan gì tới vàng — lọc một bậc sẽ nuốt hết loại rác đó.
PRIMARY: dict[str, tuple[str, ...]] = {
    "XAUUSD": ("gold", "bullion", "xau", "precious metal", "vang"),
    "XAGUSD": ("silver", "xag", "bac", "precious metal"),
    "WTI": ("oil", "crude", "opec", "wti", "brent"),
    "EURUSD": ("euro", "eurozone", "ecb"),
    "DXY": ("dxy", "dollar index", "greenback"),
    "BTCUSDT": ("bitcoin", "btc", "crypto"),
}

SECONDARY: dict[str, tuple[str, ...]] = {
    "XAUUSD": ("fed", "fomc", "powell", "inflation", "cpi", "rate cut", "rate hike",
               "interest rate", "treasury yield", "real yield", "safe haven",
               "dollar index", "central bank"),
    "XAGUSD": ("fed", "inflation", "industrial demand", "dollar index"),
    "WTI": ("supply", "inventory", "sanction", "production cut", "demand"),
    "EURUSD": ("fed", "dollar index", "inflation", "interest rate"),
    "DXY": ("fed", "fomc", "treasury yield", "inflation", "interest rate"),
    "BTCUSDT": ("etf", "halving", "sec", "regulation", "liquidation"),
}


def keywords_for(canonical: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    return PRIMARY.get(canonical, (canonical.lower(),)), SECONDARY.get(canonical, ())


def feeds_for(canonical: str, market: Market) -> list[tuple[str, str, float, bool]]:
    """Trả [(ten, url, do_tin_cay, da_dung_chu_de)].

    `da_dung_chu_de=True` nghĩa là nguồn đã lọc sẵn theo truy vấn, phía mình
    không cần lọc từ khoá nữa.
    """
    out: list[tuple[str, str, float, bool]] = []
    for i, q in enumerate(QUERIES.get(canonical, ())):
        out.append((f"Google News #{i + 1}", google_feed(q), 0.85, True))
    for n, u, w, mk in STATIC:
        if market in mk:
            out.append((n, u, w, False))
    return out
