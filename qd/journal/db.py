"""Nhật ký giao dịch — SQLite thuần, không ORM.

Vì sao nhật ký là bộ phận cốt lõi chứ không phải phụ kiện: nó là thứ DUY NHẤT
cho biết bảng điểm có đúng hay không. Ghi lại điểm lúc vào lệnh, rồi ghi kết
quả thực tế, ta trả lời được câu hỏi quan trọng nhất của cả hệ thống:

    "Nhung lenh he thong cham 80-100 diem thi thang bao nhieu phan tram?"

Nếu nhóm điểm cao không thắng nhiều hơn nhóm điểm thấp thì bảng điểm vô dụng,
dù từng phương pháp nghe hợp lý tới đâu. Đó gọi là hiệu chuẩn (calibration).
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from qd.core.config import DATA_DIR

DB_PATH = DATA_DIR / "journal.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS trades (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at    TEXT NOT NULL,
    symbol        TEXT NOT NULL,
    direction     TEXT NOT NULL,
    entry         REAL NOT NULL,
    stop          REAL NOT NULL,
    targets       TEXT NOT NULL DEFAULT '[]',
    risk_pct      REAL NOT NULL DEFAULT 1.0,
    size_units    REAL,

    -- ảnh chụp lúc ra quyết định, để về sau đối chiếu
    verdict       TEXT,
    score         REAL,
    regime        TEXT,
    session       TEXT,
    scorecard     TEXT,          -- JSON đầy đủ từng phương pháp

    -- kết quả thực tế
    status        TEXT NOT NULL DEFAULT 'ke_hoach',  -- ke_hoach|dang_mo|da_dong|bo_qua
    opened_at     TEXT,
    closed_at     TEXT,
    exit_price    REAL,
    pnl_r         REAL,          -- lãi/lỗ tính theo bội số R
    pnl_money     REAL,
    exit_reason   TEXT,          -- tp|sl|thoat_tay|het_gio
    slippage      REAL,

    -- người dùng tự đánh giá
    note          TEXT DEFAULT '',
    mistake_tags  TEXT DEFAULT '[]',
    followed_plan INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS equity (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    at         TEXT NOT NULL,
    balance    REAL NOT NULL,
    note       TEXT DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_trades_status  ON trades(status);
CREATE INDEX IF NOT EXISTS idx_trades_created ON trades(created_at);
"""

# Nhãn lỗi để phân tích về sau. Cố định danh sách để thống kê được;
# thả tự do thì mỗi lần gõ một kiểu và không bao giờ gộp nhóm được.
MISTAKE_TAGS = {
    "fomo": "Vao lenh vi so bo lo, khong theo ke hoach",
    "nguoc_regime": "Danh nguoc regime khung cao",
    "sl_qua_gan": "SL dat trong nhieu gia, bi quet",
    "doi_sl": "Doi SL ra xa khi lenh dang lo",
    "khoi_luong_lon": "Vao khoi luong vuot han muc",
    "vao_truoc_tin": "Vao lenh sat gio cong bo tin lon",
    "chot_som": "Chot loi truoc muc tieu vi so",
    "go_lo": "Vao lenh de go lai lenh thua truoc",
    "khong_ke_hoach": "Vao lenh khong co TP/SL tu truoc",
    "sai_phien": "Vao lenh trong phien thanh khoan mong",
}


@contextmanager
def _conn():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    try:
        c.executescript(SCHEMA)
        yield c
        c.commit()
    finally:
        c.close()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ------------------------------------------------------------------ ghi


def log_verdict(scorecard, size_units: float | None = None) -> int:
    """Ghi lại một ý định lệnh kèm toàn bộ bảng điểm. Trả về id."""
    idea = scorecard.idea
    payload = {
        "results": [
            {"key": r.key, "name": r.name, "desk": r.desk.value,
             "status": r.status.value, "score": round(r.score, 4),
             "confidence": round(r.confidence, 3), "summary": r.summary,
             "veto": r.veto, "veto_reason": r.veto_reason,
             "evidence": [{"label": e.label, "detail": e.detail, "stance": e.stance}
                          for e in r.evidence]}
            for r in scorecard.results
        ],
        "notes": scorecard.notes,
    }
    with _conn() as c:
        cur = c.execute(
            """INSERT INTO trades
               (created_at, symbol, direction, entry, stop, targets, risk_pct,
                size_units, verdict, score, regime, session, scorecard, status)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,'ke_hoach')""",
            (_now(), idea.symbol, idea.direction.value, idea.entry, idea.stop,
             json.dumps(idea.targets), idea.risk_pct, size_units,
             scorecard.verdict.value, round(scorecard.score, 2),
             scorecard.regime.value if scorecard.regime else None,
             scorecard.session.value if scorecard.session else None,
             json.dumps(payload, ensure_ascii=False)),
        )
        return int(cur.lastrowid)


