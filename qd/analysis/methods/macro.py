"""Macro / Strategist desk — regime, bối cảnh phiên, Market Profile, liên thị trường.

Với vàng đây là bàn nặng ký nhất: giá vàng bị chi phối bởi lợi suất thực và
đồng USD nhiều hơn bất kỳ hình mẫu nến nào.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from qd.analysis import indicators as ta
from qd.analysis.context import Context
from qd.analysis.registry import method, ok
from qd.analysis.sessions import TRAITS, session_ranges
from qd.core.types import Desk, Direction, Evidence, Feed, Regime


@method("regime_fit", "Regime có ủng hộ hướng lệnh không", Desk.MACRO,
        requires=(Feed.OHLCV_HTF,), weight=1.4)
def regime_fit(ctx: Context):
    """So hướng lệnh với regime khung cao.

    Đánh ngược regime xu hướng là kiểu thua đắt nhất và hay gặp nhất: chỉ báo
    vẫn báo quá mua/quá bán, nhưng giá cứ đi tiếp.
    """
    r = ctx.regime
    if r is None:
        return ok(regime_fit.spec, 0, "Chua xac dinh duoc regime.", confidence=0.2)

    d = ctx.idea.direction.sign
    ev = [Evidence("Regime", f"{r.regime.vi} (tin cay {r.confidence:.0%}, ADX={r.adx:.1f})")]
    ev += [Evidence("Can cu", x) for x in r.reasons]
    ev.append(Evidence("Cach danh hop regime", r.playbook()))

    if r.is_trending:
        aligned = r.direction_bias == d
        score = (0.85 if aligned else -0.85) * r.confidence
        ev.append(Evidence(
            "Doi chieu",
            f"Lenh {ctx.idea.direction.vi} {'THUAN' if aligned else 'NGUOC'} regime.",
            1 if aligned else -1))
        msg = ("Thuan xu huong khung cao." if aligned
               else "NGUOC xu huong khung cao - day la loai lenh thua dat nhat.")
        return ok(regime_fit.spec, score, msg, ev, confidence=r.confidence)

    if r.regime is Regime.SQUEEZE:
        ev.append(Evidence("Doi chieu",
                           "Dang nen bien dong: chua co huong de thuan theo.", 0))
        return ok(regime_fit.spec, -0.15,
                  "Nen bien dong - doan huong truoc khi bung la danh cuoc.",
                  ev, confidence=0.6)

    if r.regime is Regime.HIGH_VOL:
        ev.append(Evidence("Doi chieu",
                           f"ATR/gia = {r.atr_pct:.2f}% - SL thong thuong de bi quet.", -1))
        return ok(regime_fit.spec, -0.35,
                  "Bien dong cao - giam khoi luong hoac dung ngoai.",
                  ev, confidence=0.7)

    ev.append(Evidence("Doi chieu", "Thi truong di ngang - khong co xu huong de thuan.", 0))
    return ok(regime_fit.spec, -0.1, "Di ngang: uu tien fade bien, dung duoi break.",
              ev, confidence=r.confidence)


@method("market_profile", "Vị trí giá so với vùng giá trị", Desk.MACRO,
        requires=(Feed.OHLCV_INTRADAY,), weight=1.2)
def market_profile(ctx: Context):
    """Giá đang ở đâu so với value area — câu hỏi mở đầu của Market Profile.

    Mua ở dưới value area trong xu hướng tăng là mua rẻ; mua ở trên value area
    là đuổi giá. Cùng một tín hiệu chỉ báo, hai chất lượng hoàn toàn khác nhau.
    """
    if not ctx.profiles:
        return ok(market_profile.spec, 0, "Chua dung duoc profile.", confidence=0.2)

    today = ctx.today_profile()
    yday = ctx.yesterday_profile()
    px = ctx.idea.entry
    d = ctx.idea.direction.sign
    ev: list[Evidence] = []
    score = 0.0

    ref = yday or today
    loc = ref.location(px)
    ev.append(Evidence(
        "Vung gia tri hom truoc" if yday else "Vung gia tri hom nay",
        f"VAL={ref.val:.2f} POC={ref.poc:.2f} VAH={ref.vah:.2f} | entry {px:.2f} nam {loc}"))

    # Mua dưới value / bán trên value = vào ở giá lợi thế.
    if loc == "duoi_value":
        score += 0.5 * d
        ev.append(Evidence("Loi the gia", "Entry DUOI vung gia tri: tot cho MUA, xau cho BAN.", d))
    elif loc == "tren_value":
        score -= 0.5 * d
        ev.append(Evidence("Loi the gia", "Entry TREN vung gia tri: tot cho BAN, xau cho MUA.", -d))
    else:
        ev.append(Evidence("Loi the gia", "Entry trong vung gia tri: khong co loi the, de bi vat.", 0))
        score -= 0.15

    if today and today.day_type:
        note = {
            "range_hep": "Ngay bi nhot trong Initial Balance -> fade bien, dung duoi break.",
            "binh_thuong": "Ngay binh thuong.",
            "mo_rong": "Ngay mo rong bien -> break co gia tri.",
            "xu_huong": "NGAY XU HUONG -> dung bat dao roi, chi di thuan chieu.",
        }.get(today.day_type, "")
        ev.append(Evidence("Loai ngay", f"{today.day_type} - {note}"))
        if today.day_type == "xu_huong" and ctx.regime and ctx.regime.direction_bias == -d:
            score -= 0.3
            ev[-1].stance = -1

    from qd.analysis.profile import naked_poc
    npoc = naked_poc(ctx.profiles, px)
    if npoc:
        nearest = npoc[0]
        dist_atr = abs(nearest - px) / ctx.atr_ltf if ctx.atr_ltf else 99
        toward = np.sign(nearest - px) == d
        ev.append(Evidence(
            "POC chua test lai",
            f"{nearest:.2f} (cach {dist_atr:.1f} ATR, {'cung' if toward else 'nguoc'} huong lenh)",
            1 if toward and dist_atr < 4 else 0))
        if toward and dist_atr < 4:
            score += 0.2

    return ok(market_profile.spec, score,
              f"Entry nam {loc} so voi vung gia tri.", ev, confidence=0.85)


@method("session_timing", "Chất lượng thời điểm vào lệnh theo phiên", Desk.MACRO,
        requires=(Feed.OHLCV_INTRADAY,), weight=0.9)
def session_timing(ctx: Context):
    """Cùng một setup, vào trong phiên Á và vào lúc London–NY giao nhau là hai
    xác suất khác hẳn. Thanh khoản mỏng làm break dễ hỏng và spread ăn mòn R:R.
    """
    s = ctx.session
    if s is None:
        return ok(session_timing.spec, 0, "Khong xac dinh duoc phien.", confidence=0.2)

    tr = TRAITS[s]
    liq = tr["liquidity"]
    ev = [Evidence("Phien hien tai", f"{s.vi} - thanh khoan {liq:.0%}"),
          Evidence("Dac tinh", tr["note"])]

    score = (liq - 0.6) * 1.2  # 0.6 là mốc trung tính

    ranges = session_ranges(ctx.df(Feed.OHLCV_INTRADAY))
    from qd.core.types import Session
    asia = ranges.get(Session.ASIA)
    if asia and ctx.atr_ltf:
        ev.append(Evidence("Bien phien A",
                           f"H={asia.high:.2f} L={asia.low:.2f} rong={asia.width:.2f} "
                           f"({asia.width / ctx.atr_ltf:.1f} ATR)"))
        px = ctx.idea.entry
        if asia.low <= px <= asia.high and s in (Session.LONDON, Session.OVERLAP):
            ev.append(Evidence("Canh bao",
                               "Entry nam TRONG bien phien A - vung nay hay bi quet hai dau.", -1))
            score -= 0.2

    if not tr["breakout_ok"]:
        ev.append(Evidence("Luu y", "Phien nay khong hop de danh break.", -1))

    return ok(session_timing.spec, score, f"Vao lenh trong {s.vi}.", ev, confidence=0.8)


@method("intermarket", "Liên thị trường (DXY, lợi suất, VIX)", Desk.MACRO,
        requires=(Feed.INTERMARKET, Feed.OHLCV_HTF), weight=1.3)
def intermarket(ctx: Context):
    """Vàng không tự đi. Nó đi theo lợi suất thực và đồng USD.

    Ta đo tương quan LĂN 60 phiên thay vì dùng hằng số sách vở, vì quan hệ này
    thay đổi theo giai đoạn — có thời kỳ vàng và USD cùng tăng.
    """
    basket = ctx.feeds.get(Feed.INTERMARKET) or {}
    htf = ctx.df(Feed.OHLCV_HTF)
    if not basket or htf.empty:
        return ok(intermarket.spec, 0, "Thieu du lieu lien thi truong.", confidence=0.2)

    from qd.data.symbols import resolve
    from qd.data import providers
    try:
        own = providers.ohlcv(resolve(ctx.spec.canonical), "1d")["close"]
    except Exception:  # noqa: BLE001
        own = htf["close"]

    d = ctx.idea.direction.sign
    ev: list[Evidence] = []
    votes: list[float] = []

    for name, df in basket.items():
        if df.empty or len(df) < 70:
            continue
        joined = pd.concat([own.rename("a"), df["close"].rename("b")], axis=1).dropna()
        if len(joined) < 70:
            continue
        ra = joined["a"].pct_change()
        rb = joined["b"].pct_change()
        corr = float(ra.tail(60).corr(rb.tail(60)))
        if np.isnan(corr):
            continue

        mom = float(df["close"].iloc[-1] / df["close"].iloc[-6] - 1) * 100  # 5 phiên
        # corr > 0: bạn tăng thì ta tăng. corr < 0: bạn tăng thì ta giảm.
        implied = np.sign(corr) * np.sign(mom)
        strength = min(abs(corr), 1.0) * min(abs(mom) / 2, 1.0)
        vote = implied * strength
        votes.append(vote)

        ev.append(Evidence(
            name,
            f"5 phien {mom:+.2f}%, tuong quan 60 phien {corr:+.2f} "
            f"-> ham y {'TANG' if implied > 0 else 'GIAM'} cho {ctx.spec.canonical}",
            int(np.sign(vote * d)) if abs(vote) > 0.05 else 0))

    if not votes:
        return ok(intermarket.spec, 0, "Khong tinh duoc tuong quan.", confidence=0.2)

    consensus = float(np.mean(votes))
    score = consensus * d * 1.4
    agree = sum(1 for v in votes if np.sign(v) == d)
    ev.insert(0, Evidence("Tong hop",
                          f"{agree}/{len(votes)} chi so ham y cung huong lenh "
                          f"(diem dong thuan {consensus:+.2f})"))

    return ok(intermarket.spec, score,
              f"Boi canh lien thi truong {'ung ho' if score > 0 else 'khong ung ho'} lenh.",
              ev, confidence=0.8)
