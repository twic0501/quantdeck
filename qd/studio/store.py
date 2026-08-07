"""Append-only audit and Studio metadata in the existing journal database."""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from qd.core.config import DATA_DIR
from qd.studio.models import (AuditEvent, NewsArticle, NewsEvent, PaperOrder,
                              StrategySpec, parse_time)

DB_PATH = DATA_DIR / "journal.db"
_LOCK = threading.RLock()

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
CREATE TABLE IF NOT EXISTS schema_versions (
    component TEXT PRIMARY KEY, version INTEGER NOT NULL, applied_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, kind TEXT NOT NULL,
    actor TEXT NOT NULL, correlation_id TEXT NOT NULL, payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_kind_at ON audit_events(kind, at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_corr ON audit_events(correlation_id);
CREATE TABLE IF NOT EXISTS news_articles (
    id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL UNIQUE, published_at TEXT,
    ingested_at TEXT NOT NULL, source TEXT NOT NULL, title TEXT NOT NULL,
    url TEXT, payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_news_ingested ON news_articles(ingested_at DESC);
CREATE TABLE IF NOT EXISTS news_events (
    id TEXT PRIMARY KEY, first_ingested_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    direction TEXT NOT NULL, impact_score REAL NOT NULL, payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_news_events_updated ON news_events(updated_at DESC);
CREATE TABLE IF NOT EXISTS strategies (
    id TEXT PRIMARY KEY, strategy_hash TEXT NOT NULL, status TEXT NOT NULL,
    created_at TEXT NOT NULL, payload TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_strategy_hash ON strategies(strategy_hash);
CREATE TABLE IF NOT EXISTS backtests (
    id INTEGER PRIMARY KEY AUTOINCREMENT, strategy_id TEXT NOT NULL,
    created_at TEXT NOT NULL, passed INTEGER NOT NULL, payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_orders (
    id TEXT PRIMARY KEY, strategy_id TEXT NOT NULL, status TEXT NOT NULL,
    updated_at TEXT NOT NULL, payload TEXT NOT NULL
);
"""


@contextmanager
def connect(path: Path | None = None) -> Iterator[sqlite3.Connection]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with _LOCK:
        conn = sqlite3.connect(path or DB_PATH, timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            conn.executescript(SCHEMA)
            conn.execute(
                "INSERT OR IGNORE INTO schema_versions VALUES ('studio',1,datetime('now'))"
            )
            yield conn
            conn.commit()
        finally:
            conn.close()


def append_audit(event: AuditEvent, path: Path | None = None) -> int:
    with connect(path) as c:
        cur = c.execute(
            "INSERT INTO audit_events(at,kind,actor,correlation_id,payload) VALUES(?,?,?,?,?)",
            (event.at.isoformat(), event.kind, event.actor, event.correlation_id,
             json.dumps(event.payload, ensure_ascii=False, default=str)),
        )
        event.id = int(cur.lastrowid)
        return event.id


def list_audit(limit: int = 100, kind: str | None = None,
               path: Path | None = None) -> list[dict[str, Any]]:
    query = "SELECT * FROM audit_events"
    args: list[Any] = []
    if kind:
        query += " WHERE kind=?"
        args.append(kind)
    query += " ORDER BY id DESC LIMIT ?"
    args.append(limit)
    with connect(path) as c:
        rows = c.execute(query, args).fetchall()
    return [{**dict(r), "payload": json.loads(r["payload"])} for r in rows]


def save_article(article: NewsArticle, path: Path | None = None) -> bool:
    payload = json.dumps(article.to_dict(), ensure_ascii=False)
    with connect(path) as c:
        cur = c.execute(
            "INSERT OR IGNORE INTO news_articles VALUES(?,?,?,?,?,?,?,?)",
            (article.id, article.fingerprint,
             article.published_at.isoformat() if article.published_at else None,
             article.ingested_at.isoformat(), article.source, article.title,
             article.url, payload),
        )
        return cur.rowcount > 0


def list_articles(limit: int = 100, path: Path | None = None) -> list[dict[str, Any]]:
    with connect(path) as c:
        rows = c.execute("SELECT payload FROM news_articles ORDER BY ingested_at DESC LIMIT ?",
                         (limit,)).fetchall()
    return [json.loads(r["payload"]) for r in rows]


def save_news_event(event: NewsEvent, path: Path | None = None) -> None:
    raw = event.to_dict()
    with connect(path) as c:
        c.execute(
            """INSERT INTO news_events VALUES(?,?,?,?,?,?)
               ON CONFLICT(id) DO UPDATE SET updated_at=excluded.updated_at,
               direction=excluded.direction, impact_score=excluded.impact_score,
               payload=excluded.payload""",
            (event.id, event.first_ingested_at.isoformat(), event.updated_at.isoformat(),
             event.impact.direction.value, event.impact.score,
             json.dumps(raw, ensure_ascii=False)),
        )


def list_news_events(limit: int = 50, path: Path | None = None) -> list[dict[str, Any]]:
    with connect(path) as c:
        rows = c.execute("SELECT payload FROM news_events ORDER BY updated_at DESC LIMIT ?",
                         (limit,)).fetchall()
    return [json.loads(r["payload"]) for r in rows]


def save_strategy(spec: StrategySpec, path: Path | None = None) -> bool:
    with connect(path) as c:
        cur = c.execute(
            "INSERT OR IGNORE INTO strategies VALUES(?,?,?,?,?)",
            (spec.id, spec.strategy_hash, spec.status, spec.created_at.isoformat(),
             json.dumps(spec.to_dict(), ensure_ascii=False)),
        )
        return cur.rowcount > 0


def list_strategies(limit: int = 100, path: Path | None = None) -> list[dict[str, Any]]:
    with connect(path) as c:
        rows = c.execute("SELECT payload FROM strategies ORDER BY created_at DESC LIMIT ?",
                         (limit,)).fetchall()
    return [json.loads(r["payload"]) for r in rows]


def update_strategy_status(strategy_id: str, status: str,
                           path: Path | None = None) -> None:
    with connect(path) as c:
        row = c.execute("SELECT payload FROM strategies WHERE id=?", (strategy_id,)).fetchone()
        if not row:
            return
        payload = json.loads(row["payload"])
        payload["status"] = status
        c.execute("UPDATE strategies SET status=?,payload=? WHERE id=?",
                  (status, json.dumps(payload, ensure_ascii=False), strategy_id))


def save_backtest(report: Any, path: Path | None = None) -> None:
    raw = report.to_dict()
    with connect(path) as c:
        c.execute("INSERT INTO backtests(strategy_id,created_at,passed,payload) VALUES(?,?,?,?)",
                  (report.strategy_id, report.created_at.isoformat(), int(report.passed),
                   json.dumps(raw, ensure_ascii=False)))


def save_paper_order(order: PaperOrder, path: Path | None = None) -> None:
    raw = order.to_dict()
    with connect(path) as c:
        c.execute(
            """INSERT INTO paper_orders VALUES(?,?,?,?,?)
               ON CONFLICT(id) DO UPDATE SET status=excluded.status,
               updated_at=excluded.updated_at,payload=excluded.payload""",
            (order.id, order.strategy_id, order.status,
             (order.closed_at or order.opened_at or parse_time(None)).isoformat(),
             json.dumps(raw, ensure_ascii=False)),
        )


def list_paper_orders(limit: int = 100, path: Path | None = None) -> list[dict[str, Any]]:
    with connect(path) as c:
        rows = c.execute("SELECT payload FROM paper_orders ORDER BY updated_at DESC LIMIT ?",
                         (limit,)).fetchall()
    return [json.loads(r["payload"]) for r in rows]