def mark_open(trade_id: int, at: str | None = None) -> None:
    with _conn() as c:
        c.execute("UPDATE trades SET status='dang_mo', opened_at=? WHERE id=?",
                  (at or _now(), trade_id))


def close_trade(trade_id: int, exit_price: float, reason: str = "thoat_tay",
                note: str = "", mistakes: list[str] | None = None,
                followed_plan: bool = True) -> dict:
    """Đóng lệnh và tự tính lãi/lỗ theo bội số R."""
    with _conn() as c:
        row = c.execute("SELECT * FROM trades WHERE id=?", (trade_id,)).fetchone()
        if row is None:
            raise ValueError(f"Khong tim thay lenh id={trade_id}")
        risk = abs(row["entry"] - row["stop"])
        sign = 1 if row["direction"] == "long" else -1
        pnl_r = (exit_price - row["entry"]) * sign / risk if risk else 0.0
        pnl_money = ((exit_price - row["entry"]) * sign * row["size_units"]
                     if row["size_units"] else None)
        c.execute(
            """UPDATE trades SET status='da_dong', closed_at=?, exit_price=?,
               pnl_r=?, pnl_money=?, exit_reason=?, note=?, mistake_tags=?,
               followed_plan=? WHERE id=?""",
            (_now(), exit_price, round(pnl_r, 4), pnl_money, reason, note,
             json.dumps(mistakes or [], ensure_ascii=False),
             1 if followed_plan else 0, trade_id),
        )
        return {"id": trade_id, "pnl_r": round(pnl_r, 3), "pnl_money": pnl_money}


def skip_trade(trade_id: int, note: str = "") -> None:
    with _conn() as c:
        c.execute("UPDATE trades SET status='bo_qua', note=? WHERE id=?", (note, trade_id))


def record_equity(balance: float, note: str = "") -> None:
    with _conn() as c:
        c.execute("INSERT INTO equity (at, balance, note) VALUES (?,?,?)",
                  (_now(), balance, note))


# ------------------------------------------------------------------ đọc


def list_trades(limit: int = 50, status: str | None = None) -> list[dict]:
    q = "SELECT * FROM trades"
    args: list = []
    if status:
        q += " WHERE status=?"
        args.append(status)
    q += " ORDER BY id DESC LIMIT ?"
    args.append(limit)
    with _conn() as c:
        return [dict(r) for r in c.execute(q, args)]


def get_trade(trade_id: int) -> dict | None:
    with _conn() as c:
        r = c.execute("SELECT * FROM trades WHERE id=?", (trade_id,)).fetchone()
        return dict(r) if r else None


def open_positions() -> list[dict]:
    return list_trades(limit=100, status="dang_mo")


def daily_risk_used() -> float:
    """Tổng % rủi ro đã cam kết hôm nay (lệnh đang mở + đã đóng trong ngày)."""
    start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0,
                                               microsecond=0).isoformat()
    with _conn() as c:
        r = c.execute(
            """SELECT COALESCE(SUM(risk_pct),0) AS s FROM trades
               WHERE created_at >= ? AND status IN ('dang_mo','da_dong')""",
            (start,)).fetchone()
        return float(r["s"] or 0.0)


