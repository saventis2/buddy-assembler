extends SceneTree

# Renders the shipped land view from a made-up buddy to PNG files: the land
# view's golden images (README, "Land view goldens"). Run it only through
# tools/land_view_goldens.py, which holds the machine lock, checks the engine,
# imports the project and gives Godot --no-save and a scratch user folder.
# Godot writes its log to the user folder before any script runs, so this
# script's own refusals (see refusal()) are the second line, not the first.
#
# Nothing in a shot can vary between runs: the profile, the clock, the time zone,
# the weather, the camera, the card's art and the ticks are fixed, the view seeds
# its own randomness, and the rain's random drops are left out. So one commit on
# one GPU, driver and engine renders the same pixels, and a difference is a
# change to the view. --fault=card1px moves the card one screen pixel to the
# right before each render: the drift the golden compare must catch.

const LandView = preload("res://scripts/land_view.gd")
const LandData = preload("res://scripts/services/land_data.gd")
const WorldService = preload("res://scripts/services/world_service.gd")

const NO_SAVE_ARG := "--no-save"
const RESULT_PREFIX := "land_view_capture: RESULT "
# A script error stops _run without quitting: give up rather than hang.
const WATCHDOG_SECONDS := 60.0
const SIZE := Vector2i(640, 400)
# 2027-01-15 00:00 UTC. The time zone is UTC, so a shot's hour is its local hour.
const DAY := 1799971200
const TICKS := 8
const TICK_SECONDS := 0.25
const PACK := "res://content/core_pack/"
# The shipped card art: what the Town window shows with no assembled character.
const CARD_STATES := ["idle", "wander", "sit", "sleep", "happy"]
# The buddy has found these places and has seen signs of two more.
const FOUND := ["home", "yard", "wood_heap", "big_tree", "patch", "gate"]
const SIGNS := ["long_grass", "stony_ground"]
# name: [local hour, cloud cover, rain, camera yaw (radians), pitch (degrees), distance]
const SHOTS := {
	"noon": [12.0, 0.1, 0.0, 0.6, 50.0, 26.0],
	"dusk": [19.5, 0.3, 0.0, 0.6, 50.0, 26.0],
	"night": [23.0, 0.1, 0.0, 0.6, 50.0, 26.0],
	"rain": [15.0, 0.95, 0.8, 0.6, 50.0, 26.0],
	"wide": [12.0, 0.1, 0.0, 0.35, 48.0, 62.0],
	"close": [10.0, 0.1, 0.0, 0.9, 58.0, 11.0],
}


func _initialize() -> void:
	create_timer(WATCHDOG_SECONDS).timeout.connect(_give_up)
	_run.call_deferred()


func _give_up() -> void:
	push_error("land_view_capture: gave up after %d s" % WATCHDOG_SECONDS)
	quit(1)


func _arg(name: String) -> String:
	for arg in OS.get_cmdline_user_args():
		if arg.begins_with("--%s=" % name):
			return arg.substr(name.length() + 3)
	return ""


func _run() -> void:
	var os_name := OS.get_name()
	var why := refusal(OS.get_cmdline_user_args(), DisplayServer.get_name(), os_name,
		OS.get_environment("USERPROFILE" if os_name == "Windows" else "HOME"), OS.get_user_data_dir())
	if why != "":
		push_error("land_view_capture: " + why)
		quit(2)
		return
	var out := _arg("out")
	var fault := _arg("fault")
	if out == "" or not (fault in ["", "card1px"]):
		push_error("land_view_capture: want --out=<dir> and at most --fault=card1px")
		quit(2)
		return
	DirAccess.make_dir_recursive_absolute(out)
	var layout := WorldService.new().town_map(LandData.LAND)
	var frames := _card_frames()
	if frames.is_empty():
		push_error("land_view_capture: the card art did not load; import the project first")
		quit(1)
		return
	var shots := {}
	for shot_name in SHOTS.keys():
		shots[shot_name] = await _shot(str(shot_name), SHOTS[shot_name], layout, frames, out, fault)
		if (shots[shot_name] as Dictionary).is_empty():
			quit(1)
			return
	var driver := OS.get_video_adapter_driver_info()
	print(RESULT_PREFIX + JSON.stringify({
		"engine": str(Engine.get_version_info().get("string", "")),
		"renderer": "%s/%s" % [RenderingServer.get_current_rendering_driver_name(), RenderingServer.get_current_rendering_method()],
		"gpu": "%s (%s)" % [RenderingServer.get_video_adapter_name(), RenderingServer.get_video_adapter_vendor()],
		"driver": " ".join(driver) if not driver.is_empty() else RenderingServer.get_video_adapter_api_version(),
		"fault": fault,
		"shots": shots,
	}))
	quit(0)


