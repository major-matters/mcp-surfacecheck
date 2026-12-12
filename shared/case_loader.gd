extends Node
## Autoload. Loads data-driven case manifests from res://cases/<case_id>/manifest.json.
## No suspect names, PINs, or breaker loads live in game scripts.
##
## The raw manifest stays private to this node. Clients read through the role
## views below; the clue matrix and indictment answers are never handed out.

signal case_loaded(case_id: String)

const DEFAULT_CASE_SETTING: String = "dead_drop_bureau/default_case"
## Indictment draft field -> solution_locks answer key / options list.
const ANSWER_KEY_FOR_FIELD: Dictionary = {
	"culprit": "culprit_id",
	"accomplice": "accomplice_id",
	"window": "time_window_id",
	"vector": "method_vector_id",
	"motive": "motive_id",
}
const OPTIONS_KEY_FOR_FIELD: Dictionary = {
	"culprit": "culprit",
	"accomplice": "accomplice",
	"window": "time_window",
	"vector": "method_vector",
	"motive": "motive",
}

var _manifest: Dictionary = {}


func default_case_id() -> String:
	return str(ProjectSettings.get_setting(DEFAULT_CASE_SETTING, ""))


func load_campaign_case(case_id: String) -> bool:
	var path: String = "res://cases/%s/manifest.json" % case_id
	if not FileAccess.file_exists(path):
		push_error("Case manifest missing at: " + path)
		return false
	var parser: JSON = JSON.new()
	if parser.parse(FileAccess.get_file_as_string(path)) != OK or typeof(parser.data) != TYPE_DICTIONARY:
		push_error("Invalid JSON in manifest: " + path)
		return false
	_manifest = parser.data
	case_loaded.emit(case_id)
	return true


func is_loaded() -> bool:
	return not _manifest.is_empty()


func meta() -> Dictionary:
	return _section_dict("meta").duplicate(true)


func rooms() -> Array[Dictionary]:
	return _section_list("rooms")


## ECHO view: physical props only. No database records, no desk-only labels.
func echo_props() -> Array[Dictionary]:
	return _section_list("echo_props")


func echo_props_in_room(room_id: String) -> Array[Dictionary]:
	var result: Array[Dictionary] = []
	for prop: Dictionary in echo_props():
		if prop.get("room_id", "") == room_id:
			result.append(prop)
	return result


func echo_prop(prop_id: String) -> Dictionary:
	for prop: Dictionary in echo_props():
		if prop.get("prop_id", "") == prop_id:
			return prop
	return {}


## ECHO view of a panel: switch ids only. Labels and loads are DESK knowledge.
func echo_panel_switch_ids(panel_id: String) -> Array[String]:
	var ids: Array[String] = []
	for switch: Dictionary in _panel_switches(panel_id):
		ids.append(str(switch.get("id", "")))
	return ids


## DESK view: searchable records.
func desk_records() -> Array[Dictionary]:
	var result: Array[Dictionary] = []
	for record: Dictionary in _section_list("desk_records"):
		record.erase("is_forged")
		result.append(record)
	return result


## DESK view of a panel: labels and loads for CAD-VIEW.
func desk_panel(panel_id: String) -> Dictionary:
	return _panel(panel_id).duplicate(true)


## DESK view of suspects: dossier facts only. Trait tokens are solver data.
func desk_suspects() -> Array[Dictionary]:
	var result: Array[Dictionary] = []
	for suspect: Dictionary in _section_list("suspects"):
		suspect.erase("traits")
		result.append(suspect)
	return result


func desk_override_lock_ids() -> Array[String]:
	var ids: Array[String] = []
	for lock: Dictionary in _section_list("locks"):
		if lock.get("type", "") == "DESK_OVERRIDE":
			ids.append(str(lock.get("lock_id", "")))
	return ids


func indictment_options(field: String) -> Array[Dictionary]:
	var options: Dictionary = _section_dict("solution_locks").get("options", {})
	var result: Array[Dictionary] = []
	for option: Variant in options.get(OPTIONS_KEY_FOR_FIELD.get(field, ""), []):
		if typeof(option) == TYPE_DICTIONARY:
			result.append((option as Dictionary).duplicate(true))
	return result


