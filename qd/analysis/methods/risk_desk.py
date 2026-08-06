"""Risk desk — hạn mức, kích thước lệnh, chất lượng điểm dừng lỗ.

Đây là bàn duy nhất có quyền PHỦ QUYẾT nhiều nhất. Lý do: một lệnh sai hướng
làm mất 1R, còn một lệnh sai kích thước có thể xoá sổ tài khoản. Hai loại sai
đó không cùng hạng cân.
"""

from __future__ import annotations

import numpy as np

from qd.analysis import indicators as ta
from qd.analysis.context import Context
from qd.analysis.registry import method, ok
from qd.core.types import Desk, Direction, Evidence, Feed


@method("rr_check", "Tỉ lệ lời/lỗ (R:R)", Desk.RISK,
        requires=(), weight=1.3, can_veto=True)
def rr_check(ctx: Context):
    """R:R dưới ngưỡng thì tỉ lệ thắng phải cao phi thực tế mới hoà vốn.

    Ví dụ R:R = 1.0 cần thắng > 50% chỉ để hoà, chưa tính phí và trượt giá.
    """
    idea = ctx.idea
    lim = ctx.cfg.risk
    errs = idea.validate()
    if errs:
        return ok(rr_check.spec, -1.0, "Y dinh lenh sai logic.",
                  [Evidence("Loi", e, -1) for e in errs],
                  confidence=1.0, veto=True, veto_reason="; ".join(errs))

    if not idea.targets:
        return ok(rr_check.spec, -0.5, "Chua dat muc tieu chot loi.",
                  [Evidence("Thieu", "Khong co TP -> khong tinh duoc R:R.", -1)],
                  confidence=0.9)

    rr = idea.rr
    breakeven = 1 / (1 + rr) if rr > 0 else 1.0
    ev = [
        Evidence("R:R toi TP1", f"{rr:.2f} : 1 (rui ro {idea.risk_per_unit:.2f} diem)"),
        Evidence("R:R toi TP xa nhat", f"{idea.rr_final:.2f} : 1"),
        Evidence("Ti le thang hoa von", f"can thang > {breakeven:.1%} moi hoa von",
                 1 if rr >= lim.min_rr else -1),
        Evidence("Khoang cach SL", f"{idea.stop_pct:.2f}% tu gia vao"),
    ]

    if rr < lim.min_rr:
        return ok(rr_check.spec, -1.0,
                  f"PHU QUYET: R:R {rr:.2f} duoi nguong {lim.min_rr}.",
                  ev, confidence=1.0, veto=True,
                  veto_reason=(f"R:R = {rr:.2f} < muc toi thieu {lim.min_rr}. "
                               f"Can ti le thang > {breakeven:.0%} moi hoa von."))

    score = float(np.tanh((rr - lim.min_rr) * 0.8))
    return ok(rr_check.spec, score, f"R:R = {rr:.2f} dat nguong.", ev, confidence=1.0, rr=rr)


@method("stop_quality", "Chất lượng điểm dừng lỗ so với nhiễu giá", Desk.RISK,
        requires=(Feed.OHLCV_LTF,), weight=1.2, can_veto=True)
def stop_quality(ctx: Context):
    """SL đặt trong biên dao động thường ngày sẽ bị quét bởi nhiễu, không phải
    bởi việc mình đọc sai hướng. Thước đo là ATR.

    Dưới 1.0 ATR gần như chắc chắn bị quét. Trên 4 ATR thì SL quá rộng, khối
    lượng phải nhỏ tới mức lệnh mất ý nghĩa.
    """
    df = ctx.ltf
    atr_v = ta.last(ta.atr(df), 0.0)
    if atr_v <= 0:
        return ok(stop_quality.spec, 0, "Khong tinh duoc ATR.", confidence=0.2)

    mult = ctx.idea.risk_per_unit / atr_v
    ev = [
        Evidence("ATR khung " + ctx.idea.ltf, f"{atr_v:.2f} diem"),
        Evidence("Do rong SL", f"{ctx.idea.risk_per_unit:.2f} diem = {mult:.2f} ATR"),
    ]

    if mult < 0.8:
        return ok(stop_quality.spec, -1.0,
                  f"PHU QUYET: SL chi {mult:.2f} ATR - nam trong nhieu gia.",
                  ev + [Evidence("Ket luan",
                                 "Se bi quet boi dao dong thuong ngay, khong phai boi doc sai huong.", -1)],
                  confidence=0.95, veto=True,
                  veto_reason=(f"SL rong {mult:.2f} ATR (< 0.8). Gia dao dong {atr_v:.2f} "
                               f"diem moi nen la binh thuong - SL nay bi quet gan nhu chac chan."))

    if mult > 4.0:
        return ok(stop_quality.spec, -0.5,
                  f"SL rat rong ({mult:.2f} ATR) - khoi luong phai rat nho.",
                  ev + [Evidence("Ket luan", "Can xem lai muc tieu hoac chon khung nho hon.", -1)],
                  confidence=0.85)

    # Vùng đẹp là 1.5-3 ATR: đủ thoát nhiễu, chưa quá rộng.
    score = 1.0 - abs(mult - 2.2) / 2.2
    ev.append(Evidence("Danh gia",
                       "Nam trong vung hop ly (1.5-3 ATR)." if 1.5 <= mult <= 3
                       else "Ngoai vung toi uu 1.5-3 ATR.",
                       1 if 1.5 <= mult <= 3 else 0))
    return ok(stop_quality.spec, score, f"SL rong {mult:.2f} ATR.", ev,
              confidence=0.9, atr_multiple=mult)


