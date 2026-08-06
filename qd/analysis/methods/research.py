"""Research desk (Quant) — cấu trúc giá, động lượng, đa khung, biên lợi thế thống kê."""

from __future__ import annotations

import numpy as np
import pandas as pd

from qd.analysis import indicators as ta
from qd.analysis.context import Context
from qd.analysis.registry import method, ok
from qd.core.types import Desk, Direction, Evidence, Feed


@method("structure", "Cấu trúc đỉnh đáy (BOS / CHoCH)", Desk.RESEARCH,
        requires=(Feed.OHLCV_MTF,), weight=1.3)
def structure(ctx: Context):
    """Xu hướng đọc bằng CẤU TRÚC, không bằng chỉ báo.

    Tăng = đỉnh sau cao hơn và đáy sau cao hơn (HH/HL). Khi chuỗi đó gãy —
    Change of Character — là dấu hiệu sớm nhất và đáng tin nhất của đảo chiều,
    sớm hơn mọi tín hiệu cắt đường trung bình.
    """
    df = ctx.mtf
    if len(df) < 60:
        return ok(structure.spec, 0, "Khong du nen.", confidence=0.2)

    highs, lows = ta.recent_swings(df, left=3, right=3, count=4)
    if len(highs) < 2 or len(lows) < 2:
        return ok(structure.spec, 0, "Chua du dinh/day xac nhan.", confidence=0.3)

    hh = highs[-1][1] > highs[-2][1]
    hl = lows[-1][1] > lows[-2][1]
    lh = highs[-1][1] < highs[-2][1]
    ll = lows[-1][1] < lows[-2][1]

    d = ctx.idea.direction.sign
    ev = [
        Evidence("Dinh gan nhat",
                 f"{highs[-2][1]:.2f} -> {highs[-1][1]:.2f} ({'cao hon' if hh else 'thap hon'})"),
        Evidence("Day gan nhat",
                 f"{lows[-2][1]:.2f} -> {lows[-1][1]:.2f} ({'cao hon' if hl else 'thap hon'})"),
    ]

    if hh and hl:
        bias, label = 1, "TANG (HH + HL)"
    elif lh and ll:
        bias, label = -1, "GIAM (LH + LL)"
    else:
        bias, label = 0, "ROI - dinh/day khong dong thuan (giai doan chuyen tiep)"
    ev.insert(0, Evidence("Cau truc", label))

    score = 0.75 * bias * d if bias else -0.15

    # Phá cấu trúc: giá vượt hẳn đỉnh/đáy dao động gần nhất.
    px = float(df["close"].iloc[-1])
    if px > highs[-1][1]:
        ev.append(Evidence("Pha cau truc",
                           f"Gia {px:.2f} da vuot dinh {highs[-1][1]:.2f} -> BOS tang.", d))
        score += 0.3 * d
    elif px < lows[-1][1]:
        ev.append(Evidence("Pha cau truc",
                           f"Gia {px:.2f} da thung day {lows[-1][1]:.2f} -> BOS giam.", -d))
        score -= 0.3 * d

    # SL nên nằm ngoài đỉnh/đáy cấu trúc gần nhất, nếu không sẽ bị quét đúng chỗ.
    if ctx.idea.direction is Direction.LONG:
        prot = lows[-1][1]
        safe = ctx.idea.stop < prot
        ev.append(Evidence("Vi tri SL",
                           f"SL {ctx.idea.stop:.2f} {'nam ngoai' if safe else 'nam TRONG'} "
                           f"day cau truc {prot:.2f}", 1 if safe else -1))
    else:
        prot = highs[-1][1]
        safe = ctx.idea.stop > prot
        ev.append(Evidence("Vi tri SL",
                           f"SL {ctx.idea.stop:.2f} {'nam ngoai' if safe else 'nam TRONG'} "
                           f"dinh cau truc {prot:.2f}", 1 if safe else -1))
    if not safe:
        score -= 0.25

    return ok(structure.spec, score, f"Cau truc khung {ctx.idea.mtf}: {label}.",
              ev, confidence=0.85)


@method("momentum", "Động lượng và phân kỳ", Desk.RESEARCH,
        requires=(Feed.OHLCV_LTF, Feed.OHLCV_MTF), weight=1.0)
