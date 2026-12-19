extends Node

# Row 0a: the land view capture (tools/land_view/capture.gd) refuses to run
# without --no-save, in the real user folder, or headless, and the app starts
# without its saves for it. Headless, so this checks only the refusals;
# tools/land_view_goldens.py checks the pixels.

const Capture = preload("res://tools/land_view/capture.gd")

const ARGS := ["--no-save", "--out=shots"]
const SCRATCH := "C:/Users/pip/AppData/Local/Temp/land_view_appdata_x/Godot/app_userdata/Buddy Runtime"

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
	_case("needs_no_save", func(): return _expect(["--out=shots"], "Windows", "Windows", "C:\\Users\\pip", SCRATCH, "without --no-save"))
	_case("refuses_the_real_appdata", func(): return _expect(ARGS, "Windows", "Windows", "C:\\Users\\pip",
		"C:/Users/pip/AppData/Roaming/Godot/app_userdata/Buddy Runtime", "real user folder"))
	_case("refuses_it_in_any_case_or_slashes", func(): return _expect(ARGS, "Windows", "Windows", "c:/users/PIP/",
		"C:\\USERS\\pip\\APPDATA\\ROAMING\\Godot\\app_userdata\\Buddy Runtime", "real user folder"))
	_case("refuses_the_real_linux_folder", func(): return _expect(ARGS, "X11", "Linux", "/home/pip",
		"/home/pip/.local/share/godot/app_userdata/Buddy Runtime", "real user folder"))
	_case("refuses_the_real_macos_folder", func(): return _expect(ARGS, "macOS", "macOS", "/Users/pip",
		"/Users/pip/Library/Application Support/Godot/app_userdata/Buddy Runtime", "real user folder"))
	_case("refuses_with_no_home_to_compare", func(): return _expect(ARGS, "X11", "Linux", "",
		"/tmp/land_view_appdata_x/godot/app_userdata/Buddy Runtime", "real user folder"))
	_case("refuses_headless", func(): return _expect(ARGS, "headless", "Windows", "C:\\Users\\pip", SCRATCH, "real renderer"))
	_case("runs_in_a_scratch_appdata", func(): return _expect(ARGS, "Windows", "Windows", "C:\\Users\\pip", SCRATCH, ""))
	_case("runs_in_a_scratch_linux_folder", func(): return _expect(ARGS, "X11", "Linux", "/home/pip",
		"/tmp/land_view_appdata_x/godot/app_userdata/Buddy Runtime", ""))
	_case("the_app_starts_without_saves_for_it", func(): return _test_the_app_starts_without_saves())


func _case(name: String, body: Callable) -> void:
	_ran += 1
	var err: Variant = body.call()
	if err != null and typeof(err) == TYPE_STRING and err != "":
		_failed += 1
		push_error("land_view_capture_test[%s]: %s" % [name, err])
	else:
		print("land_view_capture_test[%s]: ok" % name)


# AppState starts before any script runs, so it must not open the saves for the
# capture even when --no-save is missing, as for the two simulation scenes.
func _test_the_app_starts_without_saves() -> Variant:
	var rows := [
		[["-s", "res://tools/land_view/capture.gd"], [], true],
		[["--path", "x", "-s", "C:\\work\\apps\\runtime-godot\\tools\\land_view\\capture.gd"], [], true],
		[["--path", "x", "res://tests/LifeSimTest.tscn"], [], true],
		[["--path", "x"], ["--no-save"], true],
		[["-s", "res://x.gd"], [], false],
		[["-s", "res://tools/land_view/capture.gd.bak"], [], false],
		[["--path", "x"], [], false],
	]
	for row in rows:
		if AppState._starts_without_saves_args(PackedStringArray(row[0]), PackedStringArray(row[1])) != row[2]:
			return "%s with user args %s: expected %s" % [row[0], row[1], row[2]]
	return null


# null when the refusal says `want` ("" means it must run), else what went wrong.
func _expect(args: Array, display: String, os_name: String, home: String, data_dir: String, want: String) -> Variant:
	var got: String = Capture.refusal(PackedStringArray(args), display, os_name, home, data_dir)
	if want == "" and got != "":
		return "expected it to run, got %s" % got
	if want != "" and not got.contains(want):
		return "expected a refusal naming %s, got %s" % [want, got if got != "" else "no refusal"]
	return null
