"""Giao dien dong lenh QuantDesk."""

from __future__ import annotations

import argparse
import sys
import warnings

warnings.filterwarnings("ignore")

from rich.console import Console
from rich.table import Table
from rich.panel import Panel

from qd.core.config import get_config
from qd.core.types import Direction, TradeIdea

console = Console()


def _idea_from_args(a) -> TradeIdea:
    cfg = get_config()
    return TradeIdea(
        symbol=a.symbol or cfg.primary_symbol,
        direction=Direction.LONG if a.direction in ("long", "buy", "mua") else Direction.SHORT,
        entry=a.entry, stop=a.stop,
        targets=[t for t in (a.tp or []) if t],
        ltf=a.ltf or cfg.ltf, mtf=a.mtf or cfg.mtf, htf=a.htf or cfg.htf,
        risk_pct=a.risk if a.risk is not None else cfg.risk.max_risk_per_trade_pct,
        account_size=a.account or cfg.account_size,
        note=a.note or "",
    )


# ------------------------------------------------------------------ verify


def cmd_verify(a) -> int:
    from qd.verdict.report import render
    from qd.verdict.scorecard import verify

    idea = _idea_from_args(a)
    errs = idea.validate()
    if errs:
        for e in errs:
            console.print(f"[red]✖[/] {e}")
        return 2

    with console.status("[grey62]Dang nap du lieu va chay 18 phuong phap..."):
        card = verify(idea)

    devil = None
    if not a.no_llm:
        from qd.llm.devil import review
        with console.status("[grey62]Luat su cua quy dang phan bien..."):
            devil = review(card)

    render(card, devil=devil, verbose=not a.brief)

    if a.log:
        from qd.journal.db import log_verdict
        size = next((r.detail.get("units") for r in card.results
                     if r.key == "position_size" and r.detail), None)
        tid = log_verdict(card, size_units=size)
        console.print(f"[green]✔[/] Da ghi nhat ky, ma lenh [bold]#{tid}[/]. "
                      f"Khi vao that: [bold]qd journal open {tid}[/]")
    return 0


# ------------------------------------------------------------------ desk


def cmd_desk(a) -> int:
    from qd.analysis.profile import build_profile, daily_profiles, naked_poc
    from qd.analysis.regime import detect
    from qd.analysis.sessions import TRAITS, current_session, minutes_to_next_session, session_ranges
    from qd.data.providers import ohlcv
    from qd.data.symbols import resolve

    cfg = get_config()
    spec = resolve(a.symbol or cfg.primary_symbol)
    console.print(Panel(f"[bold]{spec.display}[/] · {spec.provider}:{spec.provider_symbol}",
                        border_style="grey50"))

    htf = ohlcv(spec, cfg.htf)
    r = detect(htf)
    t = Table(box=None, padding=(0, 2))
    t.add_column(style="grey62", justify="right")
    t.add_column()
    t.add_row("Regime", f"[bold]{r.regime.vi}[/] (tin cay {r.confidence:.0%})")
    t.add_row("ADX", f"{r.adx:.1f}")
    t.add_row("ATR/gia", f"{r.atr_pct:.2f}%")
    t.add_row("Be rong BB", f"phan vi {r.bb_width_pct:.0f}%")
    t.add_row("Cach danh", r.playbook())
    for x in r.reasons:
        t.add_row("", f"[grey62]{x}[/]")
    console.print(Panel(t, title=f"[bold]REGIME · khung {cfg.htf}[/]", border_style="grey50"))

    s = current_session()
    nxt, mins = minutes_to_next_session()
    t2 = Table(box=None, padding=(0, 2))
    t2.add_column(style="grey62", justify="right")
    t2.add_column()
    t2.add_row("Phien", f"[bold]{s.vi}[/] · thanh khoan {TRAITS[s]['liquidity']:.0%}")
    t2.add_row("Dac tinh", TRAITS[s]["note"])
    t2.add_row("Phien ke", f"{nxt.vi} sau {mins // 60}h{mins % 60:02d}")
    console.print(Panel(t2, title="[bold]PHIEN GIAO DICH[/]", border_style="grey50"))

    intra = ohlcv(spec, "15m")
    profs = daily_profiles(intra, days=10)
    if profs:
        px = float(intra["close"].iloc[-1])
        t3 = Table(box=None, padding=(0, 2), show_header=True, header_style="grey62")
        for h in ("Ngay", "VAL", "POC", "VAH", "Cao", "Thap", "Loai ngay"):
            t3.add_column(h, justify="right" if h != "Loai ngay" else "left")
        for d, p in list(profs.items())[-6:]:
            t3.add_row(str(d), f"{p.val:.2f}", f"{p.poc:.2f}", f"{p.vah:.2f}",
                       f"{p.high:.2f}", f"{p.low:.2f}", p.day_type)
        console.print(Panel(t3, title="[bold]MARKET PROFILE[/]", border_style="grey50"))

        last = list(profs.values())[-1]
        npoc = naked_poc(profs, px)
        console.print(f"  Gia [bold]{px:.2f}[/] dang nam [bold]{last.location(px)}[/] "
                      f"so voi vung gia tri hom nay.")
        if npoc:
            console.print(f"  POC chua test lai (nam cham hut gia): "
                          f"{', '.join(f'{x:.2f}' for x in npoc[:4])}")

        sr = session_ranges(intra)
        if sr:
            t4 = Table(box=None, padding=(0, 2), show_header=True, header_style="grey62")
            for h in ("Phien", "Cao", "Thap", "Rong"):
                t4.add_column(h)
            for k, v in sr.items():
                t4.add_row(k.vi, f"{v.high:.2f}", f"{v.low:.2f}", f"{v.width:.2f}")
            console.print(Panel(t4, title="[bold]BIEN DO TUNG PHIEN HOM NAY[/]",
                                border_style="grey50"))
    return 0


