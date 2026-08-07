"""NDJSON TCP bridge consumed by the MQL5 Expert Advisor."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from qd.realtime.engine import RealtimeEngine
from qd.studio.models import AuditEvent, TickV1
from qd.studio.store import append_audit


class MT5BridgeServer:
    def __init__(self, engine: RealtimeEngine, host: str, port: int):
        self.engine = engine
        self.host = host
        self.port = port
        self.server: asyncio.Server | None = None
        self.clients = 0

    async def start(self) -> None:
        self.server = await asyncio.start_server(self._client, self.host, self.port)

    async def stop(self) -> None:
        if self.server:
            self.server.close()
            await self.server.wait_closed()
            self.server = None

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername")
        self.clients += 1
        append_audit(AuditEvent("mt5.connected", {"peer": str(peer)}))
        try:
            while not reader.at_eof():
                line = await reader.readline()
                if not line:
                    break
                if len(line) > 8_192:
                    append_audit(AuditEvent("mt5.rejected", {"reason": "packet_too_large"}))
                    continue
                try:
                    raw: dict[str, Any] = json.loads(line)
                    if raw.get("type") == "heartbeat":
                        continue
                    tick = TickV1.from_mapping(raw)
                    await self.engine.process(tick)
                except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
                    append_audit(AuditEvent("mt5.rejected", {"reason": str(exc)[:200]}))
        finally:
            self.clients -= 1
            writer.close()
            await writer.wait_closed()
            append_audit(AuditEvent("mt5.disconnected", {"peer": str(peer)}))