@method("position_size", "Kích thước lệnh và hạn mức vốn", Desk.RISK,
        requires=(), weight=1.1, can_veto=True)
def position_size(ctx: Context):
    """Tính khối lượng từ rủi ro cho phép, và chặn nếu vượt hạn mức.

    Khối lượng là hệ quả của SL, không phải là con số chọn trước. Đảo thứ tự
    này là gốc của phần lớn tài khoản cháy.
    """
    idea = ctx.idea
    lim = ctx.cfg.risk
    acct = idea.account_size or ctx.cfg.account_size
    if idea.risk_per_unit <= 0:
        return ok(position_size.spec, -1.0, "Khong co rui ro xac dinh.",
                  confidence=1.0, veto=True, veto_reason="SL trung gia vao lenh.")

    risk_money = acct * idea.risk_pct / 100
    units = risk_money / idea.risk_per_unit
    lots = units / ctx.spec.contract_size if ctx.spec.contract_size else units
    notional = units * idea.entry

    ev = [
        Evidence("Von tai khoan", f"{acct:,.0f} {ctx.spec.quote}"),
        Evidence("Rui ro cho phep", f"{idea.risk_pct:.2f}% = {risk_money:,.2f} {ctx.spec.quote}"),
        Evidence("Khoi luong", f"{units:,.4f} don vi = {lots:,.4f} lot "
                               f"(1 lot = {ctx.spec.contract_size:g} don vi)"),
        Evidence("Gia tri danh nghia", f"{notional:,.0f} {ctx.spec.quote} "
                                       f"({notional / acct:.1f}x von)"),
    ]
    if idea.targets:
        ev.append(Evidence("Lai neu trung TP1",
                           f"{units * abs(idea.targets[0] - idea.entry):,.2f} {ctx.spec.quote}", 1))

    if idea.risk_pct > lim.max_risk_per_trade_pct:
        return ok(position_size.spec, -1.0,
                  f"PHU QUYET: rui ro {idea.risk_pct}% vuot han muc {lim.max_risk_per_trade_pct}%.",
                  ev, confidence=1.0, veto=True,
                  veto_reason=(f"Rui ro moi lenh {idea.risk_pct}% > han muc "
                               f"{lim.max_risk_per_trade_pct}% cua Risk desk."))

    score = 0.6 if idea.risk_pct <= lim.max_risk_per_trade_pct * 0.75 else 0.25
    ev.append(Evidence("Han muc", f"Trong gioi han {lim.max_risk_per_trade_pct}% moi lenh.", 1))
    return ok(position_size.spec, score,
              f"Khoi luong {lots:.4f} lot, rui ro {risk_money:,.0f} {ctx.spec.quote}.",
              ev, confidence=1.0, units=units, lots=lots, risk_money=risk_money)


@method("drawdown_guard", "Kill switch và sụt giảm vốn", Desk.RISK,
        requires=(), weight=0.9, can_veto=True)
def drawdown_guard(ctx: Context):
    """Đọc nhật ký giao dịch: đang thua sâu thì phải dừng, không phải gỡ.

    Gỡ lỗ bằng cách vào tiếp là cách nhanh nhất biến một tuần xấu thành một
    năm xấu.
    """
    from qd.journal.db import daily_risk_used, equity_drawdown, open_positions

    lim = ctx.cfg.risk
    dd = equity_drawdown()
    used = daily_risk_used()
    n_open = len(open_positions())

    ev = [
        Evidence("Sut giam von hien tai", f"{dd:.2f}% (nguong {lim.max_drawdown_pct}%)",
                 -1 if dd >= lim.max_drawdown_pct * 0.7 else 1),
        Evidence("Rui ro da dung hom nay",
                 f"{used:.2f}% / {lim.max_risk_per_day_pct}% cho phep"),
        Evidence("So lenh dang mo", f"{n_open} / {lim.max_open_positions} cho phep"),
    ]

    if dd >= lim.max_drawdown_pct:
        return ok(drawdown_guard.spec, -1.0, "KILL SWITCH: sut giam von cham nguong.",
                  ev, confidence=1.0, veto=True,
                  veto_reason=(f"Sut giam von {dd:.2f}% >= nguong {lim.max_drawdown_pct}%. "
                               f"Dung giao dich, ra soat lai he thong truoc khi vao tiep."))

    if used + ctx.idea.risk_pct > lim.max_risk_per_day_pct:
        return ok(drawdown_guard.spec, -1.0, "PHU QUYET: vuot han muc rui ro ngay.",
                  ev, confidence=1.0, veto=True,
                  veto_reason=(f"Da dung {used:.2f}%, them {ctx.idea.risk_pct}% se vuot "
                               f"han muc ngay {lim.max_risk_per_day_pct}%."))

    if n_open >= lim.max_open_positions:
        return ok(drawdown_guard.spec, -1.0, "PHU QUYET: da mo toi da so lenh.",
                  ev, confidence=1.0, veto=True,
                  veto_reason=f"Dang mo {n_open} lenh, bang han muc {lim.max_open_positions}.")

    score = 0.5 * (1 - dd / max(lim.max_drawdown_pct, 1e-9))
    return ok(drawdown_guard.spec, score, "Trong moi han muc rui ro.", ev, confidence=1.0)
