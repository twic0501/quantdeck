"""Bộ nạp dữ liệu — dựng Context đầy đủ cho một ý định vào lệnh.

Chỉ nạp feed mà các phương pháp đang bật thực sự cần (`registry.required_feeds`).
Feed nào lấy không được thì để trống và ghi lời cảnh báo — phương pháp phụ thuộc
nó sẽ tự bị đánh SKIPPED chứ hệ thống không sập.
"""

from __future__ import annotations

import pandas as pd

from qd.analysis.context import Context
from qd.analysis.profile import daily_profiles
from qd.analysis.regime import detect as detect_regime
from qd.analysis.sessions import current_session
from qd.core.config import Config, get_config
from qd.core.types import Feed, Market, TradeIdea
from qd.data import providers
from qd.data.symbols import SymbolSpec, resolve

# Rổ liên thị trường — với vàng đây là nhóm chi phối giá mạnh nhất.
INTERMARKET_BASKET = {
    "DXY": "DX-Y.NYB",   # sức mạnh đồng USD - quan hệ nghịch với vàng
    "US10Y": "^TNX",     # lợi suất danh nghĩa 10 năm
    "TIP": "TIP",        # ETF trái phiếu chống lạm phát -> proxy lợi suất thực
    "VIX": "^VIX",       # khẩu vị rủi ro
    "SPX": "^GSPC",      # chứng khoán Mỹ
}


def _safe(fn, ctx: Context, label: str):
    try:
        return fn()
    except Exception as e:  # noqa: BLE001 - thiếu 1 feed không được làm sập cả lượt
        ctx.warnings.append(f"{label}: {type(e).__name__}: {str(e)[:120]}")
        return None


def build(idea: TradeIdea, cfg: Config | None = None,
          feeds_needed: set[Feed] | None = None) -> Context:
    cfg = cfg or get_config()
    spec = resolve(idea.symbol)
    if idea.market is None:
        idea.market = spec.market

    ctx = Context(idea=idea, spec=spec, cfg=cfg)

    if feeds_needed is None:
        from qd.analysis.registry import required_feeds
        feeds_needed = required_feeds()

    # ---------------- giá đa khung ----------------
    tf_map = {
        Feed.OHLCV_LTF: idea.ltf,
        Feed.OHLCV_MTF: idea.mtf,
        Feed.OHLCV_HTF: idea.htf,
        Feed.OHLCV_INTRADAY: "15m",
    }
    for feed, tf in tf_map.items():
        if feed not in feeds_needed:
            continue
        df = _safe(lambda tf=tf: providers.ohlcv(spec, tf), ctx, f"nen {tf}")
        if df is not None and not df.empty:
            ctx.feeds[feed] = df

    # ---------------- bối cảnh dẫn xuất ----------------
    if not ctx.htf.empty:
        ctx.regime = detect_regime(ctx.htf)
    elif not ctx.mtf.empty:
        ctx.regime = detect_regime(ctx.mtf)
    ctx.session = current_session()

    intraday = ctx.feeds.get(Feed.OHLCV_INTRADAY)
    if isinstance(intraday, pd.DataFrame) and not intraday.empty:
        ctx.profiles = daily_profiles(intraday, days=12)

    # ---------------- liên thị trường ----------------
    if Feed.INTERMARKET in feeds_needed:
        basket: dict[str, pd.DataFrame] = {}
        for name, sym in INTERMARKET_BASKET.items():
            s = SymbolSpec(name, Market.INDEX, "yahoo", sym, name, pip=0.01)
            d = _safe(lambda s=s: providers.ohlcv(s, "1d"), ctx, f"lien thi truong {name}")
            if d is not None and not d.empty:
                basket[name] = d
        if basket:
            ctx.feeds[Feed.INTERMARKET] = basket

    # ---------------- tin tức ----------------
    if Feed.NEWS in feeds_needed:
        from qd.news.rss import fetch_news
        items = _safe(lambda: fetch_news(spec), ctx, "tin RSS")
        if items:
            ctx.feeds[Feed.NEWS] = items

    # ---------------- lịch sự kiện ----------------
    if Feed.CALENDAR in feeds_needed:
        from qd.news.calendar import upcoming_events
        evs = _safe(lambda: upcoming_events(spec), ctx, "lich su kien")
        if evs:
            ctx.feeds[Feed.CALENDAR] = evs

    # ---------------- phái sinh crypto ----------------
    if spec.market is Market.CRYPTO:
        from qd.data import crypto
        if Feed.FUNDING in feeds_needed:
            v = _safe(lambda: crypto.funding_rate(spec), ctx, "funding")
            if v:
                ctx.feeds[Feed.FUNDING] = v
        if Feed.OPEN_INTEREST in feeds_needed:
            v = _safe(lambda: crypto.open_interest(spec), ctx, "open interest")
            if v:
                ctx.feeds[Feed.OPEN_INTEREST] = v
        if Feed.ORDERBOOK in feeds_needed:
            v = _safe(lambda: crypto.orderbook(spec), ctx, "orderbook")
            if v:
                ctx.feeds[Feed.ORDERBOOK] = v

    return ctx
