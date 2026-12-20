extends Node

# Row 0a: the land view capture (tools/land_view/capture.gd) refuses to run
# without --no-save, outside the scratch folder land_view_goldens.py marks, or
# headless, and draws its shots only inside that folder; the app starts without
# its saves for it; it draws only card art imported from the committed files,
# and only when the view asks to be drawn. Headless, so this checks those rules;
# tools/land_view_goldens.py checks the pixels.

const Capture = preload("res://tools/land_view/capture.gd")
# Any other script run as the main loop: it has no STARTS_WITHOUT_SAVES.
const NotCapture = preload("res://scripts/land_view.gd")

const ARGS := ["--no-save"]
const TMP := "C:/Users/pip/AppData/Local/Temp/land_view_appdata_x"
const USER_DIR := TMP + "/Godot/app_userdata/Buddy Runtime"

var _failed := 0
var _ran := 0


func _ready() -> void:
	_run_all()
	if _failed == 0:
		print("land_view_capture_test: PASS (%d cases)" % _ran)
		get_tree().quit(0)
	else:
		push_error("land_view_capture_test: FAIL (%d/%d failed)" % [_failed, _ran])
		get_tree().quit(1)


func _run_all() -> void:
	_case("needs_no_save", func(): return _expect([], "Windows", TMP, true, USER_DIR, "without --no-save"))
	# An empty scratch folder would hold every Linux path ("/" + anything).
	_case("needs_a_scratch_folder", func(): return _expect(ARGS, "X11", "", true, "/tmp/lv/godot/app_userdata/Buddy Runtime",
		"without the scratch folder"))
	_case("needs_the_scratch_marker", func(): return _expect(ARGS, "Windows", TMP, false, USER_DIR, "without the scratch folder"))
	_case("refuses_a_user_folder_outside_it", func(): return _expect(ARGS, "Windows", TMP, true,
		"C:/Users/pip/AppData/Roaming/Godot/app_userdata/Buddy Runtime", "outside the scratch folder"))
	_case("refuses_a_folder_that_only_starts_alike", func(): return _expect(ARGS, "X11", "/tmp/lv", true,
		"/tmp/lv2/godot/app_userdata/Buddy Runtime", "outside the scratch folder"))
	_case("refuses_headless", func(): return _expect(ARGS, "headless", TMP, true, USER_DIR, "real renderer"))
	_case("runs_in_the_scratch_folder", func(): return _expect(ARGS, "Windows", TMP, true, USER_DIR, ""))
	_case("runs_with_it_in_any_case_or_slashes", func(): return _expect(ARGS, "Windows", "c:\\users\\PIP\\AppData\\Local\\Temp\\land_view_appdata_x\\", true,
		USER_DIR, ""))
	_case("refuses_a_linux_folder_of_another_case", func(): return _expect(ARGS, "X11", "/tmp/LV", true,
		"/tmp/lv/godot/app_userdata/Buddy Runtime", "outside the scratch folder"))
	_case("refuses_a_way_out_of_it", func(): return _expect(ARGS, "X11", "/tmp/lv", true,
		"/tmp/lv/../home/pip/.local/share/godot/app_userdata/Buddy Runtime", "outside the scratch folder"))
	_case("runs_in_a_linux_scratch_folder", func(): return _expect(ARGS, "X11", "/tmp/lv", true, "/tmp/lv/godot/app_userdata/Buddy Runtime", ""))
	_case("refuses_shots_outside_it", func(): return _expect(ARGS + ["--out=C:/Users/pip/AppData/Roaming/Godot/app_userdata/Buddy Runtime/shots"],
		"Windows", TMP, true, USER_DIR, "refusing to draw outside the scratch folder"))
	_case("refuses_a_way_out_for_its_shots", func(): return _expect(ARGS + ["--out=/tmp/lv/../home/pip/shots"], "X11", "/tmp/lv", true,
		"/tmp/lv/godot/app_userdata/Buddy Runtime", "refusing to draw outside the scratch folder"))
	_case("the_app_starts_without_saves_for_it", func(): return _test_the_app_starts_without_saves())
	_case("a_direct_launch_keeps_the_saves_shut", func(): return _test_a_direct_launch_keeps_the_saves_shut())
	_case("it_draws_only_the_committed_art", func(): return _test_it_draws_only_the_committed_art())
	_case("it_draws_only_when_the_view_asks", func(): return _test_it_draws_only_when_the_view_asks())


func _case(name: String, body: Callable) -> void:
	_ran += 1
	var err: Variant = body.call()
	if err != null and typeof(err) == TYPE_STRING and err != "":
		_failed += 1
		push_error("land_view_capture_test[%s]: %s" % [name, err])
	else:
		print("land_view_capture_test[%s]: ok" % name)


