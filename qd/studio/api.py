"""FastAPI application for the local/LAN QuantDesk Studio."""

from __future__ import annotations

import asyncio
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import (Depends, FastAPI, Header, HTTPException, Request, WebSocket,
                     WebSocketDisconnect)
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from qd.arena import get_arena
from qd.arena.scheduler import ArenaScheduler
from qd.core.config import ROOT, get_config
from qd.data.providers import ohlcv
from qd.data.symbols import resolve
from qd.news.calendar import upcoming_events
from qd.news.intelligence import NewsService
from qd.paper import get_paper_engine
from qd.paper.engine import PaperRejected
from qd.paper.runner import PaperStrategyRunner
from qd.realtime import get_engine
from qd.realtime.mt5 import MT5BridgeServer
from qd.studio.models import AuditEvent, PaperOrder
from qd.studio.store import (append_audit, list_audit, list_news_events,
                             list_paper_orders, list_strategies)


class PairRequest(BaseModel):
    code: str


class PaperRequest(BaseModel):
    strategy_id: str
    side: str
    order_type: str = "market"
    quantity: float
    stop: float
    target: float
    requested_price: float | None = None


class AuthState:
    def __init__(self):
        self.pairing_code = f"{secrets.randbelow(1_000_000):06d}"
        self.tokens: set[str] = set()

    def pair(self, code: str) -> str:
        if not secrets.compare_digest(code, self.pairing_code):
            raise ValueError("Mã ghép đôi không đúng")
        token = secrets.token_urlsafe(32)
        self.tokens.add(token)
        return token


auth = AuthState()
news_service = NewsService()


def require_token(x_quantdesk_token: str | None = Header(default=None)) -> None:
    if get_config().studio.lan and x_quantdesk_token not in auth.tokens:
        raise HTTPException(401, "Cần ghép đôi thiết bị với mã hiển thị trên terminal")


@asynccontextmanager
async def lifespan(app: FastAPI):
    cfg = get_config()
    engine = get_engine()
    paper = get_paper_engine()
    if paper.on_tick not in engine.on_tick:
        engine.on_tick.append(paper.on_tick)
    paper_runner = PaperStrategyRunner(paper, lambda: news_service.events)
    await paper_runner.refresh(force=True)
    if paper_runner.on_bar not in engine.on_bar:
        engine.on_bar.append(paper_runner.on_bar)
    engine.start()
    bridge = MT5BridgeServer(engine, cfg.mt5.host, cfg.mt5.port)
    if cfg.mt5.enabled:
        await bridge.start()
    news_service.start()
    arena_scheduler = ArenaScheduler(lambda: engine.noise,
                                     lambda: [e.to_dict() for e in news_service.events[:5]])
    if cfg.arena.enabled:
        arena_scheduler.start()

    async def sync_news():
        while True:
            engine.news_events = list(news_service.events)
            await asyncio.sleep(1)

    sync_task = asyncio.create_task(sync_news(), name="news-to-engine")
    append_audit(AuditEvent("studio.started", {"mt5_port": cfg.mt5.port,
                 "lan": cfg.studio.lan}, actor="studio"))
    try:
        yield
    finally:
        sync_task.cancel()
        await arena_scheduler.stop()
        await news_service.stop()
        await bridge.stop()
        await engine.stop()
        append_audit(AuditEvent("studio.stopped", {}, actor="studio"))


app = FastAPI(title="QuantDesk AI Studio", version="0.2.0", lifespan=lifespan)


@app.get("/api/v1/health")
def health(x_quantdesk_token: str | None = Header(default=None)) -> dict:
    engine = get_engine()
    return {"ok": True, "feed": engine.snapshot().feed_status,
            "news_error": news_service.error, "pairing_required": get_config().studio.lan,
            "paired": (not get_config().studio.lan or x_quantdesk_token in auth.tokens)}


@app.post("/api/v1/auth/pair")
def pair(body: PairRequest) -> dict:
    try:
        return {"token": auth.pair(body.code)}
    except ValueError as exc:
        raise HTTPException(403, str(exc)) from exc


@app.get("/api/v1/market/snapshot", dependencies=[Depends(require_token)])
def market_snapshot() -> dict:
    return get_engine().snapshot().to_dict()