func validate_electrical_combo(panel_id: String, active_switches: Array[String]) -> Dictionary:
	var panel: Dictionary = _panel(panel_id)
	var max_amps: int = int(panel.get("max_amps", 0))
	var total_amps: int = 0
	var shorted_switch: String = ""
	var powered_targets: Array[String] = []
	for switch: Dictionary in _panel_switches(panel_id):
		var switch_id: String = str(switch.get("id", ""))
		if not active_switches.has(switch_id):
			continue
		total_amps += int(switch.get("amps", 0))
		if bool(switch.get("shorted", false)) and shorted_switch.is_empty():
			shorted_switch = switch_id
		for target: Variant in switch.get("powers_targets", []):
			if not powered_targets.has(str(target)):
				powered_targets.append(str(target))
	var tripped: bool = not shorted_switch.is_empty() or total_amps > max_amps
	var reason: String = ""
	if tripped:
		var tag: String = panel_id.replace("-", "").to_upper()
		if shorted_switch.is_empty():
			reason = "PANEL_%s_OVERLOAD_%dA" % [tag, total_amps]
		else:
			reason = "PANEL_%s_SHORT_%s" % [tag, shorted_switch.replace("-", "")]
	var no_targets: Array[String] = []
	return {
		"panel_id": panel_id,
		"total_amps": total_amps,
		"max_amps": max_amps,
		"tripped": tripped,
		"penalty_sec": int(panel.get("penalty_sec", 0)) if tripped else 0,
		"reason": reason,
		"powered_targets": no_targets if tripped else powered_targets,
	}


func check_pin(lock_id: String, attempt: String) -> bool:
	var lock: Dictionary = _lock(lock_id)
	return lock.get("type", "") == "PIN" and str(lock.get("expected_pin", "")) == attempt and not attempt.is_empty()


## True when a mag lock opens, or a desk override is usable, with these switches live.
func is_lock_powered(lock_id: String, active_switches: Array[String]) -> bool:
	var lock: Dictionary = _lock(lock_id)
	if lock.is_empty():
		return false
	var switch_id: Variant = lock.get("powered_by_switch")
	if switch_id == null:
		return lock.get("type", "") == "DESK_OVERRIDE"
	return active_switches.has(str(switch_id))


func grade_indictment(selection: Dictionary) -> Dictionary:
	var solution: Dictionary = _section_dict("solution_locks")
	var correct: int = 0
	for field: String in BureauProtocol.INDICTMENT_FIELDS:
		if str(selection.get(field, "")) == str(solution.get(ANSWER_KEY_FOR_FIELD[field], "<unset>")):
			correct += 1
	return {
		"solved": correct == BureauProtocol.INDICTMENT_FIELDS.size(),
		"correct_count": correct,
		"total": BureauProtocol.INDICTMENT_FIELDS.size(),
	}


func _section_dict(key: String) -> Dictionary:
	var value: Variant = _manifest.get(key, {})
	return value if typeof(value) == TYPE_DICTIONARY else {}


func _section_list(key: String) -> Array[Dictionary]:
	var result: Array[Dictionary] = []
	var value: Variant = _manifest.get(key, [])
	if typeof(value) == TYPE_ARRAY:
		for item: Variant in value:
			if typeof(item) == TYPE_DICTIONARY:
				result.append((item as Dictionary).duplicate(true))
	return result


func _panel(panel_id: String) -> Dictionary:
	for panel: Dictionary in _section_list("electrical_panels"):
		if panel.get("panel_id", "") == panel_id:
			return panel
	return {}


func _panel_switches(panel_id: String) -> Array[Dictionary]:
	var result: Array[Dictionary] = []
	for switch: Variant in _panel(panel_id).get("switches", []):
		if typeof(switch) == TYPE_DICTIONARY:
			result.append(switch)
	return result


func _lock(lock_id: String) -> Dictionary:
	for lock: Dictionary in _section_list("locks"):
		if lock.get("lock_id", "") == lock_id:
			return lock
	return {}
