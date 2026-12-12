extends Node
## Headless end-to-end check of the shared layer and both client controllers.
##   godot --headless --path . res://tests/godot/smoke_test.tscn
## Runs ECHO and DESK controllers in one process over the loopback relay and plays
## the default case's breaker, override, fax and indictment flow from manifest data.

var _failures: int = 0


func _check(condition: bool, label: String) -> void:
	if condition:
		print("  ok   ", label)
	else:
		_failures += 1
		printerr("  FAIL ", label)


func _ready() -> void:
	_run.call_deferred()


func _run() -> void:
	var root: Window = get_tree().root
	var loader: Node = root.get_node("CaseLoader")
	var relay: Node = root.get_node("RelayClient")
	relay.set("loopback", true)

	_check(BureauProtocol.decode_event("{not json").is_empty(), "malformed JSON is ignored")
	_check(BureauProtocol.decode_event("[1,2]").is_empty(), "non-object packet is ignored")
	_check(BureauProtocol.decode_event('{"type":"FUTURE_EVENT","payload":{}}').is_empty(), "unknown type is ignored")
	_check(BureauProtocol.decode_event('{"type":"TIMER_PENALTY","payload":[]}').is_empty(), "non-object payload is ignored")
	var round_trip: Dictionary = BureauProtocol.decode_event(BureauProtocol.encode_event(BureauProtocol.TIMER_PENALTY, {"deduct_sec": 300}))
	_check(round_trip.get("payload", {}).get("deduct_sec", 0) == 300, "encode/decode round trip")

	_check(not loader.call("load_campaign_case", "no_such_case"), "missing case is refused")
	_check(loader.call("load_campaign_case", loader.call("default_case_id")), "default case loads")
	var meta: Dictionary = loader.call("meta")
	relay.call("connect_to_room", "TEST01", BureauProtocol.ROLE_DESK)

	var desk: DeskOSController = DeskOSController.new()
	var echo: EchoToolkit = EchoToolkit.new()
	root.add_child(desk)
	root.add_child(echo)
	await get_tree().process_frame

	# Role views must not leak solver data or desk-only labels.
	for suspect: Dictionary in loader.call("desk_suspects"):
		_check(not suspect.has("traits"), "desk suspect view hides traits: %s" % suspect.get("id", ""))
	for record: Dictionary in loader.call("desk_records"):
		if record.has("is_forged"):
			_check(false, "desk record view hides is_forged")
	_check(not loader.has_method("manifest") and loader.get("active_manifest") == null, "raw manifest is not exposed")

	relay.call("send_event", BureauProtocol.SESSION_READY, {"sweep_timer_sec": meta["sweep_timer_sec"], "resumed": false})
	_check(is_equal_approx(desk.seconds_remaining, float(meta["sweep_timer_sec"])), "sweep timer starts from the manifest")

	# Electrical puzzle, driven entirely by manifest data.
	var panel: Dictionary = loader.call("desk_panel", loader.call("_section_list", "electrical_panels")[0]["panel_id"])
	var panel_id: String = panel["panel_id"]
	var override_id: String = (loader.call("desk_override_lock_ids") as Array[String])[0]
	var override_switch: String = ""
	var shorted: String = ""
	var safe: Array[String] = []
	for lock: Dictionary in loader.call("_section_list", "locks"):
		if lock["lock_id"] == override_id:
			override_switch = lock["powered_by_switch"]
	for switch: Dictionary in panel["switches"]:
		if switch["shorted"]:
			shorted = switch["id"]
		else:
			safe.append(switch["id"])
	_check((loader.call("echo_panel_switch_ids", panel_id) as Array[String]).size() == (panel["switches"] as Array).size(), "echo sees switch ids")
	_check(not desk.trigger_remote_door_override(override_id), "override refused while its circuit is dead")

	var short_result: Dictionary = echo.toggle_breaker_switch(panel_id, shorted)
	_check(short_result["tripped"] and echo.active_breakers.is_empty(), "shorted switch trips and clears the panel")
	_check(str(short_result["reason"]).contains("SHORT"), "short reason is built from data: %s" % short_result["reason"])
	_check(is_equal_approx(desk.seconds_remaining, float(meta["sweep_timer_sec"]) - float(panel["penalty_sec"])), "penalty reaches the desk timer")

	for switch_id: String in safe:
		echo.toggle_breaker_switch(panel_id, switch_id)
		if echo.active_breakers.is_empty():
			break
	_check(echo.active_breakers.is_empty(), "overloading the panel trips it")
	_check(is_equal_approx(desk.seconds_remaining, float(meta["sweep_timer_sec"]) - 2.0 * float(panel["penalty_sec"])), "second penalty applied")

	var live: Dictionary = echo.toggle_breaker_switch(panel_id, override_switch)
	_check(not live["tripped"] and desk.active_switches().has(override_switch), "desk sees the live switch")
	_check(desk.trigger_remote_door_override(override_id) and desk.opened_locks.has(override_id), "override works once powered")
	_check(not desk.trigger_remote_door_override("NOT_A_LOCK"), "unknown lock is refused")

	# Keypad.
	for lock: Dictionary in loader.call("_section_list", "locks"):
		if lock["type"] == "PIN":
			_check(echo.try_keypad(lock["lock_id"], lock["expected_pin"]), "correct PIN opens the keypad lock")
			_check(not echo.try_keypad(lock["lock_id"], "") and not echo.try_keypad(lock["lock_id"], "x"), "wrong PIN is refused")

	# Tools and fax.
	var faxable: String = ""
	var plain: String = ""
	var uv_checked: bool = false
	for prop: Dictionary in loader.call("echo_props"):
		if prop["faxable_asset_id"] != null and faxable.is_empty():
			faxable = prop["prop_id"]
		if prop["faxable_asset_id"] == null and plain.is_empty():
			plain = prop["prop_id"]
		if prop["uv_hidden_text"] != null and not uv_checked:
			uv_checked = true
			echo.current_tool = EchoToolkit.ToolMode.UV_LAMP
			_check(echo.inspect_prop(prop["prop_id"]) == prop["uv_hidden_text"], "UV reveals hidden text on %s" % prop["prop_id"])
			echo.current_tool = EchoToolkit.ToolMode.FLASHLIGHT
			_check(echo.inspect_prop(prop["prop_id"]) == prop["surface_description"], "flashlight shows only the surface")
	_check(not echo.transmit_polaroid_fax(plain, "AAAA"), "non-faxable prop is refused")
	for shot: int in range(int(meta["max_fax_charges"])):
		_check(echo.transmit_polaroid_fax(faxable, "AAAA"), "fax %d sent" % (shot + 1))
	_check(not echo.transmit_polaroid_fax(faxable, "AAAA"), "no fax charges left")
	_check(desk.received_faxes.size() == int(meta["max_fax_charges"]), "desk inbox received every fax")

	# QUERY.EXE.
	var records: Array[Dictionary] = loader.call("desk_records")
	var words: PackedStringArray = str(records[0]["title"]).split(" ", false)
	_check(desk.query_database("").is_empty(), "empty query returns nothing")
	_check(desk.query_database(str(records[0]["title"]).to_upper()).has(records[0]), "query is case-insensitive")
	_check(desk.query_database("%s %s" % [words[words.size() - 1], words[0]]).has(records[0]), "multi-word query is AND, any order")
	_check(desk.query_database("%s zzqqxx" % words[0]).is_empty(), "AND rejects a missing word")
	var timeline: Array[Dictionary] = desk.timeline_records()
	var ordered: bool = timeline.size() > 1
	for index: int in range(1, timeline.size()):
		ordered = ordered and str(timeline[index - 1]["timestamp_sort"]) <= str(timeline[index]["timestamp_sort"])
	_check(ordered, "timeline is chronological")

	# INDICTMENT.EXE: a wrong lock-in first would end the case, so test grading directly.
	var wrong: Dictionary = {}
	for field: String in BureauProtocol.INDICTMENT_FIELDS:
		wrong[field] = "zz_not_an_option"
		_check((loader.call("indictment_options", field) as Array[Dictionary]).size() >= 2, "options offered for %s" % field)
	_check(not loader.call("grade_indictment", wrong)["solved"], "wrong indictment is not solved")
	var answers: Dictionary = loader.call("_section_dict", "solution_locks")
	for field: String in BureauProtocol.INDICTMENT_FIELDS:
		desk.set_indictment_field(field, answers[loader.get("ANSWER_KEY_FOR_FIELD")[field]])
	desk.confirm_indictment(true)
	_check(desk.verdict.is_empty(), "one confirmation is not enough")
	desk.set_indictment_field(BureauProtocol.INDICTMENT_FIELDS[0], answers["culprit_id"])
	_check(not desk.indictment_draft["desk_confirmed"], "editing a field clears confirmations")
	desk.confirm_indictment(true)
	echo.confirm_indictment(true)
	_check(desk.verdict.get("solved", false) and desk.verdict.get("correct_count", 0) == 5, "dual confirmation completes the case")
	_check(not desk.timer_running, "timer stops on completion")

	print("smoke test: %s" % ("PASSED" if _failures == 0 else "%d FAILED" % _failures))
	get_tree().quit(1 if _failures > 0 else 0)