# ------------------------------------------------------------------ news


def cmd_news(a) -> int:
    from qd.data.symbols import resolve
    from qd.news.calendar import upcoming_events
    from qd.news.rss import fetch_news
    from qd.news.sentiment import score_all
    from qd.news.intelligence import build_events
    import time

    spec = resolve(a.symbol or get_config().primary_symbol)
    def render_once():
        items = fetch_news(spec, limit=max(30, a.limit))
        agg, scored = score_all(items, spec.canonical)
        _, events = build_events(scored, persist=True)

        console.print(Panel(
            f"Sac thai [bold]{agg:+.2f}[/] · {len(scored)} bai · {len(events)} su kien da gom "
            f"({'nghieng TANG' if agg > 0.1 else 'nghieng GIAM' if agg < -0.1 else 'trung tinh'})",
            title=f"[bold]NEWS INTELLIGENCE · {spec.display}[/]", border_style="grey50"))

        t = Table(box=None, padding=(0, 1), show_header=True, header_style="grey62")
        for h in ("Huong", "Diem", "Tin cay", "Kenh", "Nguon", "Su kien"):
            t.add_column(h)
        for e in events[:a.limit]:
            direction = e.impact.direction.value
            style = "green" if direction == "positive" else "red" if direction == "negative" else "yellow"
            t.add_row(f"[{style}]{direction}[/]", f"{e.impact.score:+.0f}",
                      f"{e.impact.confidence:.0%}", e.impact.channel,
                      str(len(e.sources)), e.title[:72])
        console.print(t)

        evs = upcoming_events(spec)
        if evs:
            t2 = Table(box=None, padding=(0, 2), show_header=True, header_style="grey62")
            for h in ("Thoi diem (UTC)", "Tac dong", "Nguon", "Su kien", "Con"):
                t2.add_column(h)
            for e in evs[:6]:
                t2.add_row(f"{e.when:%d/%m %H:%M}", e.impact, e.source, e.name,
                           f"{e.minutes_away / 60:.1f}h")
            console.print(Panel(t2, title="[bold]LICH SU KIEN[/]", border_style="grey50"))
    if getattr(a, "ncmd", None) == "watch":
        try:
            while True:
                console.clear()
                render_once()
                console.print(f"[grey62]Tu lam moi sau {a.interval}s · Ctrl+C de dung[/]")
                time.sleep(a.interval)
        except KeyboardInterrupt:
            return 0
    render_once()
    return 0


# ------------------------------------------------------------------ studio / realtime / arena / paper


def cmd_serve(a) -> int:
    from qd.studio.api import run_server
    run_server(host=a.host, port=a.port, lan=a.lan)
    return 0