def momentum(ctx: Context):
    """RSI / MACD / Stochastic + phát hiện phân kỳ.

    RSI cao KHÔNG phải tín hiệu bán: trong xu hướng mạnh nó nằm vùng quá mua
    hàng tuần. Nó chỉ có nghĩa khi kèm phân kỳ hoặc khi thị trường đi ngang.
    """
    lt, mt = ctx.ltf, ctx.mtf
    if len(lt) < 60 or len(mt) < 60:
        return ok(momentum.spec, 0, "Khong du nen.", confidence=0.2)

    d = ctx.idea.direction.sign
    ev: list[Evidence] = []
    score = 0.0

    r_lt = ta.last(ta.rsi(lt["close"]), 50)
    r_mt = ta.last(ta.rsi(mt["close"]), 50)
    ev.append(Evidence("RSI", f"{ctx.idea.ltf}={r_lt:.1f} · {ctx.idea.mtf}={r_mt:.1f}"))

    trending = ctx.regime.is_trending if ctx.regime else False
    if trending:
        # Trong xu hướng, RSI thuận chiều là XÁC NHẬN chứ không phải cảnh báo.
        score += 0.35 * d * np.tanh((r_mt - 50) / 20)
        ev.append(Evidence("Doc RSI theo regime",
                           "Dang xu huong -> RSI thuan chieu la xac nhan, khong phai qua mua/ban."))
    else:
        if r_lt > 70:
            score -= 0.4 * d
            ev.append(Evidence("Qua mua", f"RSI {ctx.idea.ltf} = {r_lt:.1f} > 70 trong thi truong di ngang.", -d))
        elif r_lt < 30:
            score += 0.4 * d
            ev.append(Evidence("Qua ban", f"RSI {ctx.idea.ltf} = {r_lt:.1f} < 30 trong thi truong di ngang.", d))

    line, sig, hist = ta.macd(mt["close"])
    h_now, h_prev = ta.last(hist, 0), (hist.dropna().iloc[-2] if len(hist.dropna()) > 1 else 0)
    macd_dir = 1 if h_now > 0 else -1
    rising = h_now > h_prev
    score += 0.3 * macd_dir * d * (1.2 if rising and macd_dir == d else 0.8)
    ev.append(Evidence("MACD",
                       f"histogram {h_now:+.4f} ({'tang' if rising else 'giam'}), "
                       f"{'tren' if h_now > 0 else 'duoi'} duong 0",
                       int(macd_dir * d)))

    k, dd = ta.stochastic(lt)
    k_v = ta.last(k, 50)
    ev.append(Evidence("Stochastic", f"%K = {k_v:.1f}"))

    div = _divergence(mt, lookback=40)
    if div:
        kind, note = div
        aligned = (kind == "bull" and d > 0) or (kind == "bear" and d < 0)
        score += 0.45 if aligned else -0.45
        ev.append(Evidence("PHAN KY", note, 1 if aligned else -1))

    return ok(momentum.spec, score, "Dong luong " + ("thuan" if score * 1 > 0 else "nguoc") + " huong lenh.",
              ev, confidence=0.8)


def _divergence(df: pd.DataFrame, lookback: int = 40) -> tuple[str, str] | None:
    """Phân kỳ RSI: giá tạo đỉnh/đáy mới nhưng RSI thì không.

    Chỉ xét đỉnh/đáy ĐÃ XÁC NHẬN (có nến bên phải), nếu không sẽ là nhìn trước
    tương lai và mọi backtest dựa trên nó đều đẹp giả.
    """
    if len(df) < lookback + 10:
        return None
    sub = df.tail(lookback)
    r = ta.rsi(df["close"]).tail(lookback)
    sh, sl = ta.swing_points(sub, left=2, right=2)

    hi_idx = list(sub.index[sh])
    if len(hi_idx) >= 2:
        a, b = hi_idx[-2], hi_idx[-1]
        if sub.at[b, "high"] > sub.at[a, "high"] and r[b] < r[a]:
            return ("bear", f"Gia dinh cao hon ({sub.at[a,'high']:.2f} -> {sub.at[b,'high']:.2f}) "
                            f"nhung RSI thap hon ({r[a]:.1f} -> {r[b]:.1f}).")

    lo_idx = list(sub.index[sl])
    if len(lo_idx) >= 2:
        a, b = lo_idx[-2], lo_idx[-1]
        if sub.at[b, "low"] < sub.at[a, "low"] and r[b] > r[a]:
            return ("bull", f"Gia day thap hon ({sub.at[a,'low']:.2f} -> {sub.at[b,'low']:.2f}) "
                            f"nhung RSI cao hon ({r[a]:.1f} -> {r[b]:.1f}).")
    return None


