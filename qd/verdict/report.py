"""Trình bày bảng điểm ra terminal."""

from __future__ import annotations

from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from qd.core.types import Desk, Scorecard, Status

console = Console()

BAR_W = 22


def _bar(v01: float, width: int = BAR_W) -> Text:
    """Thanh điểm 0..1. Màu theo mức, không theo cảm tính."""
    v01 = max(0.0, min(1.0, v01))
    n = int(round(v01 * width))
    color = "green" if v01 >= 0.62 else ("yellow" if v01 >= 0.45 else "red")
    t = Text()
    t.append("█" * n, style=color)
    t.append("░" * (width - n), style="grey37")
    return t


def _score_bar(score: float) -> Text:
    """Điểm -1..+1 với gốc 0 ở giữa — nhìn ra ngay ai ủng hộ, ai phản đối."""
    half = 10
    t = Text()
    n = int(round(abs(score) * half))
    if score < 0:
        t.append(" " * (half - n), style="grey37")
        t.append("◄" * n, style="red")
        t.append("│", style="grey50")
        t.append(" " * half)
    else:
        t.append(" " * half)
        t.append("│", style="grey50")
        t.append("►" * n, style="green")
        t.append(" " * (half - n), style="grey37")
    return t


def render(card: Scorecard, devil=None, verbose: bool = True) -> None:
    idea = card.idea
    head = Table.grid(padding=(0, 2))
    head.add_column(justify="right", style="grey62")
    head.add_column()
    head.add_row("Ma", f"[bold]{idea.symbol}[/] · {idea.direction.vi}")
    head.add_row("Gia", f"vao [bold]{idea.entry:g}[/] · SL [red]{idea.stop:g}[/] · "
                        f"TP [green]{', '.join(f'{t:g}' for t in idea.targets) or '--'}[/]")
    head.add_row("Rui ro", f"R:R [bold]{idea.rr:.2f}[/] · SL rong {idea.stop_pct:.2f}% · "
                           f"{idea.risk_pct:g}% von")
    head.add_row("Khung", f"{idea.ltf} / {idea.mtf} / {idea.htf}")
    head.add_row("Boi canh", f"{card.regime.vi if card.regime else '--'} · "
                             f"{card.session.vi if card.session else '--'}")
    console.print(Panel(head, title="[bold]Y DINH VAO LENH[/]", border_style="grey50"))

    # ---- kết luận ----
    v = card.verdict
    verdict_txt = Text()
    verdict_txt.append(f"  {card.score:.1f}/100  ", style="bold")
    verdict_txt.append(f" {v.vi} ", style=v.color)
    console.print(Panel(verdict_txt, border_style=v.color.split()[-1]
                        if "on" not in v.color else "red"))

    # ---- phủ quyết ----
    if card.vetoes:
        g = []
        for r in card.vetoes:
            g.append(Text.from_markup(f"[bold red]✖ {r.name}[/]\n   {r.veto_reason}"))
        console.print(Panel(Group(*g), title="[bold white on red] PHU QUYET [/]",
                            border_style="red"))

    # ---- điểm theo desk ----
    ds = getattr(card, "desk_scores", {}) or {}
    if ds:
        t = Table(show_header=True, header_style="grey62", box=None, padding=(0, 2))
        t.add_column("Ban")
        t.add_column("Diem", justify="right")
        t.add_column("")
        for desk in Desk:
            if desk.value not in ds:
                continue
            val = ds[desk.value]
            t.add_row(f"{desk.icon}  {desk.vi}", f"{val:.1f}", _bar(val / 100))
        console.print(Panel(t, title="[bold]DIEM TUNG BAN[/]", border_style="grey50"))

    # ---- chi tiết từng phương pháp ----
    by_desk: dict[Desk, list] = {}
    for r in card.results:
        by_desk.setdefault(r.desk, []).append(r)

    for desk in Desk:
        rs = by_desk.get(desk)
        if not rs:
            continue
        t = Table(show_header=False, box=None, padding=(0, 1))
        t.add_column(width=24)
        t.add_column(width=23)
        t.add_column()
        any_row = False
        for r in sorted(rs, key=lambda x: -abs(x.score)):
            if r.status is Status.SKIPPED:
                t.add_row(Text(r.name[:24], style="grey37"),
                          Text("bo qua", style="grey37"),
                          Text(r.summary, style="grey37"))
                any_row = True
                continue
            if r.status is Status.ERROR:
                t.add_row(Text(r.name[:24], style="yellow"),
                          Text("loi", style="yellow"),
                          Text(r.summary[:70], style="yellow"))
                any_row = True
                continue
            label = Text(r.name[:24], style="bold red" if r.veto else "")
            t.add_row(label, _score_bar(r.score),
                      Text(f"{r.score:+.2f}  {r.summary}"))
            any_row = True
            if verbose:
                for e in r.evidence:
                    mark = {1: "[green]+[/]", -1: "[red]-[/]"}.get(e.stance, "[grey50]·[/]")
                    t.add_row("", "", Text.from_markup(
                        f"   {mark} [grey62]{e.label}:[/] {e.detail}"))
        if any_row:
            console.print(Panel(t, title=f"[bold]{desk.icon} · {desk.vi}[/]",
                                border_style="grey35"))

    if card.notes:
        console.print(Panel("\n".join(f"· {n}" for n in card.notes),
                            title="[grey62]Ghi chu[/]", border_style="grey35"))

    # ---- phản biện của LLM ----
    if devil is not None:
        if devil.error:
            console.print(Panel(Text(devil.error, style="yellow"),
                                title="[yellow]Luat su cua quy[/]", border_style="yellow"))
        else:
            g: list = []
            for i, a in enumerate(devil.arguments, 1):
                g.append(Text.from_markup(f"[bold red]{i}.[/] {a}"))
            if devil.weakest:
                g.append(Text.from_markup(f"\n[bold]Diem yeu nhat:[/] {devil.weakest}"))
            if devil.change_mind:
                g.append(Text.from_markup(f"[bold]Doi y khi:[/] {devil.change_mind}"))
            if devil.questions:
                g.append(Text.from_markup("\n[bold]Tu kiem truoc khi dat lenh:[/]"))
                for q in devil.questions:
                    g.append(Text.from_markup(f"  ? {q}"))
            console.print(Panel(Group(*g),
                                title="[bold red]LUAT SU CUA QUY (LLM phan bien)[/]",
                                border_style="red"))
