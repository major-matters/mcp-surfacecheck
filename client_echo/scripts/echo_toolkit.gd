class_name EchoToolkit
extends Node3D
## Player 1 (Field Agent 'ECHO') diegetic toolkit controller.
## Tools: 1) Mag-Flashlight + UV bulb  2) RF Signal Sniffer  3) Polaroid 1-bit Fax-Scanner

signal breaker_result(result: Dictionary)
signal fax_charges_changed(remaining: int)

enum ToolMode { FLASHLIGHT, UV_LAMP, RF_SNIFFER, POLAROID_FAX }

@export var current_tool: ToolMode = ToolMode.FLASHLIGHT

var fax_charges_remaining: int = 0
var active_breakers: Array[String] = []
var _draft: Dictionary = {}


func _ready() -> void:
	fax_charges_remaining = int(CaseLoader.meta().get("max_fax_charges", 0))
	RelayClient.event_received.connect(_on_relay_event)


func toggle_uv() -> void:
	current_tool = ToolMode.FLASHLIGHT if current_tool == ToolMode.UV_LAMP else ToolMode.UV_LAMP


## Flips one physical switch. A trip throws every switch back off and costs time.
func toggle_breaker_switch(panel_id: String, switch_id: String) -> Dictionary:
	if active_breakers.has(switch_id):
		active_breakers.erase(switch_id)
	else:
		active_breakers.append(switch_id)
	var result: Dictionary = CaseLoader.validate_electrical_combo(panel_id, active_breakers)
	if bool(result["tripped"]):
		active_breakers.clear()
		RelayClient.send_event(BureauProtocol.TIMER_PENALTY, {
			"deduct_sec": int(result["penalty_sec"]),
			"reason": str(result["reason"]),
		})
	RelayClient.send_event(BureauProtocol.BREAKER_STATE_CHANGED, {
		"panel_id": panel_id,
		"active_switches": active_breakers.duplicate(),
		"total_amps": int(result["total_amps"]),
		"tripped": bool(result["tripped"]),
	})
	breaker_result.emit(result)
	return result


func try_keypad(lock_id: String, attempt: String) -> bool:
	return CaseLoader.check_pin(lock_id, attempt)


## Text the current tool reveals on a prop, or "" if it reveals nothing.
func inspect_prop(prop_id: String) -> String:
	var prop: Dictionary = CaseLoader.echo_prop(prop_id)
	var key: String = "surface_description"
	if current_tool == ToolMode.UV_LAMP:
		key = "uv_hidden_text"
	elif current_tool == ToolMode.RF_SNIFFER:
		key = "rf_hidden_text"
	var text: Variant = prop.get(key)
	return str(text) if text != null else ""


## Sends a 1-bit capture of a faxable prop to DESK. Costs one charge.
func transmit_polaroid_fax(prop_id: String, image_b64_1bit: String) -> bool:
	if fax_charges_remaining <= 0:
		return false
	if CaseLoader.echo_prop(prop_id).get("faxable_asset_id") == null:
		return false
	fax_charges_remaining -= 1
	fax_charges_changed.emit(fax_charges_remaining)
	return RelayClient.send_event(BureauProtocol.FAX_TRANSMITTED, {
		"charges_remaining": fax_charges_remaining,
		"prop_id": prop_id,
		"image_b64_1bit": image_b64_1bit,
	})


## ECHO's half of the dual-confirmation lock-in.
func confirm_indictment(confirmed: bool) -> bool:
	var draft: Dictionary = _draft.duplicate(true)
	draft["echo_confirmed"] = confirmed
	return RelayClient.send_event(BureauProtocol.INDICTMENT_DRAFT_UPDATED, draft)


func _on_relay_event(event: Dictionary) -> void:
	if event.get("type", "") == BureauProtocol.INDICTMENT_DRAFT_UPDATED:
		_draft = (event.get("payload", {}) as Dictionary).duplicate(true)