# AppState starts before any script runs, so it must not open the saves for the
# capture even when --no-save is missing, however its path is spelled.
func _test_the_app_starts_without_saves() -> Variant:
	var rows := [
		[["-s", "res://tools/LAND_VIEW/Capture.gd"], [], Capture, true],
		[[], [], Capture, true],
		[["--path", "x", "res://tests/LifeSimTest.tscn"], [], null, true],
		[["--path", "x"], ["--no-save"], null, true],
		[["-s", "res://scripts/land_view.gd"], [], NotCapture, false],
		[["--path", "x"], [], null, false],
	]
	for row in rows:
		if AppState._starts_without_saves_args(PackedStringArray(row[0]), PackedStringArray(row[1]), row[2]) != row[3]:
			return "%s with user args %s and main script %s: expected %s" % [row[0], row[1], row[2], row[3]]
	return null


# The rows above hand the check a script; this launches the capture as Godot
# would, without --no-save, and shows the app kept its saves shut: the broken
# settings.json it would set aside on loading stays as it was.
func _test_a_direct_launch_keeps_the_saves_shut() -> Variant:
	var home := DirAccess.create_temp("land_view_launch")
	if home == null:
		return "cannot make a scratch folder"
	var root := home.get_current_dir()
	var user_dir := root.path_join("Godot/app_userdata/Buddy Runtime" if OS.get_name() == "Windows" else "godot/app_userdata/Buddy Runtime")
	DirAccess.make_dir_recursive_absolute(user_dir)
	var settings := FileAccess.open(user_dir.path_join("settings.json"), FileAccess.WRITE)
	settings.store_string("{not json")
	settings.close()
	var keys := ["APPDATA", "LOCALAPPDATA", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"]
	var before := {}
	for key in keys:
		before[key] = OS.get_environment(key) if OS.has_environment(key) else null
		OS.set_environment(key, root)
	var output := []
	var code := OS.execute(OS.get_executable_path(), ["--headless", "--path", ProjectSettings.globalize_path("res://"), "-s", "res://tools/land_view/capture.gd"], output, true)
	for key in keys:
		if before[key] == null:
			OS.unset_environment(key)
		else:
			OS.set_environment(key, before[key])
	var said := "\n".join(PackedStringArray(output))
	if not DirAccess.dir_exists_absolute(user_dir.path_join("logs")):
		return "the launch used another user folder than %s: %s" % [user_dir, said.right(400)]
	if FileAccess.get_file_as_string(user_dir.path_join("settings.json")) != "{not json" or FileAccess.file_exists(user_dir.path_join("profile.json")):
		return "the launch opened the saves: %s" % said.right(400)
	if code == 0 or not said.contains("refusing to run without --no-save"):
		return "the launch did not refuse (exit %d): %s" % [code, said.right(400)]
	return null


# A failed or stale import must not draw old art: the imported pixels must be
# the committed file's, after the importer's fix_alpha_border.
func _test_it_draws_only_the_committed_art() -> Variant:
	var source := Image.create(4, 4, false, Image.FORMAT_RGBA8)
	source.fill(Color(0.8, 0.5, 0.2, 1.0))
	source.set_pixel(0, 0, Color(0.1, 0.9, 0.1, 0.0))
	var imported := source.duplicate() as Image
	imported.fix_alpha_edges()
	if not Capture.imported_as_committed(imported, source):
		return "the importer's own result was refused"
	var stale := imported.duplicate() as Image
	stale.set_pixel(2, 2, Color(0.8, 0.5, 0.3, 1.0))
	if Capture.imported_as_committed(stale, source):
		return "an import with one pixel changed passed"
	if Capture.imported_as_committed(Image.create(4, 5, false, Image.FORMAT_RGBA8), source):
		return "an import of another size passed"
	if Capture.imported_as_committed(null, source) or Capture.imported_as_committed(imported, null):
		return "a missing image passed"
	return null


# null when the refusal says `want` ("" means it must run), else what went wrong.
# The capture draws a shot only when the view asks to be drawn, which only its
# own tick does in the app: a view that stopped asking must fail the capture.
func _test_it_draws_only_when_the_view_asks() -> Variant:
	var view = Capture.LandView.new()
	view.live = false
	view.size = Vector2(64, 40)
	add_child(view)
	view.set_snapshot(Capture.LandView.snapshot_from({}, {}, {}, true, Capture.DAY, 0, ""))
	var asked: bool = Capture.ticked_into_a_redraw(view, Capture.TICKS, Capture.TICK_SECONDS)
	var unticked: bool = Capture.ticked_into_a_redraw(view, 0, Capture.TICK_SECONDS)
	remove_child(view)
	view.free()
	if not asked:
		return "the view did not ask to be drawn in %d ticks" % Capture.TICKS
	if unticked:
		return "a view that was not ticked passed for one that asked to be drawn"
	return null


func _expect(args: Array, display: String, scratch: String, marked: bool, data_dir: String, want: String) -> Variant:
	var full := args.duplicate()
	# The shots' folder land_view_goldens.py gives: a new one in the scratch folder.
	if not args.any(func(arg): return str(arg).begins_with("--out=")):
		full.append("--out=" + scratch.trim_suffix("\\").trim_suffix("/") + "/shots")
	var got: String = Capture.refusal(PackedStringArray(full), display, scratch, marked, data_dir, display == "Windows")
	if want == "" and got != "":
		return "expected it to run, got %s" % got
	if want != "" and not got.contains(want):
		return "expected a refusal naming %s, got %s" % [want, got if got != "" else "no refusal"]
	return null
