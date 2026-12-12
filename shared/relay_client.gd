extends Node
## Autoload WebSocket relay client connecting ECHO <-> DESK.
## Joins ws(s)://<relay>/?room=<6 chars>&role=ECHO|DESK.

signal event_received(event: Dictionary)
signal connection_state_changed(connected: bool)

const RELAY_URL_SETTING: String = "dead_drop_bureau/relay_url"

var relay_base_url: String = ""
var room_code: String = ""
var local_role: String = ""
## Solo-developer mode: events are stamped and delivered locally with no socket.
var loopback: bool = false

var _socket: WebSocketPeer = WebSocketPeer.new()
var _is_connected: bool = false
var _loopback_seq: int = 0


func _ready() -> void:
	relay_base_url = str(ProjectSettings.get_setting(RELAY_URL_SETTING, ""))


func connect_to_room(code: String, role: String) -> Error:
	room_code = code.strip_edges().to_upper()
	local_role = role.strip_edges().to_upper()
	if loopback:
		return OK
	var url: String = "%s/?room=%s&role=%s" % [relay_base_url, room_code.uri_encode(), local_role.uri_encode()]
	return _socket.connect_to_url(url)


func is_online() -> bool:
	return loopback or _socket.get_ready_state() == WebSocketPeer.STATE_OPEN


## Sends an event. State must only be applied when it comes back via event_received.
func send_event(event_type: String, payload: Dictionary) -> bool:
	if loopback:
		_loopback_seq += 1
		event_received.emit({
			"v": BureauProtocol.PROTOCOL_VERSION,
			"type": event_type,
			"room": room_code,
			"sender": local_role,
			"seq": _loopback_seq,
			"ts_ms": int(Time.get_unix_time_from_system() * 1000.0),
			"payload": payload.duplicate(true),
		})
		return true
	if _socket.get_ready_state() != WebSocketPeer.STATE_OPEN:
		return false
	return _socket.send_text(BureauProtocol.encode_event(event_type, payload)) == OK


func _process(_delta: float) -> void:
	if loopback:
		return
	_socket.poll()
	var state: WebSocketPeer.State = _socket.get_ready_state()
	if state == WebSocketPeer.STATE_OPEN:
		if not _is_connected:
			_is_connected = true
			connection_state_changed.emit(true)
		while _socket.get_available_packet_count() > 0:
			var event: Dictionary = BureauProtocol.decode_event(_socket.get_packet().get_string_from_utf8())
			if not event.is_empty():
				event_received.emit(event)
	elif state == WebSocketPeer.STATE_CLOSED and _is_connected:
		_is_connected = false
		connection_state_changed.emit(false)