@app.get("/api/v1/noise", dependencies=[Depends(require_token)])
def noise() -> dict | None:
    value = get_engine().noise
    return value.to_dict() if value else None


@app.get("/api/v1/news", dependencies=[Depends(require_token)])
def news(limit: int = 50) -> dict:
    events = [e.to_dict() for e in news_service.events[:limit]] or list_news_events(limit)
    return {"events": events, "articles": [a.to_dict() for a in news_service.articles[:limit]],
            "last_refresh": news_service.last_refresh, "error": news_service.error}


@app.post("/api/v1/news/refresh", dependencies=[Depends(require_token)])
async def refresh_news() -> dict:
    await news_service.refresh()
    get_engine().news_events = list(news_service.events)
    return {"articles": len(news_service.articles), "events": len(news_service.events),
            "error": news_service.error}


@app.get("/api/v1/calendar", dependencies=[Depends(require_token)])
def calendar(days: int = 14) -> list[dict]:
    return [{"name": e.name, "when": e.when.isoformat(), "impact": e.impact,
             "minutes_away": e.minutes_away, "source": e.source, "note": e.note}
            for e in upcoming_events(resolve("XAUUSD"), days)]


@app.get("/api/v1/strategies", dependencies=[Depends(require_token)])
def strategies() -> list[dict]:
    return list_strategies()


@app.post("/api/v1/arena/run", dependencies=[Depends(require_token)])
async def run_arena() -> dict:
    df = await asyncio.to_thread(ohlcv, resolve("XAUUSD"), "1h")
    spec, report = await asyncio.to_thread(get_arena().run, df, get_engine().noise,
                                           [e.to_dict() for e in news_service.events[:5]])
    return {"strategy": spec.to_dict(), "report": report.to_dict()}


@app.get("/api/v1/paper", dependencies=[Depends(require_token)])
def paper_status() -> dict:
    live = get_paper_engine().summary()
    live["persisted"] = list_paper_orders()
    return live


@app.post("/api/v1/paper/orders", dependencies=[Depends(require_token)])
def place_paper(body: PaperRequest) -> dict:
    order = PaperOrder(**body.model_dump())
    try:
        return get_paper_engine().place(order, get_engine().noise,
                                        news_service.events).to_dict()
    except PaperRejected as exc:
        raise HTTPException(409, str(exc)) from exc


@app.get("/api/v1/audit", dependencies=[Depends(require_token)])
def audit_events(limit: int = 100, kind: str | None = None) -> list[dict]:
    return list_audit(min(limit, 500), kind)


@app.get("/api/v1/latency", dependencies=[Depends(require_token)])
def latency() -> dict:
    return get_engine().latency_stats()


@app.websocket("/ws/live")
async def live(websocket: WebSocket):
    token = websocket.query_params.get("token")
    if get_config().studio.lan and token not in auth.tokens:
        await websocket.close(code=4401)
        return
    await websocket.accept()
    engine = get_engine()
    queue = engine.subscribe()
    try:
        await websocket.send_json({"type": "snapshot", "data": engine.snapshot().to_dict()})
        while True:
            await websocket.send_json(await queue.get())
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        engine.unsubscribe(queue)


DIST = ROOT / "web" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")


@app.get("/{path:path}", include_in_schema=False)
def studio_index(path: str):
    target = DIST / path
    if path and target.is_file() and DIST in target.resolve().parents:
        return FileResponse(target)
    index = DIST / "index.html"
    if index.exists():
        return FileResponse(index)
    raise HTTPException(503, "Web chưa build. Chạy: cd web && npm install && npm run build")


def run_server(host: str | None = None, port: int | None = None, lan: bool = False) -> None:
    import uvicorn
    cfg = get_config()
    if lan:
        cfg.studio.lan = True
    bind = "0.0.0.0" if cfg.studio.lan else (host or cfg.studio.host)
    if cfg.studio.lan:
        print(f"QuantDesk pairing code: {auth.pairing_code}")
    uvicorn.run("qd.studio.api:app", host=bind, port=port or cfg.studio.port,
                reload=False, access_log=False)