def cmd_setup(a) -> int:
    if a.scmd != "mt5":
        return 2
    from pathlib import Path
    import socket
    from qd.core.config import ROOT
    cfg = get_config()
    ea = ROOT / "mt5" / "QuantDeskBridge.mq5"
    t = Table(box=None, padding=(0, 2))
    t.add_column(style="grey62", justify="right"); t.add_column()
    t.add_row("1", "Cai MetaTrader 5 qua Wine va dang nhap tai khoan demo.")
    t.add_row("2", f"Mo MetaEditor, copy/compile EA: {ea}")
    t.add_row("3", f"Gan EA vao chart XAUUSD; host {cfg.mt5.host}, port {cfg.mt5.port}.")
    t.add_row("4", "Chay `./quantdesk serve`, sau do bat EA/Algo Trading.")
    listening = False
    try:
        with socket.create_connection((cfg.mt5.host, cfg.mt5.port), timeout=.3):
            listening = True
    except OSError:
        pass
    t.add_row("Bridge", "[green]DANG LANG NGHE[/]" if listening else
              "[yellow]CHUA CHAY[/] — khoi dong `./quantdesk serve`")
    console.print(Panel(t, title="[bold]SETUP MT5 DEMO[/]", border_style="grey50"))
    return 0


def cmd_replay(a) -> int:
    import asyncio, json
    from pathlib import Path
    from qd.realtime.engine import RealtimeEngine
    from qd.studio.models import TickV1
    async def run():
        engine = RealtimeEngine(persist_ticks=False)
        count = 0
        for line in Path(a.file).read_text(encoding="utf-8").splitlines():
            if not line.strip(): continue
            await engine.process(TickV1.from_mapping(json.loads(line)))
            count += 1
            if a.delay: await asyncio.sleep(a.delay)
        return count, engine
    count, engine = asyncio.run(run())
    console.print(f"[green]✔[/] Replay {count} tick · latency {engine.latency_stats()}")
    console.print(engine.snapshot().to_dict())
    return 0


def cmd_arena(a) -> int:
    from qd.arena import get_arena
    from qd.data.providers import ohlcv
    from qd.data.symbols import resolve
    with console.status("[grey62]Sau vai AI dang nghien cuu va backtest..."):
        df = ohlcv(resolve("XAUUSD"), a.timeframe)
        spec, report = get_arena().run(df)
    style = "green" if report.passed else "red"
    console.print(Panel(
        f"[bold]{spec.name}[/] · {spec.status}\n"
        f"{report.trades} lenh · expectancy {report.expectancy_r:+.3f}R · "
        f"PF {report.profit_factor:.2f} · DD {report.max_drawdown_r:.2f}R\n"
        + "\n".join(f"· {x}" for x in report.reasons),
        title=f"[{style}]STRATEGY ARENA[/]", border_style=style))
    return 0


def cmd_paper(a) -> int:
    from qd.paper import get_paper_engine
    from qd.studio.store import list_paper_orders
    summary = get_paper_engine().summary()
    persisted = list_paper_orders()
    console.print(Panel(
        f"Pending {summary['pending']} · Open {summary['open']} · "
        f"Closed {summary['closed']} · Total {summary['total_r']:+.2f}R\n"
        f"{len(persisted)} lenh da luu trong audit database",
        title="[bold]PAPER PORTFOLIO[/]", border_style="grey50"))
    return 0


# ------------------------------------------------------------------ journal


