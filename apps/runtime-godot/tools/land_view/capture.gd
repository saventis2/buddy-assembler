extends SceneTree

# Renders the shipped land view from a made-up buddy to PNG files: the land
# view's golden images (README, "Land view goldens"). Run it only through
# tools/land_view_goldens.py, which holds the machine lock, checks the engine,
# imports the project and gives Godot --no-save and a scratch user folder it
# marks. Godot writes its log to the user folder before any script runs, so
# this script's own refusals (see refusal()) are the second line, not the first.
#
# Nothing in a shot can vary between runs: the profile, the clock, the time zone,
# the weather, the camera, the card's art and the ticks are fixed, the view seeds
# its own randomness, and the rain's random drops are left out. So one commit on
# one GPU, driver and engine renders the same pixels, and a difference is a
# change to the view. --fault=card1px moves the card one screen pixel to the
# right before each render: the drift the golden compare must catch.

# AppState's _ready runs before this script and reads this on the main loop's
# script: it starts without the saves, however the script's path is spelled.
const STARTS_WITHOUT_SAVES := true

const LandView = preload("res://scripts/land_view.gd")
const LandData = preload("res://scripts/services/land_data.gd")
const WorldService = preload("res://scripts/services/world_service.gd")

const NO_SAVE_ARG := "--no-save"
# land_view_goldens.py puts this file in the scratch folder it passes as --scratch.
const SCRATCH_MARKER := "land_view_scratch"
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
	return _value(OS.get_cmdline_user_args(), name)


static func _value(user_args: PackedStringArray, name: String) -> String:
	for arg in user_args:
		if arg.begins_with("--%s=" % name):
			return arg.substr(name.length() + 3)
	return ""


func _run() -> void:
	var scratch := _arg("scratch")
	var marked := scratch != "" and FileAccess.file_exists(scratch.path_join(SCRATCH_MARKER))
	var why := refusal(OS.get_cmdline_user_args(), DisplayServer.get_name(), scratch, marked, OS.get_user_data_dir(), OS.get_name() in ["Windows", "macOS"])
	if why != "":
		push_error("land_view_capture: " + why)
		quit(2)
		return
	var out := _arg("out")
	var fault := _arg("fault")
	if not (fault in ["", "card1px"]):
		push_error("land_view_capture: want at most --fault=card1px")
		quit(2)
		return
	# A new folder: no file or link already in it can send a shot elsewhere.
	if DirAccess.make_dir_absolute(out) != OK:
		push_error("land_view_capture: --out must be a new folder: " + out)
		quit(2)
		return
	# The window is a real one on the desktop: no mouse may turn the camera.
	root.gui_disable_input = true
	var layout := WorldService.new().town_map(LandData.LAND)
	var frames := _card_frames()
	if frames.is_empty():
		push_error("land_view_capture: the card art is not imported from the committed files; import the project again")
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
# also starts without them for this script), and Godot's own files stay in the
# scratch folder land_view_goldens.py made and marked: the user folder and the
# shots' folder must be inside it, wherever the real one is. The headless
# renderer draws nothing.
# Static, so tests/land_view_capture_test.gd can check every refusal.
static func refusal(user_args: PackedStringArray, display: String, scratch: String, marked: bool, data_dir: String, fold_case: bool) -> String:
	if not user_args.has(NO_SAVE_ARG):
		return "refusing to run without %s" % NO_SAVE_ARG
	var root_dir := _plain_path(scratch, fold_case)
	if root_dir == "" or not marked:
		return "refusing to run without the scratch folder land_view_goldens.py makes (--scratch=<folder> holding %s)" % SCRATCH_MARKER
	var user_dir := _plain_path(data_dir, fold_case)
	if ".." in root_dir.split("/") or ".." in user_dir.split("/") or not (user_dir + "/").begins_with(root_dir + "/"):
		return "refusing to run with the user folder (%s) outside the scratch folder (%s)" % [data_dir, scratch]
	var out_dir := _plain_path(_value(user_args, "out"), fold_case)
	if ".." in out_dir.split("/") or not out_dir.begins_with(root_dir + "/"):
		return "refusing to draw outside the scratch folder (%s): --out=<a new folder in it>" % scratch
	if display == "headless":
		return "needs a real renderer: the headless one draws nothing"
	return ""


func _card_frames() -> Dictionary:
	var manifest: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(PACK + "manifest.json"))
	var sprites: Dictionary = (manifest["visual"] as Dictionary)["sprites"]
	var frames := {}
	for state in CARD_STATES:
		var path := PACK + str(sprites[state])
		var texture := load(path) as Texture2D
		if texture == null or not imported_as_committed(texture.get_image(), Image.load_from_file(ProjectSettings.globalize_path(path))):
			return {}
		frames[state] = {"frames": [texture], "pivots": [Vector2(-1.0, -1.0)], "seconds": 0.5, "ping_pong": false}
	return frames


# Whether an imported image is the committed PNG, after the importer's own steps
# for the card art (lossless, fix_alpha_border on): a failed or stale import
# would otherwise draw old art. Static, so the headless test can check it.
# Case is folded only where the file system ignores it (Windows, macOS).
static func _plain_path(path: String, fold_case: bool) -> String:
	var plain := path.replace("\\", "/").trim_suffix("/")
	return plain.to_lower() if fold_case else plain


static func imported_as_committed(imported: Image, source: Image) -> bool:
	if imported == null or source == null:
		return false
	var want := source.duplicate() as Image
	want.convert(Image.FORMAT_RGBA8)
	want.fix_alpha_edges()
	var got := imported.duplicate() as Image
	got.convert(Image.FORMAT_RGBA8)
	return got.get_size() == want.get_size() and got.get_data() == want.get_data()


# In the yard, an hour after it walked there from home, free and awake.
# Ticks the view as the app does and says whether it asked to be drawn, which
# only its own tick does. A shot is drawn only then: drawing the view regardless
# would pass one that had stopped drawing itself in the app.
static func ticked_into_a_redraw(view, ticks: int, seconds: float) -> bool:
	var viewport: SubViewport = view.viewport()
	viewport.render_target_update_mode = SubViewport.UPDATE_DISABLED
	for _i in ticks:
		view.tick(seconds)
	return viewport.render_target_update_mode == SubViewport.UPDATE_ONCE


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
	if not ticked_into_a_redraw(view, TICKS, TICK_SECONDS):
		push_error("land_view_capture: the view did not ask to be drawn in %d ticks" % TICKS)
		root.remove_child(view)
		view.free()
		return {}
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
		# Where it stands now, so land_view_goldens.py can see it moved 1 px.
		feet = camera.unproject_position(card.global_position)
	var aim := camera.global_transform
	await process_frame
	await RenderingServer.frame_post_draw
	var still := camera.global_transform.is_equal_approx(aim)
	if still:
		view.viewport().get_texture().get_image().save_png(out.path_join(shot_name + ".png"))
	root.remove_child(view)
	view.free()
	if not still:
		push_error("land_view_capture: the camera moved while %s was drawn" % shot_name)
		return {}
	return {"file": shot_name + ".png", "card_feet": [snappedf(feet.x, 0.01), snappedf(feet.y, 0.01)], "raining": raining}
