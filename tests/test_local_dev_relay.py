"""End-to-end tests for the local dev relay over real localhost WebSockets."""

from __future__ import annotations

import asyncio
import json
from typing import Any, Awaitable, Callable

import pytest
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

from relay.local_dev_relay import CLOSE_ROLE_TAKEN, Relay, parse_join, parse_packet

TIMEOUT: float = 3.0


def run_with_relay(scenario: Callable[[str], Awaitable[None]]) -> None:
    async def runner() -> None:
        server = await Relay(sweep_timer_sec=2400).start("127.0.0.1", 0)
        port: int = next(iter(server.sockets)).getsockname()[1]
        try:
            await asyncio.wait_for(scenario(f"ws://127.0.0.1:{port}"), timeout=15)
        finally:
            server.close()
            await server.wait_closed()

    asyncio.run(runner())


async def recv(ws: ClientConnection) -> dict[str, Any]:
    packet: dict[str, Any] = json.loads(await asyncio.wait_for(ws.recv(), TIMEOUT))
    return packet


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/?room=TEST01&role=ECHO", ("TEST01", "ECHO")),
        ("/?room=test01&role=desk", ("TEST01", "DESK")),
        ("/?room=123456&role=DESK", ("123456", "DESK")),
        ("/?room=TEST1&role=ECHO", None),
        ("/?room=TEST012&role=ECHO", None),
        ("/?room=TEST-1&role=ECHO", None),
        ("/?room=TEST01&role=SPY", None),
        ("/", None),
    ],
)
def test_parse_join(path: str, expected: tuple[str, str] | None) -> None:
    assert parse_join(path) == expected


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        (b"\x00\x01", "BINARY_FRAME"),
        ("{not json", "INVALID_JSON"),
        ("[1,2]", "NOT_AN_OBJECT"),
        ('{"payload":{}}', "BAD_TYPE"),
        ('{"type":7}', "BAD_TYPE"),
        ('{"type":"SESSION_READY"}', "RELAY_ONLY_TYPE"),
        ('{"type":"X","payload":[1]}', "BAD_PAYLOAD"),
    ],
)
def test_parse_packet_rejections(raw: str | bytes, reason: str) -> None:
    assert parse_packet(raw) == reason


def test_pairing_emits_session_ready_and_relays_in_order() -> None:
    async def scenario(url: str) -> None:
        async with connect(f"{url}/?room=TEST01&role=ECHO") as echo:
            async with connect(f"{url}/?room=TEST01&role=DESK") as desk:
                for ws in (echo, desk):
                    ready: dict[str, Any] = await recv(ws)
                    assert ready["type"] == "SESSION_READY"
                    assert ready["sender"] == "RELAY"
                    assert ready["payload"]["sweep_timer_sec"] == 2400
                    assert ready["payload"]["resumed"] is False

                payload: dict[str, Any] = {"panel_id": "P", "active_switches": ["S1"], "total_amps": 5, "tripped": False}
                # A spoofed sender/room must be overwritten by the relay.
                await echo.send(json.dumps({"type": "BREAKER_STATE_CHANGED", "sender": "DESK", "room": "HACKED", "payload": payload}))
                await desk.send(json.dumps({"type": "REMOTE_OVERRIDE_TRIGGERED", "payload": {"target_lock_id": "L", "unlocked": True}}))
                echo_seen: list[dict[str, Any]] = [await recv(echo), await recv(echo)]
                desk_seen: list[dict[str, Any]] = [await recv(desk), await recv(desk)]
                assert echo_seen == desk_seen
                first: dict[str, Any] = next(p for p in echo_seen if p["type"] == "BREAKER_STATE_CHANGED")
                assert (first["sender"], first["room"], first["v"], first["payload"]) == ("ECHO", "TEST01", 1, payload)
                assert [p["seq"] for p in echo_seen] == sorted(p["seq"] for p in echo_seen)
                assert len({p["seq"] for p in echo_seen}) == 2

    run_with_relay(scenario)


def test_malformed_packets_do_not_break_the_session() -> None:
    async def scenario(url: str) -> None:
        async with connect(f"{url}/?room=ABC123&role=ECHO") as echo, connect(f"{url}/?room=ABC123&role=DESK") as desk:
            await recv(echo)
            await recv(desk)
            for garbage in ("{not json", "[]", '{"type":""}', b"\xff\xfe", '{"type":"SESSION_READY","payload":{}}'):
                await echo.send(garbage)
                rejected: dict[str, Any] = await recv(echo)
                assert rejected["type"] == "PACKET_REJECTED"
            await echo.send(json.dumps({"type": "SOME_FUTURE_EVENT", "payload": {"k": 1}}))
            # DESK saw none of the garbage: its next packet is the valid event.
            forwarded: dict[str, Any] = await recv(desk)
            assert (forwarded["type"], forwarded["sender"], forwarded["payload"]) == ("SOME_FUTURE_EVENT", "ECHO", {"k": 1})

    run_with_relay(scenario)


def test_rooms_are_isolated() -> None:
    async def scenario(url: str) -> None:
        async with connect(f"{url}/?room=ROOM01&role=ECHO") as e1, connect(f"{url}/?room=ROOM01&role=DESK") as d1:
            async with connect(f"{url}/?room=ROOM02&role=ECHO") as e2, connect(f"{url}/?room=ROOM02&role=DESK") as d2:
                for ws in (e1, d1, e2, d2):
                    assert (await recv(ws))["type"] == "SESSION_READY"
                await e1.send(json.dumps({"type": "PING_ONE", "payload": {}}))
                await e2.send(json.dumps({"type": "PING_TWO", "payload": {}}))
                assert ((await recv(d1))["type"], (await recv(d2))["type"]) == ("PING_ONE", "PING_TWO")
                assert (await recv(e2))["room"] == "ROOM02"

    run_with_relay(scenario)


def test_duplicate_role_is_refused() -> None:
    async def scenario(url: str) -> None:
        async with connect(f"{url}/?room=TEST01&role=ECHO"):
            async with connect(f"{url}/?room=TEST01&role=ECHO") as intruder:
                with pytest.raises(ConnectionClosed):
                    await asyncio.wait_for(intruder.recv(), TIMEOUT)
                assert intruder.close_code == CLOSE_ROLE_TAKEN

    run_with_relay(scenario)


def test_bad_join_is_refused_with_http_400() -> None:
    async def scenario(url: str) -> None:
        for path in ("/?room=SHORT&role=ECHO", "/?room=TEST01&role=SPY", "/"):
            with pytest.raises(InvalidStatus) as excinfo:
                async with connect(f"{url}{path}"):
                    pass
            assert excinfo.value.response.status_code == 400

    run_with_relay(scenario)


def test_disconnect_notice_and_resume() -> None:
    async def scenario(url: str) -> None:
        async with connect(f"{url}/?room=TEST01&role=DESK") as desk:
            async with connect(f"{url}/?room=TEST01&role=ECHO") as echo:
                started: int = (await recv(echo))["payload"]["started_at_ms"]
                await recv(desk)
            left: dict[str, Any] = await recv(desk)
            assert (left["type"], left["payload"]) == ("PEER_DISCONNECTED", {"role": "ECHO"})
            async with connect(f"{url}/?room=TEST01&role=ECHO") as echo:
                ready: dict[str, Any] = await recv(echo)
                assert ready["type"] == "SESSION_READY"
                assert ready["payload"] == {"sweep_timer_sec": 2400, "started_at_ms": started, "resumed": True}

    run_with_relay(scenario)