def cmd_journal(a) -> int:
    from qd.journal.db import (MISTAKE_TAGS, calibration, close_trade, get_trade,
                               list_trades, mark_open, mistake_summary,
                               record_equity, skip_trade, stats)

    sub = a.jcmd
    if sub == "list":
        rows = list_trades(limit=a.limit, status=a.status)
        if not rows:
            console.print("[grey62]Nhat ky trong.[/]")
            return 0
        t = Table(box=None, padding=(0, 1), show_header=True, header_style="grey62")
        for h in ("#", "Ngay", "Ma", "Huong", "Vao", "SL", "Diem", "Ket luan",
                  "Trang thai", "R"):
            t.add_column(h)
        for r in rows:
            pnl = r["pnl_r"]
            style = "green" if (pnl or 0) > 0 else ("red" if pnl is not None else "grey62")
            t.add_row(str(r["id"]), r["created_at"][:10], r["symbol"], r["direction"],
                      f"{r['entry']:g}", f"{r['stop']:g}",
                      f"{r['score']:.0f}" if r["score"] is not None else "-",
                      (r["verdict"] or "-"), r["status"],
                      f"[{style}]{pnl:+.2f}[/]" if pnl is not None else "-")
        console.print(t)
        return 0

    if sub == "open":
        mark_open(a.id)
        console.print(f"[green]✔[/] Lenh #{a.id} chuyen sang [bold]dang mo[/].")
        return 0

    if sub == "close":
        res = close_trade(a.id, a.price, reason=a.reason, note=a.note or "",
                          mistakes=a.mistake or [], followed_plan=not a.broke_plan)
        style = "green" if res["pnl_r"] > 0 else "red"
        console.print(f"[green]✔[/] Da dong lenh #{a.id} tai {a.price:g} — "
                      f"[{style}]{res['pnl_r']:+.2f}R[/]")
        return 0

    if sub == "skip":
        skip_trade(a.id, a.note or "")
        console.print(f"[green]✔[/] Lenh #{a.id} danh dau [bold]bo qua[/].")
        return 0

    if sub == "equity":
        record_equity(a.balance, a.note or "")
        console.print(f"[green]✔[/] Da ghi so du {a.balance:,.2f}.")
        return 0

    if sub == "tags":
        t = Table(box=None, padding=(0, 2), show_header=True, header_style="grey62")
        t.add_column("Nhan"); t.add_column("Y nghia")
        for k, v in MISTAKE_TAGS.items():
            t.add_row(k, v)
        console.print(Panel(t, title="[bold]NHAN LOI[/]", border_style="grey50"))
        return 0

    if sub == "stats":
        s = stats(days=a.days)
        if s.n == 0:
            console.print("[grey62]Chua co lenh nao da dong.[/]")
        else:
            t = Table(box=None, padding=(0, 2))
            t.add_column(style="grey62", justify="right"); t.add_column()
            t.add_row("So lenh", f"{s.n} ({s.wins} thang / {s.losses} thua)")
            t.add_row("Ti le thang", f"{s.win_rate:.1%}")
            t.add_row("Trung binh", f"{s.avg_r:+.2f}R")
            t.add_row("Tong", f"{s.total_r:+.2f}R")
            t.add_row("Profit factor", f"{s.profit_factor:.2f}")
            t.add_row("Sut giam sau nhat", f"{s.max_dd_r:.2f}R")
            t.add_row("Tot nhat / te nhat", f"{s.best:+.2f}R / {s.worst:+.2f}R")
            console.print(Panel(t, title="[bold]THONG KE[/]", border_style="grey50"))

        cal = calibration()
        if any(c["n"] for c in cal):
            t2 = Table(box=None, padding=(0, 2), show_header=True, header_style="grey62")
            for h in ("Nhom diem", "So lenh", "Ti le thang", "Trung binh R"):
                t2.add_column(h)
            for c in cal:
                t2.add_row(c["bucket"], str(c["n"]),
                           f"{c['win_rate']:.0%}" if c["win_rate"] is not None else "-",
                           f"{c['avg_r']:+.2f}" if c["avg_r"] is not None else "-")
            console.print(Panel(t2, title="[bold]HIEU CHUAN — diem cham co du bao dung khong?[/]",
                                border_style="grey50"))
            console.print("[grey62]  Nhom diem cao PHAI thang nhieu hon nhom diem thap. "
                          "Neu khong, bang diem dang mo ta chu khong du bao.[/]")

        ms = mistake_summary()
        if ms:
            t3 = Table(box=None, padding=(0, 2), show_header=True, header_style="grey62")
            for h in ("Nhan loi", "So lan", "Trung binh R"):
                t3.add_column(h)
            for tag, n, avg in ms:
                t3.add_row(f"{tag} — {MISTAKE_TAGS.get(tag, '')}", str(n), f"{avg:+.2f}")
            console.print(Panel(t3, title="[bold]LOI HAY LAP[/]", border_style="grey50"))
        return 0

    if sub == "show":
        r = get_trade(a.id)
        if not r:
            console.print(f"[red]Khong tim thay lenh #{a.id}[/]")
            return 1
        import json
        for k, v in r.items():
            if k == "scorecard":
                continue
            console.print(f"[grey62]{k:14}[/] {v}")
        if r.get("scorecard"):
            data = json.loads(r["scorecard"])
            t = Table(box=None, padding=(0, 1), show_header=True, header_style="grey62")
            for h in ("Ban", "Phuong phap", "Diem", "Ket luan"):
                t.add_column(h)
            for m in data.get("results", []):
                if m["status"] != "ok":
                    continue
                t.add_row(m["desk"], m["name"][:28], f"{m['score']:+.2f}", m["summary"][:60])
            console.print(Panel(t, title="[bold]BANG DIEM LUC VAO LENH[/]",
                                border_style="grey50"))
        return 0

    console.print("[red]Lenh con khong hop le.[/]")
    return 2


