class_name DeskOSController
extends Control
## Player 2 (Archivist 'DESK') BUREAU-OS v4.2 controller.
## Modules: QUERY.EXE, CAD-VIEW, TIMELINE.LOG, FAX-INBOX, INDICTMENT.EXE
## All state here is applied from relay events, never from local calls.

signal breaker_state_changed(panel_id: String, state: Dictionary)
signal fax_received(fax: Dictionary)
signal timer_changed(seconds_remaining: float)
signal indictment_changed(draft: Dictionary)
signal case_completed(verdict: Dictionary)

var panel_states: Dictionary = {}
var received_faxes: Array[Dictionary] = []
var opened_locks: Array[String] = []
var indictment_draft: Dictionary = {}
var seconds_remaining: float = 0.0
var timer_running: bool = false
var verdict: Dictionary = {}


func _ready() -> void:
	_reset_draft()
	RelayClient.event_received.connect(_on_relay_event)


func _process(delta: float) -> void:
	if timer_running and seconds_remaining > 0.0:
		seconds_remaining = maxf(0.0, seconds_remaining - delta)
		timer_changed.emit(seconds_remaining)


## QUERY.EXE: case-insensitive substring search; several words are AND-ed.
func query_database(search_term: String) -> Array[Dictionary]:
	var hits: Array[Dictionary] = []
	var terms: PackedStringArray = search_term.to_lower().split(" ", false)
	if terms.is_empty():
		return hits
	for record: Dictionary in CaseLoader.desk_records():
		var haystack: String = "%s %s %s %s" % [
			record.get("doc_id", ""),
			record.get("title", ""),
			record.get("body_markdown", ""),
			" ".join(PackedStringArray(record.get("keywords", []))),
		]
		haystack = haystack.to_lower()
		var matched: bool = true
		for term: String in terms:
			if not haystack.contains(term):
				matched = false
				break
		if matched:
			hits.append(record)
	return hits


## TIMELINE.LOG: timestamped records in chronological order.
func timeline_records() -> Array[Dictionary]:
	var rows: Array[Dictionary] = []
	for record: Dictionary in CaseLoader.desk_records():
		if record.get("app_target", "") == "TIMELINE" and record.get("timestamp_sort") != null:
			rows.append(record)
	rows.sort_custom(func(a: Dictionary, b: Dictionary) -> bool: return str(a["timestamp_sort"]) < str(b["timestamp_sort"]))
	return rows


func active_switches() -> Array[String]:
	var live: Array[String] = []
	for state: Dictionary in panel_states.values():
		if not bool(state.get("tripped", false)):
			for switch_id: Variant in state.get("active_switches", []):
				live.append(str(switch_id))
	return live


## Remote override terminal. Only works while the lock's circuit is live.
func trigger_remote_door_override(lock_id: String) -> bool:
	if not CaseLoader.desk_override_lock_ids().has(lock_id):
		return false
	if not CaseLoader.is_lock_powered(lock_id, active_switches()):
		return false
	return RelayClient.send_event(BureauProtocol.REMOTE_OVERRIDE_TRIGGERED, {
		"target_lock_id": lock_id,
		"unlocked": true,
	})


## INDICTMENT.EXE: changing any field clears both confirmations.
func set_indictment_field(field: String, option_id: String) -> bool:
	if not BureauProtocol.INDICTMENT_FIELDS.has(field):
		return false
	var draft: Dictionary = indictment_draft.duplicate(true)
	draft[field] = option_id
	draft["echo_confirmed"] = false
	draft["desk_confirmed"] = false
	return RelayClient.send_event(BureauProtocol.INDICTMENT_DRAFT_UPDATED, draft)


func confirm_indictment(confirmed: bool) -> bool:
	var draft: Dictionary = indictment_draft.duplicate(true)
	draft["desk_confirmed"] = confirmed
	return RelayClient.send_event(BureauProtocol.INDICTMENT_DRAFT_UPDATED, draft)


func _reset_draft() -> void:
	indictment_draft = {"echo_confirmed": false, "desk_confirmed": false}
	for field: String in BureauProtocol.INDICTMENT_FIELDS:
		indictment_draft[field] = ""


func _on_relay_event(event: Dictionary) -> void:
	var payload: Dictionary = event.get("payload", {})
	match str(event.get("type", "")):
		BureauProtocol.SESSION_READY:
			var total: float = float(payload.get("sweep_timer_sec", CaseLoader.meta().get("sweep_timer_sec", 0)))
			if not bool(payload.get("resumed", false)):
				seconds_remaining = total
			timer_running = true
			timer_changed.emit(seconds_remaining)
		BureauProtocol.TIMER_PENALTY:
			seconds_remaining = maxf(0.0, seconds_remaining - float(payload.get("deduct_sec", 0)))
			timer_changed.emit(seconds_remaining)
		BureauProtocol.BREAKER_STATE_CHANGED:
			var panel_id: String = str(payload.get("panel_id", ""))
			panel_states[panel_id] = payload.duplicate(true)
			breaker_state_changed.emit(panel_id, payload)
		BureauProtocol.REMOTE_OVERRIDE_TRIGGERED:
			var lock_id: String = str(payload.get("target_lock_id", ""))
			if bool(payload.get("unlocked", false)) and not opened_locks.has(lock_id):
				opened_locks.append(lock_id)
		BureauProtocol.FAX_TRANSMITTED:
			received_faxes.append(payload.duplicate(true))
			fax_received.emit(payload)
		BureauProtocol.INDICTMENT_DRAFT_UPDATED:
			_apply_draft(payload)
		BureauProtocol.CASE_COMPLETED:
			verdict = payload.duplicate(true)
			timer_running = false
			case_completed.emit(verdict)


func _apply_draft(payload: Dictionary) -> void:
	for key: String in indictment_draft.keys():
		if payload.has(key):
			indictment_draft[key] = payload[key]
	indictment_changed.emit(indictment_draft)
	if bool(indictment_draft["echo_confirmed"]) and bool(indictment_draft["desk_confirmed"]) and verdict.is_empty():
		# DESK owns the manifest answers, so DESK grades and announces the verdict.
		var result: Dictionary = CaseLoader.grade_indictment(indictment_draft)
		result["selection"] = indictment_draft.duplicate(true)
		result["seconds_remaining"] = seconds_remaining
		RelayClient.send_event(BureauProtocol.CASE_COMPLETED, result)