@method("mtf_alignment", "Đồng thuận đa khung thời gian", Desk.RESEARCH,
        requires=(Feed.OHLCV_LTF, Feed.OHLCV_MTF, Feed.OHLCV_HTF), weight=1.2)
def mtf_alignment(ctx: Context):
    """Ba khung cùng nói một hướng thì xác suất khác hẳn một khung nói.

    Đây là bộ lọc rẻ nhất và hiệu quả nhất để loại các lệnh phản xu hướng
    ngẫu hứng.
    """
    d = ctx.idea.direction.sign
    ev: list[Evidence] = []
    votes: list[int] = []

    for label, df in (("Thap " + ctx.idea.ltf, ctx.ltf),
                      ("Trung " + ctx.idea.mtf, ctx.mtf),
                      ("Cao " + ctx.idea.htf, ctx.htf)):
        if len(df) < 60:
            continue
        c = df["close"]
        e20, e50 = ta.last(ta.ema(c, 20)), ta.last(ta.ema(c, 50))
        px = float(c.iloc[-1])
        adx_s, dip_s, dim_s = ta.adx(df)
        adx_v, dip, dim = ta.last(adx_s, 0), ta.last(dip_s, 0), ta.last(dim_s, 0)

        v = 0
        if px > e20 > e50:
            v = 1
        elif px < e20 < e50:
            v = -1
        elif px > e50:
            v = 1 if dip > dim else 0
        elif px < e50:
            v = -1 if dim > dip else 0
        votes.append(v)
        ev.append(Evidence(
            label,
            f"gia {px:.2f} vs EMA20 {e20:.2f} / EMA50 {e50:.2f}, ADX {adx_v:.0f} "
            f"-> {'tang' if v > 0 else 'giam' if v < 0 else 'trung tinh'}",
            int(v * d)))

    if not votes:
        return ok(mtf_alignment.spec, 0, "Khong du du lieu khung.", confidence=0.2)

    agree = sum(1 for v in votes if v == d)
    against = sum(1 for v in votes if v == -d)
    net = (agree - against) / len(votes)
    ev.insert(0, Evidence("Ket qua bo phieu",
                          f"{agree} thuan / {against} nguoc / {len(votes) - agree - against} trung tinh"))

    if agree == len(votes):
        ev.append(Evidence("Danh gia", "Ca ba khung dong thuan - dieu kien tot nhat.", 1))
    elif against == len(votes):
        ev.append(Evidence("Danh gia", "Ca ba khung phan doi - dung vao.", -1))

    return ok(mtf_alignment.spec, net, f"Dong thuan da khung: {net:+.2f}.", ev, confidence=0.9)


@method("stat_edge", "Biên lợi thế thống kê của setup", Desk.RESEARCH,
        requires=(Feed.OHLCV_MTF,), weight=1.4)
