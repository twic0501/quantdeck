"""Execution desk — chất lượng mức giá vào, bản đồ thanh khoản, chi phí trượt giá."""

from __future__ import annotations

import numpy as np

from qd.analysis import indicators as ta
from qd.analysis.context import Context
from qd.analysis.registry import method, ok
from qd.analysis.sessions import TRAITS
from qd.core.types import Desk, Direction, Evidence, Feed


@method("level_quality", "Chất lượng mức giá vào lệnh", Desk.EXECUTION,
        requires=(Feed.OHLCV_MTF,), weight=1.1)
def level_quality(ctx: Context):
    """Entry có tựa vào một mức thật không, hay là con số vẽ giữa khoảng trống?

    Mức đáng tin là mức giá đã PHẢN ỨNG nhiều lần trong quá khứ. Vào lệnh giữa
    khoảng trống nghĩa là không có gì đỡ khi giá đi ngược.
    """
    df = ctx.mtf
    if len(df) < 80:
        return ok(level_quality.spec, 0, "Khong du nen.", confidence=0.2)

    highs, lows = ta.recent_swings(df, left=3, right=3, count=12)
    levels = [p for _, p in highs] + [p for _, p in lows]
    if not levels:
        return ok(level_quality.spec, 0, "Khong tim thay muc dao dong.", confidence=0.3)

    atr_v = ta.last(ta.atr(df), 0.0) or 1e-9
    px = ctx.idea.entry
    # Gộp các mức nằm gần nhau (trong 0.35 ATR) thành một vùng, đếm số lần chạm.
    clusters: list[list[float]] = []
    for lv in sorted(levels):
        if clusters and abs(lv - clusters[-1][-1]) < atr_v * 0.35:
            clusters[-1].append(lv)
        else:
            clusters.append([lv])

    zones = [(float(np.mean(c)), len(c)) for c in clusters]
    zones.sort(key=lambda z: abs(z[0] - px))
    near, touches = zones[0]
    dist_atr = abs(near - px) / atr_v

    ev = [
        Evidence("Vung gia gan entry nhat",
                 f"{near:.2f} - da phan ung {touches} lan, cach entry {dist_atr:.2f} ATR"),
        Evidence("So vung tim duoc", f"{len(zones)} vung trong {len(df)} nen"),
    ]

    if dist_atr < 0.5:
        score = 0.35 + min(touches, 4) * 0.12
        ev.append(Evidence("Danh gia", "Entry tua sat mot vung gia that.", 1))
    elif dist_atr < 1.2:
        score = 0.15
        ev.append(Evidence("Danh gia", "Entry gan vung gia, con chap nhan duoc.", 0))
    else:
        score = -0.4
        ev.append(Evidence("Danh gia",
                           f"Entry nam giua khoang trong ({dist_atr:.1f} ATR toi vung gan nhat) "
                           f"- khong co gi do khi gia di nguoc.", -1))

    # TP phải nằm TRƯỚC vùng cản, không phải sau nó.
    if ctx.idea.targets:
        d = ctx.idea.direction.sign
        tp = ctx.idea.targets[0]
        blockers = [z for z, _ in zones
                    if ((px < z < tp) if d > 0 else (tp < z < px))]
        if blockers:
            nearest_block = min(blockers, key=lambda z: abs(z - px))
            ev.append(Evidence("Can truoc TP1",
                               f"{len(blockers)} vung nam giua entry va TP1, gan nhat {nearest_block:.2f} "
                               f"- TP1 nen dat truoc muc nay.", -1))
            score -= 0.25
        else:
            ev.append(Evidence("Duong toi TP1", "Khong co vung can dang ke chan truoc.", 1))
            score += 0.15

    return ok(level_quality.spec, score, f"Entry cach vung gia gan nhat {dist_atr:.2f} ATR.",
              ev, confidence=0.8)


@method("liquidity_map", "Bản đồ thanh khoản và chi phí trượt giá", Desk.EXECUTION,
        requires=(Feed.OHLCV_LTF,), weight=0.9)
def liquidity_map(ctx: Context):
    """Cụm đỉnh/đáy bằng nhau là nơi lệnh dừng lỗ nằm dày.

    Giá thường bị đẩy tới đó để lấy thanh khoản rồi mới quay đầu. Nếu SL của
    mình nằm ngay sau một cụm như vậy thì khả năng cao mình là phần thanh khoản
    đó. Đây là góc nhìn quan trọng nhất mà Execution desk đóng góp.
    """
    df = ctx.ltf
    if len(df) < 80:
        return ok(liquidity_map.spec, 0, "Khong du nen.", confidence=0.2)

    atr_v = ta.last(ta.atr(df), 0.0) or 1e-9
    highs, lows = ta.recent_swings(df, left=2, right=2, count=20)
    d = ctx.idea.direction.sign
    ev: list[Evidence] = []
    score = 0.1

    def equal_cluster(points, tol):
        out = []
        vals = sorted(p for _, p in points)
        cur = [vals[0]] if vals else []
        for v in vals[1:]:
            if abs(v - cur[-1]) < tol:
                cur.append(v)
            else:
                if len(cur) >= 2:
                    out.append((float(np.mean(cur)), len(cur)))
                cur = [v]
        if len(cur) >= 2:
            out.append((float(np.mean(cur)), len(cur)))
        return out

    tol = atr_v * 0.25
    eq_high = equal_cluster(highs, tol) if highs else []
    eq_low = equal_cluster(lows, tol) if lows else []

    # Với lệnh MUA, SL nằm dưới -> nguy hiểm là cụm đáy bằng nhau ngay dưới SL.
    pools = eq_low if d > 0 else eq_high
    sl = ctx.idea.stop
    if pools:
        for lvl, n in pools:
            ev.append(Evidence("Cum thanh khoan",
                               f"{lvl:.2f} - {n} lan cham gan bang nhau (stop nam day o day)"))
        danger = [lvl for lvl, _ in pools
                  if ((sl < lvl < ctx.idea.entry) if d > 0
                      else (ctx.idea.entry < lvl < sl))]
        if danger:
            ev.append(Evidence("Canh bao",
                               f"Co {len(danger)} cum thanh khoan nam GIUA entry va SL "
                               f"- gia rat hay quet qua day truoc khi di dung huong.", -1))
            score -= 0.35
        else:
            beyond = [lvl for lvl, _ in pools
                      if ((lvl < sl) if d > 0 else (lvl > sl))]
            if beyond:
                ev.append(Evidence("Tot",
                                   "Cum thanh khoan nam NGOAI SL - SL duoc bao ve phia sau no.", 1))
                score += 0.3
    else:
        ev.append(Evidence("Cum thanh khoan", "Khong thay cum dinh/day bang nhau ro rang."))

    # Ước tính chi phí trượt giá theo thanh khoản phiên.
    sess = ctx.session
    liq = TRAITS[sess]["liquidity"] if sess else 0.5
    slip_atr = 0.04 / max(liq, 0.1)
    slip = slip_atr * atr_v
    cost_r = slip / ctx.idea.risk_per_unit if ctx.idea.risk_per_unit else 0
    ev.append(Evidence("Truot gia uoc tinh",
                       f"~{slip:.2f} diem trong {sess.vi if sess else 'phien hien tai'} "
                       f"= {cost_r:.1%} cua rui ro moi lenh",
                       -1 if cost_r > 0.08 else 0))
    if cost_r > 0.08:
        score -= 0.2

    return ok(liquidity_map.spec, score, "Da ra soat ban do thanh khoan.", ev, confidence=0.7)
