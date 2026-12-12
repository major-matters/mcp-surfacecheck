extends Control
## Boot screen. Reads --role= / --room= / --case= / --relay= / --loopback from the
## command line (after "--") so scripts/launch tooling can start either client.
## The interactive role picker and room-code entry are built on top of this node.

signal boot_ready(role: String, room: String)

var role: String = ""
var room: String = ""


func _ready() -> void:
	var case_id: String = CaseLoader.default_case_id()
	for argument: String in OS.get_cmdline_user_args():
		if argument == "--loopback":
			RelayClient.loopback = true
		elif argument.begins_with("--role="):
			role = argument.trim_prefix("--role=").to_upper()
		elif argument.begins_with("--room="):
			room = argument.trim_prefix("--room=").to_upper()
		elif argument.begins_with("--case="):
			case_id = argument.trim_prefix("--case=")
		elif argument.begins_with("--relay="):
			RelayClient.relay_base_url = argument.trim_prefix("--relay=")
	if not CaseLoader.load_campaign_case(case_id):
		return
	if role in [BureauProtocol.ROLE_ECHO, BureauProtocol.ROLE_DESK] and not room.is_empty():
		var result: Error = RelayClient.connect_to_room(room, role)
		if result != OK:
			push_warning("BootLauncher: relay connection failed (%d)" % result)
			return
		boot_ready.emit(role, room)
