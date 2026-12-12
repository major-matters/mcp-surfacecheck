// Cloudflare Worker + Durable Object: 6-character room-code relay (ECHO <-> DESK).
// Mirrors relay/local_dev_relay.py exactly:
//   join    wss://<worker>/?room=<6 chars A-Z0-9>&role=ECHO|DESK
//   clients send {"type", "payload"}; the relay stamps v/room/sender/seq/ts_ms and
//   broadcasts to both peers (sender included) so both apply one event order.

export const PROTOCOL_VERSION = 1;
export const ROLES = ["ECHO", "DESK"];
export const RELAY_ONLY_TYPES = ["SESSION_READY", "PEER_DISCONNECTED", "PACKET_REJECTED"];
export const CLOSE_ROLE_TAKEN = 4009;
export const DEFAULT_SWEEP_TIMER_SEC = 2400;
const ROOM_CODE_RE = /^[A-Z0-9]{6}$/;
const MAX_TYPE_LEN = 64;
const MAX_PACKET_CHARS = 512 * 1024;

export function parseJoin(requestUrl) {
  const params = new URL(requestUrl).searchParams;
  const room = (params.get("room") || "").toUpperCase();
  const role = (params.get("role") || "").toUpperCase();
  return ROOM_CODE_RE.test(room) && ROLES.includes(role) ? { room, role } : null;
}

// Returns {type, payload} for a valid client packet, else {error}.
export function parsePacket(raw) {
  if (typeof raw !== "string") return { error: "BINARY_FRAME" };
  if (raw.length > MAX_PACKET_CHARS) return { error: "TOO_LARGE" };
  let data;
  try {
    data = JSON.parse(raw);
  } catch {
    return { error: "INVALID_JSON" };
  }
  if (data === null || typeof data !== "object" || Array.isArray(data)) return { error: "NOT_AN_OBJECT" };
  const { type } = data;
  if (typeof type !== "string" || type.length === 0 || type.length > MAX_TYPE_LEN) return { error: "BAD_TYPE" };
  if (RELAY_ONLY_TYPES.includes(type)) return { error: "RELAY_ONLY_TYPE" };
  const payload = data.payload === undefined ? {} : data.payload;
  if (payload === null || typeof payload !== "object" || Array.isArray(payload)) return { error: "BAD_PAYLOAD" };
  return { type, payload };
}

// Transport-free room logic. `send` callbacks take one string.
export class RoomState {
  constructor(code, { sweepTimerSec = DEFAULT_SWEEP_TIMER_SEC, now = Date.now } = {}) {
    this.code = code;
    this.sweepTimerSec = sweepTimerSec;
    this.now = now;
    this.peers = new Map(); // role -> send
    this.seq = 0;
    this.startedAtMs = null;
  }

  envelope(sender, type, payload) {
    this.seq += 1;
    return JSON.stringify({
      v: PROTOCOL_VERSION, type, room: this.code, sender, seq: this.seq, ts_ms: this.now(), payload,
    });
  }

  broadcast(message) {
    for (const send of this.peers.values()) {
      try {
        send(message);
      } catch {
        // A dead socket is cleaned up by its own close handler.
      }
    }
  }

  // Returns false when the role is already seated.
  join(role, send) {
    if (this.peers.has(role)) return false;
    this.peers.set(role, send);
    if (this.peers.size === ROLES.length) {
      const resumed = this.startedAtMs !== null;
      if (!resumed) this.startedAtMs = this.now();
      this.broadcast(this.envelope("RELAY", "SESSION_READY", {
        sweep_timer_sec: this.sweepTimerSec, started_at_ms: this.startedAtMs, resumed,
      }));
    }
    return true;
  }

  message(role, raw) {
    const parsed = parsePacket(raw);
    if (parsed.error) {
      const send = this.peers.get(role);
      if (send) {
        send(JSON.stringify({
          v: PROTOCOL_VERSION, type: "PACKET_REJECTED", room: this.code, sender: "RELAY",
          seq: 0, ts_ms: this.now(), payload: { reason: parsed.error },
        }));
      }
      return;
    }
    this.broadcast(this.envelope(role, parsed.type, parsed.payload));
  }

  leave(role, send) {
    if (this.peers.get(role) !== send) return;
    this.peers.delete(role);
    if (this.peers.size > 0) {
      this.broadcast(this.envelope("RELAY", "PEER_DISCONNECTED", { role }));
    }
  }
}

export class BureauRoomRelay {
  constructor(state, env) {
    this.state = state;
    this.env = env;
    this.room = null;
  }

  async fetch(request) {
    if (request.headers.get("Upgrade") !== "websocket") {
      return new Response("Expected WebSocket", { status: 426 });
    }
    const join = parseJoin(request.url);
    if (!join) return new Response("expected ?room=<6 chars A-Z0-9>&role=ECHO|DESK\n", { status: 400 });
    if (!this.room) {
      const sweep = Number(this.env && this.env.SWEEP_TIMER_SEC) || DEFAULT_SWEEP_TIMER_SEC;
      this.room = new RoomState(join.room, { sweepTimerSec: sweep });
    }
    const [client, server] = Object.values(new WebSocketPair());
    server.accept();
    const send = (message) => server.send(message);
    if (!this.room.join(join.role, send)) {
      server.close(CLOSE_ROLE_TAKEN, "ROLE_TAKEN");
      return new Response(null, { status: 101, webSocket: client });
    }
    server.addEventListener("message", (event) => this.room.message(join.role, event.data));
    const leave = () => this.room.leave(join.role, send);
    server.addEventListener("close", leave);
    server.addEventListener("error", leave);
    return new Response(null, { status: 101, webSocket: client });
  }
}

export default {
  async fetch(request, env) {
    const join = parseJoin(request.url);
    if (!join) return new Response("expected ?room=<6 chars A-Z0-9>&role=ECHO|DESK\n", { status: 400 });
    return env.BUREAU_ROOMS.get(env.BUREAU_ROOMS.idFromName(join.room)).fetch(request);
  },
};
