"""Macro desk — nhánh tin tức & rủi ro sự kiện."""

from __future__ import annotations

from qd.analysis.context import Context
from qd.analysis.registry import method, ok
from qd.core.types import Desk, Evidence, Feed


@method("news_sentiment", "Sắc thái tin tức", Desk.MACRO,
        requires=(Feed.NEWS,), weight=1.0)
def news_sentiment(ctx: Context):
    """Sắc thái tin quy chiếu theo tài sản, chấm bằng từ điển nên tất định."""
    from qd.news.sentiment import score_all

    items = ctx.feeds.get(Feed.NEWS) or []
    agg, scored = score_all(items, ctx.spec.canonical)
    if not scored:
        return ok(news_sentiment.spec, 0, "Khong co tin lien quan.", confidence=0.2)

    d = ctx.idea.direction.sign
    ev = [Evidence("Tong hop",
                   f"{len(scored)} tin trong 72h, sac thai {agg:+.2f} "
                   f"({'nghieng tang' if agg > 0.1 else 'nghieng giam' if agg < -0.1 else 'trung tinh'})")]

    strong = sorted(scored, key=lambda i: abs(i.sentiment), reverse=True)[:4]
    for it in strong:
        if abs(it.sentiment) < 0.15:
            continue
        ev.append(Evidence(
            f"[{it.impact}] {it.source}",
            f"{it.sentiment:+.2f} · {it.age_hours:.0f}h · {it.title[:88]}",
            int((1 if it.sentiment > 0 else -1) * d)))

    n_high = sum(1 for i in scored if i.impact == "cao")
    if n_high:
        ev.append(Evidence("Tin tac dong cao", f"{n_high} tin loai nay trong 72h."))

    # Sắc thái là gió xuôi/ngược, không phải tín hiệu vào lệnh -> hệ số vừa phải.
    return ok(news_sentiment.spec, agg * d * 0.8,
              f"Dong tin {'thuan' if agg * d > 0 else 'nguoc'} huong lenh.",
              ev, confidence=min(1.0, 0.4 + len(scored) / 25))


@method("event_risk", "Rủi ro sự kiện sắp ra", Desk.MACRO,
        requires=(Feed.CALENDAR,), weight=1.0, can_veto=True)
def event_risk(ctx: Context):
    """Vào lệnh ngay trước NFP/CPI/FOMC không phải giao dịch, là tung đồng xu.

    Giá vàng có thể nhảy vài chục USD trong 15 giây; SL đặt theo ATR bình
    thường bị vô hiệu vì trượt giá. Đây là quyền PHỦ QUYẾT của Risk.
    """
    evs = ctx.feeds.get(Feed.CALENDAR) or []
    recent = [e for e in evs if e.is_past and
              abs(e.minutes_away) <= ctx.cfg.news.blackout_after_minutes]
    if recent:
        last = recent[-1]
        remaining = ctx.cfg.news.blackout_after_minutes + last.minutes_away
        return ok(event_risk.spec, -1.0,
                  f"PHU QUYET: dang trong cua so sau {last.name}.",
                  [Evidence("Blackout sau tin",
                            f"{last.name} vua cong bo {abs(last.minutes_away):.0f} phut truoc; "
                            f"con cho {max(0, remaining):.0f} phut.", -1)],
                  confidence=1.0, veto=True,
                  veto_reason=f"Can cho {max(0, remaining):.0f} phut sau tin de spread/bien dong on dinh.")

    # Unscheduled high-impact headlines: a conservative deterministic pause.
    breaking = [i for i in (ctx.feeds.get(Feed.NEWS) or [])
                if getattr(i, "impact", "") == "cao" and getattr(i, "age_hours", 999) <= .25]
    if breaking:
        item = breaking[0]
        return ok(event_risk.spec, -1.0, "PHU QUYET: tin dot xuat tac dong cao.",
                  [Evidence("Tin moi", f"{item.source}: {item.title[:100]}", -1)],
                  confidence=.9, veto=True,
                  veto_reason=f"Tin tac dong cao moi {item.age_hours * 60:.0f} phut; tam dung vao lenh.")

    upcoming = [e for e in evs if not e.is_past]
    if not upcoming:
        return ok(event_risk.spec, 0.1, "Khong co su kien lon trong tam ngan.",
                  [Evidence("Lich", "Trong sach.")], confidence=0.6)

    blackout = ctx.cfg.news.blackout_before_minutes
    nxt = upcoming[0]
    ev = [Evidence("Su kien gan nhat",
                   f"{nxt.name} sau {nxt.minutes_away / 60:.1f} gio "
                   f"({nxt.when:%d/%m %H:%M} UTC), tac dong {nxt.impact}")]
    if nxt.note:
        ev.append(Evidence("Ghi chu", nxt.note))
    for e in upcoming[1:4]:
        ev.append(Evidence("Sap toi",
                           f"{e.when:%d/%m %H:%M} · [{e.impact}] {e.name}"))

    if nxt.impact == "cao" and nxt.minutes_away <= blackout:
        return ok(event_risk.spec, -1.0,
                  f"PHU QUYET: {nxt.name} ra sau {nxt.minutes_away:.0f} phut.",
                  ev, confidence=1.0, veto=True,
                  veto_reason=(f"{nxt.name} cong bo sau {nxt.minutes_away:.0f} phut "
                               f"(nguong cam {blackout} phut). Truot gia lam SL mat tac dung."))

    hours = nxt.minutes_away / 60
    if nxt.impact == "cao" and hours <= 4:
        return ok(event_risk.spec, -0.55,
                  f"{nxt.name} chi con {hours:.1f} gio - nen giam khoi luong.",
                  ev, confidence=0.9)
    if nxt.impact == "cao" and hours <= 24:
        return ok(event_risk.spec, -0.2,
                  f"{nxt.name} trong 24h - dat muc tieu gan hoac ke hoach thoat truoc tin.",
                  ev, confidence=0.8)

    return ok(event_risk.spec, 0.1, "Khong co su kien lon sat gio.", ev, confidence=0.7)