# ------------------------------------------------------------------ doctor


def cmd_doctor(a) -> int:
    """Kiem tra suc khoe tung nguon du lieu. Chay khi thay ket qua la."""
    from datetime import datetime, timezone

    import feedparser

    from qd.data.http import plain
    from qd.data.providers import ohlcv
    from qd.data.symbols import resolve
    from qd.llm.ollama import available, models
    from qd.news.feeds import feeds_for

    cfg = get_config()
    t = Table(box=None, padding=(0, 2), show_header=True, header_style="grey62")
    for h in ("Nguon", "Trang thai", "Chi tiet"):
        t.add_column(h)

    for sym in (cfg.primary_symbol, "BTCUSDT", "FPT", "AAPL"):
        spec = resolve(sym)
        try:
            df = ohlcv(spec, "1h")
            age = (datetime.now(timezone.utc) - df.index[-1]).total_seconds() / 60
            okk = not df.empty and age < 60 * 24 * 4
            t.add_row(f"Gia {sym} ({spec.provider})",
                      "[green]OK[/]" if okk else "[yellow]CU[/]",
                      f"{len(df)} nen, moi nhat cach {age:.0f} phut")
        except Exception as e:  # noqa: BLE001
            t.add_row(f"Gia {sym}", "[red]LOI[/]", f"{type(e).__name__}: {str(e)[:60]}")

    spec = resolve(cfg.primary_symbol)
    now = datetime.now(timezone.utc)
    for name, url, w, on_topic in feeds_for(spec.canonical, spec.market):
        try:
            raw = plain().get_text(url)
            p = feedparser.parse(raw)
            ages = []
            for e in p.entries[:10]:
                for k in ("published_parsed", "updated_parsed"):
                    v = getattr(e, k, None)
                    if v:
                        ages.append((now - datetime(*v[:6], tzinfo=timezone.utc))
                                    .total_seconds() / 3600)
                        break
            newest = min(ages) if ages else None
            # Feed dung yen van tra 200 -> phai kiem TUOI, khong chi kiem ma trang thai.
            if not p.entries:
                t.add_row(f"RSS {name}", "[red]RONG[/]", "khong co muc nao")
            elif newest is None:
                t.add_row(f"RSS {name}", "[yellow]?[/]", f"{len(p.entries)} muc, khong ro ngay")
            elif newest > 24 * 14:
                t.add_row(f"RSS {name}", "[red]DUNG YEN[/]",
                          f"muc moi nhat cach {newest / 24:.0f} ngay — nen bo nguon nay")
            else:
                t.add_row(f"RSS {name}", "[green]OK[/]",
                          f"{len(p.entries)} muc, moi nhat {newest:.1f}h")
        except Exception as e:  # noqa: BLE001
            t.add_row(f"RSS {name}", "[red]LOI[/]", f"{type(e).__name__}")

    if available():
        t.add_row("Ollama", "[green]OK[/]", f"{cfg.llm.model} · {len(models())} model")
    else:
        t.add_row("Ollama", "[yellow]TAT[/]", "chay `ollama serve` de bat phan bien LLM")

    console.print(Panel(t, title="[bold]KIEM TRA NGUON DU LIEU[/]", border_style="grey50"))
    return 0


def cmd_methods(a) -> int:
    import qd.analysis.methods  # noqa: F401
    from qd.analysis.registry import all_methods
    from qd.core.types import Desk

    for desk in Desk:
        ms = all_methods(desk)
        if not ms:
            continue
        t = Table(box=None, padding=(0, 2), show_header=True, header_style="grey62")
        for h in ("Khoa", "Ten", "Trong so", "Phu quyet", "Du lieu can"):
            t.add_column(h)
        for m in ms:
            t.add_row(m.key, m.name, f"{m.weight:g}",
                      "[red]co[/]" if m.can_veto else "-",
                      ", ".join(f.value for f in m.requires) or "-")
        console.print(Panel(t, title=f"[bold]{desk.icon} · {desk.vi} "
                                     f"(trong so ban: {get_config().desk_weight(desk.value)})[/]",
                            border_style="grey50"))
    return 0