def stat_edge(ctx: Context):
    """Backtest ngay chính setup này trên lịch sử của mã.

    Cách làm: tìm mọi thời điểm quá khứ có bối cảnh GIỐNG hiện tại (cùng phía
    EMA50, RSI cùng vùng, ADX cùng mức), rồi mô phỏng đúng lệnh này — cùng
    khoảng cách SL/TP tính theo ATR — xem tỉ lệ chạm TP trước SL là bao nhiêu.

    Đây là câu trả lời duy nhất cho câu hỏi "setup này có lời không", và nó
    không quan tâm câu chuyện nghe hay tới đâu.
    """
    df = ctx.mtf
    if len(df) < 300:
        return ok(stat_edge.spec, 0, "Khong du lich su de kiem dinh.", confidence=0.2)

    c = df["close"]
    e50 = ta.ema(c, 50)
    r = ta.rsi(c)
    adx_s, _, _ = ta.adx(df)
    atr_s = ta.atr(df)

    above = bool(c.iloc[-1] > ta.last(e50))
    rsi_now = ta.last(r, 50)
    rsi_band = int(rsi_now // 10)
    adx_now = ta.last(adx_s, 0)
    adx_band = 0 if adx_now < 20 else (1 if adx_now < 30 else 2)

    # SL/TP quy về bội số ATR để so sánh được giữa các mức giá khác nhau.
    atr_now = ta.last(atr_s, 0)
    if atr_now <= 0:
        return ok(stat_edge.spec, 0, "ATR khong hop le.", confidence=0.2)
    sl_mult = ctx.idea.risk_per_unit / atr_now
    tp_mult = (abs(ctx.idea.targets[0] - ctx.idea.entry) / atr_now
               if ctx.idea.targets else sl_mult * 2)

    d = ctx.idea.direction.sign
    highs, lows = df["high"].to_numpy(), df["low"].to_numpy()
    closes = c.to_numpy()
    horizon = 60  # số nến tối đa giữ lệnh

    wins = losses = timeouts = 0
    # Dừng trước `horizon` nến cuối để mọi mẫu đều có đủ tương lai mà kiểm.
    for i in range(60, len(df) - horizon):
        if bool(closes[i] > e50.iloc[i]) != above:
            continue
        if np.isnan(r.iloc[i]) or int(r.iloc[i] // 10) != rsi_band:
            continue
        a = adx_s.iloc[i]
        if np.isnan(a):
            continue
        if (0 if a < 20 else (1 if a < 30 else 2)) != adx_band:
            continue
        atr_i = atr_s.iloc[i]
        if np.isnan(atr_i) or atr_i <= 0:
            continue

        entry = closes[i]
        stop = entry - d * sl_mult * atr_i
        targ = entry + d * tp_mult * atr_i

        for j in range(i + 1, i + horizon + 1):
            hit_sl = lows[j] <= stop if d > 0 else highs[j] >= stop
            hit_tp = highs[j] >= targ if d > 0 else lows[j] <= targ
            # Cùng một nến chạm cả hai -> tính THUA. Nến không cho biết cái nào
            # đến trước, và giả định lạc quan là cách làm đẹp backtest giả.
            if hit_sl:
                losses += 1
                break
            if hit_tp:
                wins += 1
                break
        else:
            timeouts += 1

    n = wins + losses + timeouts
    if n < 20:
        return ok(stat_edge.spec, 0,
                  f"Chi tim duoc {n} mau tuong tu - qua it de ket luan.",
                  [Evidence("So mau", f"{n} (can >= 20)")], confidence=0.25)

    decided = wins + losses
    wr = wins / decided if decided else 0.0
    rr = tp_mult / sl_mult if sl_mult else 0
    expectancy = wr * rr - (1 - wr)  # tính theo bội số R

    ev = [
        Evidence("Boi canh doi chieu",
                 f"gia {'tren' if above else 'duoi'} EMA50, RSI {rsi_band * 10}-{rsi_band * 10 + 9}, "
                 f"ADX {'<20' if adx_band == 0 else '20-30' if adx_band == 1 else '>30'}"),
        Evidence("Co mau", f"{n} lan tuong tu trong {len(df)} nen ({decided} lan co ket qua ro)"),
        Evidence("Ti le thang", f"{wr:.1%} ({wins} thang / {losses} thua / {timeouts} het gio)"),
        Evidence("Ky vong", f"{expectancy:+.2f}R moi lenh (R:R = {rr:.2f})",
                 1 if expectancy > 0 else -1),
    ]

    # Sai số chuẩn của tỉ lệ thắng — mẫu nhỏ thì đừng tin con số đẹp.
    se = np.sqrt(wr * (1 - wr) / decided) if decided else 1.0
    ev.append(Evidence("Do tin cay",
                       f"sai so chuan cua ti le thang +/-{se:.1%} "
                       f"-> khoang tin 95%: {max(0, wr - 2 * se):.0%}..{min(1, wr + 2 * se):.0%}"))

    score = float(np.tanh(expectancy * 1.5))
    conf = min(0.95, 0.3 + decided / 120)
    return ok(stat_edge.spec, score,
              f"Ky vong lich su {expectancy:+.2f}R tren {n} mau tuong tu.",
              ev, confidence=conf,
              win_rate=wr, expectancy=expectancy, samples=n)
