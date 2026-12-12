// node --test relay/   (no Cloudflare runtime needed: exercises the transport-free logic)
import assert from "node:assert/strict";
import { test } from "node:test";
import { RoomState, parseJoin, parsePacket } from "./cloudflare_room_relay.js";

const inbox = () => {
  const seen = [];
  const send = (message) => seen.push(JSON.parse(message));
  return { seen, send };
};

test("parseJoin accepts 6-char codes and both roles only", () => {
  assert.deepEqual(parseJoin("wss://x/?room=test01&role=desk"), { room: "TEST01", role: "DESK" });
  for (const bad of ["?room=TEST1&role=ECHO", "?room=TEST012&role=ECHO", "?room=TEST-1&role=ECHO", "?room=TEST01&role=SPY", ""]) {
    assert.equal(parseJoin(`wss://x/${bad}`), null);
  }
});

test("parsePacket rejects every malformed shape", () => {
  const cases = [
    [new ArrayBuffer(2), "BINARY_FRAME"], ["{not json", "INVALID_JSON"], ["[1,2]", "NOT_AN_OBJECT"],
    ["null", "NOT_AN_OBJECT"], ['{"payload":{}}', "BAD_TYPE"], ['{"type":7}', "BAD_TYPE"],
    ['{"type":"SESSION_READY"}', "RELAY_ONLY_TYPE"], ['{"type":"X","payload":[1]}', "BAD_PAYLOAD"],
  ];
  for (const [raw, error] of cases) assert.equal(parsePacket(raw).error, error);
  assert.deepEqual(parsePacket('{"type":"X"}'), { type: "X", payload: {} });
});

test("pairing, stamping, ordering, rejection and resume", () => {
  let clock = 1000;
  const room = new RoomState("TEST01", { now: () => clock++ });
  const echo = inbox();
  const desk = inbox();
  assert.equal(room.join("ECHO", echo.send), true);
  assert.equal(echo.seen.length, 0);
  assert.equal(room.join("ECHO", inbox().send), false);
  assert.equal(room.join("DESK", desk.send), true);
  assert.equal(echo.seen[0].type, "SESSION_READY");
  assert.deepEqual(desk.seen[0].payload, { sweep_timer_sec: 2400, started_at_ms: 1000, resumed: false });

  room.message("ECHO", JSON.stringify({ type: "BREAKER_STATE_CHANGED", sender: "DESK", room: "HACKED", payload: { a: 1 } }));
  room.message("DESK", JSON.stringify({ type: "REMOTE_OVERRIDE_TRIGGERED", payload: {} }));
  assert.deepEqual(echo.seen, desk.seen);
  const stamped = echo.seen[1];
  assert.deepEqual([stamped.sender, stamped.room, stamped.v, stamped.payload], ["ECHO", "TEST01", 1, { a: 1 }]);
  assert.deepEqual(echo.seen.map((p) => p.seq), [1, 2, 3]);

  room.message("ECHO", "{not json");
  assert.equal(echo.seen.at(-1).type, "PACKET_REJECTED");
  assert.equal(desk.seen.length, 3);

  room.leave("ECHO", echo.send);
  assert.deepEqual([desk.seen.at(-1).type, desk.seen.at(-1).payload], ["PEER_DISCONNECTED", { role: "ECHO" }]);
  const back = inbox();
  room.join("ECHO", back.send);
  assert.deepEqual(back.seen[0].payload, { sweep_timer_sec: 2400, started_at_ms: 1000, resumed: true });
});

test("a stale socket cannot evict its replacement", () => {
  const room = new RoomState("TEST01");
  const first = inbox();
  room.join("ECHO", first.send);
  room.leave("ECHO", inbox().send);
  assert.equal(room.peers.has("ECHO"), true);
});