# ------------------------------------------------------------------ main


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="qd", description="QuantDesk — ban giao dich ca nhan, trong tam vang.")
    sub = p.add_subparsers(dest="cmd", required=True)

    v = sub.add_parser("verify", aliases=["v"], help="Xac minh mot y dinh vao lenh")
    v.add_argument("direction", choices=["long", "short", "buy", "sell", "mua", "ban"])
    v.add_argument("entry", type=float)
    v.add_argument("stop", type=float)
    v.add_argument("tp", type=float, nargs="*", help="Muc tieu chot loi (co the nhieu)")
    v.add_argument("-s", "--symbol")
    v.add_argument("--ltf"); v.add_argument("--mtf"); v.add_argument("--htf")
    v.add_argument("-r", "--risk", type=float, help="%% von rui ro")
    v.add_argument("-a", "--account", type=float)
    v.add_argument("-n", "--note")
    v.add_argument("--brief", action="store_true", help="An bang chung chi tiet")
    v.add_argument("--no-llm", action="store_true", help="Bo qua phan bien LLM")
    v.add_argument("--log", action="store_true", help="Ghi vao nhat ky")
    v.set_defaults(fn=cmd_verify)

    d = sub.add_parser("desk", help="Bang dieu khien Macro: regime, phien, market profile")
    d.add_argument("-s", "--symbol")
    d.set_defaults(fn=cmd_desk)

    n = sub.add_parser("news", help="News Intelligence + lich su kien")
    n.add_argument("-s", "--symbol")
    n.add_argument("-l", "--limit", type=int, default=12)
    ns = n.add_subparsers(dest="ncmd")
    nw = ns.add_parser("watch", help="Theo doi va tu lam moi tin")
    nw.add_argument("--interval", type=int, default=120)
    n.set_defaults(fn=cmd_news)

    serve = sub.add_parser("serve", help="Chay AI Studio web + MT5 bridge")
    serve.add_argument("--host"); serve.add_argument("--port", type=int)
    serve.add_argument("--lan", action="store_true", help="Mo trong LAN va bat pairing code")
    serve.set_defaults(fn=cmd_serve)

    setup = sub.add_parser("setup", help="Huong dan ket noi")
    setups = setup.add_subparsers(dest="scmd", required=True)
    setups.add_parser("mt5", help="Kiem tra va huong dan MT5 demo")
    setup.set_defaults(fn=cmd_setup)

    replay = sub.add_parser("replay", help="Phat lai tick NDJSON mot cach tat dinh")
    replay.add_argument("file"); replay.add_argument("--delay", type=float, default=0)
    replay.set_defaults(fn=cmd_replay)

    arena = sub.add_parser("arena", help="Strategy Arena nhieu vai AI")
    arenas = arena.add_subparsers(dest="acmd", required=True)
    arun = arenas.add_parser("run"); arun.add_argument("--timeframe", default="1h")
    arena.set_defaults(fn=cmd_arena)

    paper = sub.add_parser("paper", help="Paper trading chi mo phong")
    papers = paper.add_subparsers(dest="pcmd", required=True)
    papers.add_parser("status")
    paper.set_defaults(fn=cmd_paper)

    j = sub.add_parser("journal", aliases=["j"], help="Nhat ky giao dich")
    js = j.add_subparsers(dest="jcmd", required=True)
    jl = js.add_parser("list"); jl.add_argument("-l", "--limit", type=int, default=25)
    jl.add_argument("--status", choices=["ke_hoach", "dang_mo", "da_dong", "bo_qua"])
    jo = js.add_parser("open"); jo.add_argument("id", type=int)
    jc = js.add_parser("close")
    jc.add_argument("id", type=int); jc.add_argument("price", type=float)
    jc.add_argument("--reason", default="thoat_tay",
                    choices=["tp", "sl", "thoat_tay", "het_gio"])
    jc.add_argument("--note"); jc.add_argument("--mistake", action="append")
    jc.add_argument("--broke-plan", action="store_true")
    jk = js.add_parser("skip"); jk.add_argument("id", type=int); jk.add_argument("--note")
    je = js.add_parser("equity"); je.add_argument("balance", type=float); je.add_argument("--note")
    jst = js.add_parser("stats"); jst.add_argument("--days", type=int)
    jsh = js.add_parser("show"); jsh.add_argument("id", type=int)
    js.add_parser("tags")
    j.set_defaults(fn=cmd_journal)

    doc = sub.add_parser("doctor", help="Kiem tra suc khoe nguon du lieu")
    doc.set_defaults(fn=cmd_doctor)

    m = sub.add_parser("methods", help="Liet ke cac phuong phap phan tich")
    m.set_defaults(fn=cmd_methods)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except KeyboardInterrupt:
        console.print("\n[grey62]Da dung.[/]")
        return 130


if __name__ == "__main__":
    sys.exit(main())