# Why it must not run, or "". The save files stay shut with --no-save (AppState
# also starts without them for this script), and a scratch user folder keeps
# Godot's own files out of the real one. The headless renderer draws nothing.
# Static, so tests/land_view_capture_test.gd can check every refusal.
static func refusal(user_args: PackedStringArray, display: String, os_name: String, home: String, data_dir: String) -> String:
	if not user_args.has(NO_SAVE_ARG):
		return "refusing to run without %s" % NO_SAVE_ARG
	home = home.replace("\\", "/").trim_suffix("/")
	var data := data_dir.replace("\\", "/")
	var real := home + str({"Windows": "/AppData/Roaming/", "macOS": "/Library/Application Support/"}.get(os_name, "/.local/share/"))
	if home == "" or data.to_lower().begins_with(real.to_lower()):
		return "refusing to run in the real user folder (%s): give it a scratch APPDATA" % data
	if display == "headless":
		return "needs a real renderer: the headless one draws nothing"
	return ""


func _card_frames() -> Dictionary:
	var manifest: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(PACK + "manifest.json"))
	var sprites: Dictionary = (manifest["visual"] as Dictionary)["sprites"]
	var frames := {}
	for state in CARD_STATES:
		var texture := load(PACK + str(sprites[state])) as Texture2D
		if texture == null:
			return {}
		frames[state] = {"frames": [texture], "pivots": [Vector2(-1.0, -1.0)], "seconds": 0.5, "ping_pong": false}
	return frames


# In the yard, an hour after it walked there from home, free and awake.
func _profile(now: int) -> Dictionary:
	var known := {}
	for id in FOUND:
		known[id] = {"stage": "found"}
	for id in SIGNS:
		known[id] = {"stage": "sign"}
	var journal := [
		{"t": now - 7200, "place_id": "home", "intent": "rest", "activity_id": "act_rest", "activity_label": "resting"},
		{"t": now - 3600, "place_id": "yard", "intent": "reflect", "activity_id": "act_reflect", "activity_label": "thinking"},
	]
	return {"personality_seed": 21, "mind": {"location": "yard", "busy_until": 0, "known_places": known, "journal": journal}}


func _shot(shot_name: String, spec: Array, layout: Dictionary, frames: Dictionary, out: String, fault: String) -> Dictionary:
	var view = LandView.new()
	view.live = false
	view.size = Vector2(SIZE)
	root.add_child(view)
	view.set_card_frames(frames)
	var now := DAY + int(float(spec[0]) * 3600.0)
	var snapshot: Dictionary = LandView.snapshot_from(_profile(now), LandData.LAND, layout, true, now, 0, "Pip")
	# The weather is the shot's, not the world rules': the goldens judge the view.
	snapshot["weather"] = {"cover": spec[1], "rain": spec[2]}
	view.set_snapshot(snapshot)
	view.set_camera(float(spec[3]), float(spec[4]), float(spec[5]))
	for _i in TICKS:
		view.tick(TICK_SECONDS)
	# The rain's drops are random and move with real frame time, so a shot keeps
	# the rainy sky, leaves the drops out and records whether rain was falling.
	var raining: bool = view.rain_emitting()
	var rain := view.get("_rain") as Node3D
	if rain == null:
		push_error("land_view_capture: the view has no _rain node to leave out")
		root.remove_child(view)
		view.free()
		return {}
	rain.visible = false
	var card: Node3D = view.card_node()
	var camera: Camera3D = view.viewport().get_camera_3d()
	var feet := camera.unproject_position(card.global_position)
	if fault == "card1px":
		var depth := -(camera.global_transform.affine_inverse() * card.global_position).z
		card.global_position += camera.project_position(feet + Vector2(1.0, 0.0), depth) - camera.project_position(feet, depth)
	view.viewport().render_target_update_mode = SubViewport.UPDATE_ONCE
	await process_frame
	await RenderingServer.frame_post_draw
	view.viewport().get_texture().get_image().save_png(out.path_join(shot_name + ".png"))
	root.remove_child(view)
	view.free()
	return {"file": shot_name + ".png", "card_feet": [snappedf(feet.x, 0.01), snappedf(feet.y, 0.01)], "raining": raining}
