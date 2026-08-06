"""Portfolio Mgmt + Data Engineering desk."""

from __future__ import annotations

from datetime import datetime, timezone

import numpy as np
import pandas as pd

from qd.analysis import indicators as ta
from qd.analysis.context import Context
from qd.analysis.registry import method, ok
from qd.core.types import Desk, Evidence, Feed
from qd.data.providers import tf_minutes


@method("correlation_exposure", "Trùng lặp rủi ro với vị thế đang mở", Desk.PORTFOLIO,
        requires=(), weight=1.0, can_veto=True)
def correlation_exposure(ctx: Context):
    """Ba lệnh tương quan cao là một lệnh gấp ba, không phải ba lệnh riêng.

    Long vàng + short DXY + long bạc trông như phân tán, thực chất cùng một
    đặt cược. Đây là kiểu vỡ tài khoản mà người mới không thấy trước.
    """
    from qd.data import providers
    from qd.data.symbols import resolve
    from qd.journal.db import open_positions

    opens = open_positions()
    lim = ctx.cfg.risk
    if not opens:
        return ok(correlation_exposure.spec, 0.35, "Khong co vi the dang mo.",
                  [Evidence("Danh muc", "Trong - lenh nay doc lap.")], confidence=1.0)

    try:
        own = providers.ohlcv(ctx.spec, "1d")["close"].pct_change()
    except Exception:  # noqa: BLE001
        return ok(correlation_exposure.spec, 0, "Khong lay duoc lich su de tinh tuong quan.",
                  confidence=0.2)

    d = 1 if ctx.idea.direction.value == "long" else -1
    ev = [Evidence("Vi the dang mo", f"{len(opens)} lenh")]
    effective = ctx.idea.risk_pct  # rủi ro gộp sau khi quy đổi tương quan

    for p in opens:
        try:
            other = providers.ohlcv(resolve(p["symbol"]), "1d")["close"].pct_change()
        except Exception:  # noqa: BLE001
            continue
        j = pd.concat([own.rename("a"), other.rename("b")], axis=1).dropna()
        if len(j) < 40:
            continue
        corr = float(j["a"].tail(60).corr(j["b"].tail(60)))
        if np.isnan(corr):
            continue
        od = 1 if p["direction"] == "long" else -1
        # Cùng hướng + tương quan dương = cộng dồn rủi ro.
        overlap = corr * d * od
        contrib = overlap * float(p["risk_pct"] or 0)
        effective += max(contrib, 0)
        ev.append(Evidence(
            f"#{p['id']} {p['symbol']} {p['direction']}",
            f"tuong quan {corr:+.2f}, rui ro {p['risk_pct']:.1f}% "
            f"-> {'CONG DON' if overlap > 0.3 else 'bu tru' if overlap < -0.3 else 'doc lap'} "
            f"({contrib:+.2f}%)",
            -1 if overlap > 0.5 else (1 if overlap < -0.3 else 0)))

    ev.append(Evidence("Rui ro gop sau tuong quan",
                       f"{effective:.2f}% (han muc {lim.max_correlated_exposure_pct}%)",
                       -1 if effective > lim.max_correlated_exposure_pct else 1))

    if effective > lim.max_correlated_exposure_pct:
        return ok(correlation_exposure.spec, -1.0,
                  f"PHU QUYET: rui ro gop {effective:.2f}% vuot han muc.",
                  ev, confidence=0.85, veto=True,
                  veto_reason=(f"Cong ca tuong quan voi vi the dang mo, rui ro thuc te la "
                               f"{effective:.2f}% > han muc {lim.max_correlated_exposure_pct}%. "
                               f"Cac lenh nay cung mot dat cuoc."))

    score = 0.35 * (1 - effective / max(lim.max_correlated_exposure_pct, 1e-9))
    return ok(correlation_exposure.spec, score,
              f"Rui ro gop {effective:.2f}% con trong han muc.", ev, confidence=0.85)


@method("data_quality", "Độ tươi và độ sạch của dữ liệu", Desk.DATA,
        requires=(Feed.OHLCV_LTF,), weight=1.0, can_veto=True)
def data_quality(ctx: Context):
    """Phân tích trên dữ liệu cũ hoặc thủng lỗ là tự lừa mình.

    Bàn Data không đưa ý kiến về hướng; nó chỉ trả lời "số liệu này có dùng
    được không" — và có quyền chặn nếu không.
    """
    ev: list[Evidence] = []
    score = 0.5
    issues: list[str] = []

    for label, feed in (("LTF " + ctx.idea.ltf, Feed.OHLCV_LTF),
                        ("MTF " + ctx.idea.mtf, Feed.OHLCV_MTF),
                        ("HTF " + ctx.idea.htf, Feed.OHLCV_HTF)):
        df = ctx.df(feed)
        if df.empty:
            ev.append(Evidence(label, "KHONG CO DU LIEU", -1))
            issues.append(f"{label} rong")
            continue
        age_min = (datetime.now(timezone.utc) - df.index[-1]).total_seconds() / 60
        tf = {"LTF": ctx.idea.ltf, "MTF": ctx.idea.mtf, "HTF": ctx.idea.htf}[label.split()[0]]
        step = tf_minutes(tf)
        # Cho phép trễ 3 chu kỳ: thị trường nghỉ cuối tuần/đêm là bình thường.
        stale = age_min > step * 3

        # Đếm lỗ hổng: chênh lệch thời gian giữa hai nến liên tiếp lớn bất thường.
        deltas = pd.Series(df.index).diff().dt.total_seconds().div(60).dropna()
        expected = float(deltas.median()) if len(deltas) else step
        gaps = int((deltas > expected * 2.5).sum()) if len(deltas) else 0
        gap_pct = gaps / max(len(df), 1) * 100

        ev.append(Evidence(
            label,
            f"{len(df)} nen, moi nhat cach {age_min:.0f} phut, {gaps} lo hong ({gap_pct:.1f}%)",
            -1 if (stale or gap_pct > 8) else 1))
        if stale:
            issues.append(f"{label} cu {age_min:.0f} phut")
            score -= 0.25
        if gap_pct > 8:
            issues.append(f"{label} thung {gap_pct:.1f}%")
            score -= 0.2

    if ctx.warnings:
        for w in ctx.warnings[:4]:
            ev.append(Evidence("Canh bao khi nap", w, -1))
        score -= 0.1 * min(len(ctx.warnings), 3)

    ltf = ctx.ltf
    if ltf.empty:
        return ok(data_quality.spec, -1.0, "PHU QUYET: khong co du lieu gia.",
                  ev, confidence=1.0, veto=True,
                  veto_reason="Khong nap duoc nen khung vao lenh - moi phan tich deu vo nghia.")

    age_min = (datetime.now(timezone.utc) - ltf.index[-1]).total_seconds() / 60
    if age_min > tf_minutes(ctx.idea.ltf) * 20:
        return ok(data_quality.spec, -1.0,
                  f"PHU QUYET: du lieu cu {age_min / 60:.1f} gio.", ev, confidence=1.0,
                  veto=True,
                  veto_reason=(f"Nen moi nhat cach day {age_min / 60:.1f} gio - qua cu de "
                               f"ra quyet dinh vao lenh."))

    summary = "Du lieu du moi va lien tuc." if not issues else "Van de: " + "; ".join(issues)
    return ok(data_quality.spec, score, summary, ev, confidence=1.0)