def equity_drawdown() -> float:
    """Sụt giảm hiện tại so với đỉnh vốn, tính %.

    Ưu tiên bảng `equity` nếu người dùng có ghi số dư; không có thì dựng đường
    vốn từ chuỗi lãi/lỗ theo R của các lệnh đã đóng.
    """
    with _conn() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM equity ORDER BY at")]
        if len(rows) >= 2:
            bal = [r["balance"] for r in rows]
            peak = max(bal)
            return max(0.0, (peak - bal[-1]) / peak * 100) if peak else 0.0

        rs = [r["pnl_r"] for r in c.execute(
            "SELECT pnl_r FROM trades WHERE status='da_dong' AND pnl_r IS NOT NULL "
            "ORDER BY id") if r["pnl_r"] is not None]
    if not rs:
        return 0.0
    # Quy ước: mỗi R = 1% vốn, đủ để so với ngưỡng kill switch tính theo %.
    curve, cum = [], 0.0
    for x in rs:
        cum += x
        curve.append(cum)
    peak = max(curve + [0.0])
    return max(0.0, peak - curve[-1])


# ------------------------------------------------------------------ thống kê


@dataclass
class Stats:
    n: int
    wins: int
    losses: int
    win_rate: float
    avg_r: float
    total_r: float
    profit_factor: float
    max_dd_r: float
    best: float
    worst: float


def stats(days: int | None = None, symbol: str | None = None) -> Stats:
    q = "SELECT pnl_r FROM trades WHERE status='da_dong' AND pnl_r IS NOT NULL"
    args: list = []
    if days:
        q += " AND closed_at >= ?"
        args.append((datetime.now(timezone.utc) - timedelta(days=days)).isoformat())
    if symbol:
        q += " AND symbol = ?"
        args.append(symbol)
    q += " ORDER BY id"
    with _conn() as c:
        rs = [float(r["pnl_r"]) for r in c.execute(q, args)]

    if not rs:
        return Stats(0, 0, 0, 0, 0, 0, 0, 0, 0, 0)

    wins = [x for x in rs if x > 0]
    losses = [x for x in rs if x <= 0]
    gross_win = sum(wins)
    gross_loss = abs(sum(losses))
    cum, curve = 0.0, []
    for x in rs:
        cum += x
        curve.append(cum)
    peak, dd = 0.0, 0.0
    for v in curve:
        peak = max(peak, v)
        dd = max(dd, peak - v)

    return Stats(
        n=len(rs), wins=len(wins), losses=len(losses),
        win_rate=len(wins) / len(rs),
        avg_r=sum(rs) / len(rs), total_r=cum,
        profit_factor=(gross_win / gross_loss) if gross_loss else float("inf"),
        max_dd_r=dd, best=max(rs), worst=min(rs),
    )


def calibration() -> list[dict]:
    """Điểm lúc vào lệnh vs kết quả thực tế — bài kiểm tra của chính hệ thống.

    Nhóm điểm cao PHẢI thắng nhiều hơn nhóm điểm thấp. Nếu không, bảng điểm
    đang mô tả chứ không dự báo, và cần chỉnh trọng số.
    """
    buckets = [(0, 45, "0-45 rat yeu"), (45, 58, "45-58 yeu"),
               (58, 72, "58-72 kha"), (72, 101, "72-100 manh")]
    with _conn() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT score, pnl_r FROM trades "
            "WHERE status='da_dong' AND pnl_r IS NOT NULL AND score IS NOT NULL")]

    out = []
    for lo, hi, label in buckets:
        sub = [r for r in rows if lo <= (r["score"] or 0) < hi]
        if not sub:
            out.append({"bucket": label, "n": 0, "win_rate": None, "avg_r": None})
            continue
        w = sum(1 for r in sub if r["pnl_r"] > 0)
        out.append({
            "bucket": label, "n": len(sub),
            "win_rate": w / len(sub),
            "avg_r": sum(r["pnl_r"] for r in sub) / len(sub),
        })
    return out


def mistake_summary() -> list[tuple[str, int, float]]:
    """(nhãn lỗi, số lần, lỗ trung bình theo R) — biết mình hay sai ở đâu."""
    with _conn() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT mistake_tags, pnl_r FROM trades "
            "WHERE status='da_dong' AND pnl_r IS NOT NULL")]
    agg: dict[str, list[float]] = {}
    for r in rows:
        try:
            tags = json.loads(r["mistake_tags"] or "[]")
        except json.JSONDecodeError:
            continue
        for t in tags:
            agg.setdefault(t, []).append(float(r["pnl_r"]))
    return sorted(((t, len(v), sum(v) / len(v)) for t, v in agg.items()),
                  key=lambda x: x[1], reverse=True)
