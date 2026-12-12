class_name BureauProtocol
extends RefCounted
## Wire protocol between Client Echo (3D) and Client Desk (2D CRT OS).
## GOLDEN RULE: neither client may hold scene or node references to the other.
##
## Clients send {"type", "payload"}. The relay stamps the rest of the envelope
## (v, room, sender, seq, ts_ms) and broadcasts to both peers, sender included,
## so both sides apply events in the same relay-assigned order.

const PROTOCOL_VERSION: int = 1

const ROLE_ECHO: String = "ECHO"
const ROLE_DESK: String = "DESK"
const ROLE_RELAY: String = "RELAY"

const SESSION_READY: String = "SESSION_READY"
const TIMER_PENALTY: String = "TIMER_PENALTY"
const BREAKER_STATE_CHANGED: String = "BREAKER_STATE_CHANGED"
const REMOTE_OVERRIDE_TRIGGERED: String = "REMOTE_OVERRIDE_TRIGGERED"
const FAX_TRANSMITTED: String = "FAX_TRANSMITTED"
const INDICTMENT_DRAFT_UPDATED: String = "INDICTMENT_DRAFT_UPDATED"
const CASE_COMPLETED: String = "CASE_COMPLETED"
const PEER_DISCONNECTED: String = "PEER_DISCONNECTED"
const PACKET_REJECTED: String = "PACKET_REJECTED"

const KNOWN_TYPES: Array[String] = [
	SESSION_READY,
	TIMER_PENALTY,
	BREAKER_STATE_CHANGED,
	REMOTE_OVERRIDE_TRIGGERED,
	FAX_TRANSMITTED,
	INDICTMENT_DRAFT_UPDATED,
	CASE_COMPLETED,
	PEER_DISCONNECTED,
	PACKET_REJECTED,
]

## Indictment draft fields, in INDICTMENT.EXE order.
const INDICTMENT_FIELDS: Array[String] = ["culprit", "accomplice", "window", "vector", "motive"]


static func encode_event(event_type: String, payload: Dictionary) -> String:
	return JSON.stringify({"type": event_type, "payload": payload})


## Returns the decoded envelope, or an empty Dictionary for anything malformed or
## unknown. Never raises: bad packets are logged and ignored.
static func decode_event(raw_json: String) -> Dictionary:
	var parser: JSON = JSON.new()
	if parser.parse(raw_json) != OK or typeof(parser.data) != TYPE_DICTIONARY:
		push_warning("BureauProtocol: dropped malformed packet")
		return {}
	var packet: Dictionary = parser.data
	if typeof(packet.get("type")) != TYPE_STRING or typeof(packet.get("payload")) != TYPE_DICTIONARY:
		push_warning("BureauProtocol: dropped packet without type/payload")
		return {}
	var event_type: String = packet["type"]
	if not KNOWN_TYPES.has(event_type):
		push_warning("BureauProtocol: ignored unknown event type '%s'" % event_type)
		return {}
	return packet
