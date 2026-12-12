#!/usr/bin/env bash
# Start the local relay and two Godot windows (ECHO + DESK) in the same room.
#   ./scripts/launch_dual_test.sh [ROOM]      GODOT=/path/to/godot to override the binary
set -euo pipefail
cd "$(dirname "$0")/.."
ROOM="${1:-TEST01}"
GODOT="${GODOT:-godot}"
PORT="${PORT:-8765}"

python3 relay/local_dev_relay.py --port "$PORT" &
RELAY_PID=$!
trap 'kill "$RELAY_PID" "${ECHO_PID:-}" "${DESK_PID:-}" 2>/dev/null || true' EXIT
sleep 0.5

"$GODOT" --path . --position 0,60 --resolution 960x540 -- --role=ECHO --room="$ROOM" --relay="ws://127.0.0.1:$PORT" &
ECHO_PID=$!
"$GODOT" --path . --position 960,60 --resolution 960x540 -- --role=DESK --room="$ROOM" --relay="ws://127.0.0.1:$PORT" &
DESK_PID=$!
wait "$ECHO_PID" "$DESK_PID"
