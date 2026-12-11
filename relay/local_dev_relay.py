"""Local WebSocket relay for offline / LAN development of Dead Drop Bureau.

Connect with ``ws://localhost:8765/?room=TEST01&role=ECHO`` (or ``role=DESK``).

* Room codes are exactly six characters, ``A-Z`` / ``0-9``.
* A room holds at most one ECHO and one DESK.
* When both are present the relay emits ``SESSION_READY`` to both.
* Every valid client packet is stamped (``sender``, ``room``, ``seq``, ``ts_ms``) and
  broadcast to *both* peers, sender included, so each client applies events in the
  same relay-assigned order.
* Malformed packets are dropped with a ``PACKET_REJECTED`` notice to the sender;
  they never close the socket or disturb the other peer.

Wire envelope::

    {"v": 1, "type": "...", "room": "TEST01", "sender": "ECHO|DESK|RELAY",
     "seq": 12, "ts_ms": 1700000000000, "payload": {...}}
"""

from __future__ import annotations

import argparse
import asyncio
import http
import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlsplit

from websockets.asyncio.server import Server, ServerConnection, serve
from websockets.exceptions import ConnectionClosed
from websockets.http11 import Request, Response

PROTOCOL_VERSION: int = 1
ROLES: frozenset[str] = frozenset({"ECHO", "DESK"})
ROOM_CODE_RE: re.Pattern[str] = re.compile(r"^[A-Z0-9]{6}$")
RELAY_ONLY_TYPES: frozenset[str] = frozenset({"SESSION_READY", "PEER_DISCONNECTED", "PACKET_REJECTED"})
MAX_TYPE_LEN: int = 64
MAX_PACKET_BYTES: int = 512 * 1024
CLOSE_ROLE_TAKEN: int = 4009
DEFAULT_SWEEP_TIMER_SEC: int = 2400

log: logging.Logger = logging.getLogger("relay")


def now_ms() -> int:
    return int(time.time() * 1000)


def parse_join(path: str) -> tuple[str, str] | None:
    """Return ``(room, role)`` from a request path, or ``None`` if invalid."""
    query: dict[str, list[str]] = parse_qs(urlsplit(path).query)
    room: str = query.get("room", [""])[0].upper()
    role: str = query.get("role", [""])[0].upper()
    if not ROOM_CODE_RE.fullmatch(room) or role not in ROLES:
        return None
    return room, role


def parse_packet(raw: str | bytes) -> tuple[str, dict[str, Any]] | str:
    """Return ``(type, payload)`` for a valid client packet, else a rejection reason."""
    if not isinstance(raw, str):
        return "BINARY_FRAME"
    try:
        data: Any = json.loads(raw)
    except ValueError:
        return "INVALID_JSON"
    if not isinstance(data, dict):
        return "NOT_AN_OBJECT"
    event_type: Any = data.get("type")
    if not isinstance(event_type, str) or not 0 < len(event_type) <= MAX_TYPE_LEN:
        return "BAD_TYPE"
    if event_type in RELAY_ONLY_TYPES:
        return "RELAY_ONLY_TYPE"
    payload: Any = data.get("payload", {})
    if not isinstance(payload, dict):
        return "BAD_PAYLOAD"
    return event_type, payload


@dataclass
class Room:
    code: str
    peers: dict[str, ServerConnection] = field(default_factory=dict)
    seq: int = 0
    started_at_ms: int | None = None


class Relay:
    def __init__(self, sweep_timer_sec: int = DEFAULT_SWEEP_TIMER_SEC) -> None:
        self.sweep_timer_sec: int = sweep_timer_sec
        self.rooms: dict[str, Room] = {}

    def _envelope(self, room: Room, sender: str, event_type: str, payload: dict[str, Any]) -> str:
        room.seq += 1
        return json.dumps(
            {
                "v": PROTOCOL_VERSION,
                "type": event_type,
                "room": room.code,
                "sender": sender,
                "seq": room.seq,
                "ts_ms": now_ms(),
                "payload": payload,
            },
            separators=(",", ":"),
        )

    async def _broadcast(self, room: Room, message: str) -> None:
        for peer in list(room.peers.values()):
            try:
                await peer.send(message)
            except ConnectionClosed:
                pass

    def process_request(self, connection: ServerConnection, request: Request) -> Response | None:
        if parse_join(request.path) is None:
            return connection.respond(
                http.HTTPStatus.BAD_REQUEST,
                "expected ?room=<6 chars A-Z0-9>&role=ECHO|DESK\n",
            )
        return None

    async def handler(self, ws: ServerConnection) -> None:
        assert ws.request is not None
        joined: tuple[str, str] | None = parse_join(ws.request.path)
        assert joined is not None  # guaranteed by process_request
        code, role = joined
        room: Room = self.rooms.setdefault(code, Room(code))
        if role in room.peers:
            await ws.close(CLOSE_ROLE_TAKEN, "ROLE_TAKEN")
            return
        room.peers[role] = ws
        log.info("%s joined %s", role, code)
        try:
            if len(room.peers) == len(ROLES):
                resumed: bool = room.started_at_ms is not None
                if room.started_at_ms is None:
                    room.started_at_ms = now_ms()
                await self._broadcast(
                    room,
                    self._envelope(
                        room,
                        "RELAY",
                        "SESSION_READY",
                        {
                            "sweep_timer_sec": self.sweep_timer_sec,
                            "started_at_ms": room.started_at_ms,
                            "resumed": resumed,
                        },
                    ),
                )
            async for raw in ws:
                parsed: tuple[str, dict[str, Any]] | str = parse_packet(raw)
                if isinstance(parsed, str):
                    log.warning("dropped packet from %s in %s: %s", role, code, parsed)
                    await ws.send(
                        json.dumps(
                            {
                                "v": PROTOCOL_VERSION,
                                "type": "PACKET_REJECTED",
                                "room": code,
                                "sender": "RELAY",
                                "seq": 0,
                                "ts_ms": now_ms(),
                                "payload": {"reason": parsed},
                            }
                        )
                    )
                    continue
                event_type, payload = parsed
                await self._broadcast(room, self._envelope(room, role, event_type, payload))
        except ConnectionClosed:
            pass
        finally:
            if room.peers.get(role) is ws:
                del room.peers[role]
            log.info("%s left %s", role, code)
            if room.peers:
                await self._broadcast(
                    room, self._envelope(room, "RELAY", "PEER_DISCONNECTED", {"role": role})
                )
            else:
                self.rooms.pop(code, None)

    async def start(self, host: str, port: int) -> Server:
        return await serve(
            self.handler,
            host,
            port,
            process_request=self.process_request,
            max_size=MAX_PACKET_BYTES,
        )


async def _run(host: str, port: int, sweep_timer_sec: int) -> None:
    server: Server = await Relay(sweep_timer_sec).start(host, port)
    log.info("relay listening on ws://%s:%d", host, port)
    await server.serve_forever()


def main() -> None:
    parser = argparse.ArgumentParser(description="Dead Drop Bureau local dev relay")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--sweep-timer-sec", type=int, default=DEFAULT_SWEEP_TIMER_SEC)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        asyncio.run(_run(args.host, args.port, args.sweep_timer_sec))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
