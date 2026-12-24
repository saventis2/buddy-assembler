extends Node

# Live drawing must give each pose the face its pack art was drawn with, and keep drawing
# when an outfit's face has no such expression, without taking any other failure for that.
# A stand-in renderer records what each frame asked for, so no game data is needed.

const PACK_MANIFEST := "res://content/core_pack/manifest.json"
const POSE_META := "res://content/core_pack/character/meta/%s.json"
const WORK := "user://live_face_test"
# The stand-in refuses to give this face an expression, as a face without one would.
const FACE_WITHOUT_EXPRESSIONS := 29999
const RENDERER := """import base64, json, os, sys
args = sys.argv[1:]
def after(flag):
    return args[args.index(flag) + 1]
if "--face-expression" in args:
    if after("--face-id") == "29999":
        print("error: face 29999 has no such expression")
        sys.exit(@REFUSED@)
    # A failure with nothing to do with the face: the test leaves how many tries fail.
    busy = os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "busy")
    if after("--output-png").endswith("happy_1.png") and os.path.exists(busy):
        left = int(open(busy).read()) - 1
        if left:
            open(busy, "w").write(str(left))
        else:
            os.remove(busy)
        sys.exit("error: the disk was busy")
open(after("--output-png"), "wb").write(base64.b64decode("@PNG@"))
json.dump({"argv": args}, open(after("--output-json"), "w"))
"""


class StubbedOverlay extends "res://scripts/buddy_overlay.gd":
    var renderer := ""

    func _assembler_script_path() -> String:
        return renderer

    # Keeps the frames out of the app's own cache.
    func _assembled_cache_dir_for_key(cache_key: String) -> String:
        return ProjectSettings.globalize_path("user://live_face_test/%s" % cache_key.substr(0, 16))


var _failures: Array[String] = []


func _ready() -> void:
    var overlay := _stubbed_overlay()
    if overlay != null:
        await _check_each_frame_asks_for_the_packs_face(overlay)
        await _check_a_new_map_draws_again(overlay)
        await _check_another_failure_keeps_the_face(overlay)
        await _check_a_face_without_them_still_draws(overlay)
        _check_only_plain_names_are_asked_for(overlay)
        overlay._drain_assembler_thread()
        overlay.free()
    _remove(WORK)
    if _failures.is_empty():
        print("live_face_test: PASS (5 cases)")
        get_tree().quit(0)
        return
    for failure in _failures:
        push_error("live_face_test: %s" % failure)
    get_tree().quit(1)


func _stubbed_overlay() -> StubbedOverlay:
    var work := ProjectSettings.globalize_path(WORK)
    _remove(WORK)
    if DirAccess.make_dir_recursive_absolute(work) != OK:
        _failures.append("could not make the work folder")
        return null
    var overlay := StubbedOverlay.new()
    # The stand-in refuses with the real renderer's code, so the two can't drift apart.
    var real := FileAccess.get_file_as_string(ProjectSettings.globalize_path(overlay.ASSEMBLER_SCRIPT_REL_PATH))
    var code := RegEx.create_from_string("(?m)^FACE_REFUSED_EXIT = (\\d+)").search(real)
    if code == null:
        _failures.append("the renderer has no FACE_REFUSED_EXIT")
        overlay.free()
        return null
    var png := Image.create_empty(1, 1, false, Image.FORMAT_RGBA8).save_png_to_buffer()
    var file := FileAccess.open(WORK + "/renderer.py", FileAccess.WRITE)
    file.store_string(RENDERER.replace("@PNG@", Marshalls.raw_to_base64(png)).replace("@REFUSED@", code.get_string(1)))
    file.close()
    overlay.renderer = work.path_join("renderer.py")
    overlay._wz_icon_root = work  # the stand-in reads nothing from it
    overlay._load_visual_assets("core_pack", JSON.parse_string(FileAccess.get_file_as_string(PACK_MANIFEST)))
    return overlay


# Asks for a live redraw as the app does, waits for the renderer's thread, and returns
# the drawn frames' manifest.
func _redraw(overlay: StubbedOverlay) -> Dictionary:
    overlay._refresh_assembled_state_overrides("test")
    var deadline := Time.get_ticks_msec() + 60000
    # A failed draw starts again at once, so wait until no thread is left.
    while overlay._assembler_thread != null:
        if Time.get_ticks_msec() > deadline:
            _failures.append("live drawing did not finish: %s" % overlay._assembler_last_error)
            return {}
        await get_tree().process_frame
        overlay._poll_assembler_thread()
    var manifest: Dictionary = overlay._assembler_cache_manifest.get(overlay._assembler_active_key, {})
    if manifest.size() != overlay.ASSEMBLER_STATE_ACTION_MAP.size():
        _failures.append("live drawing was lost: %s" % overlay._assembler_last_error)
    return manifest


# The face the pack's art has for a pose, as live drawing should ask for it:
# [expression, frame], or [] for the default look.
func _pack_face(state_id: String) -> Array:
    var meta: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(POSE_META % state_id))
    for row in meta.action_resolution:
        if row.asset_kind == "face" and row.selected_action != "default":
            return [row.selected_action, int(row.selected_frame)]
    return []


# The face each frame of a pose asked for: [expression, frame], or [] for the default.
func _asked(manifest: Dictionary, state_id: String) -> Array:
    var faces: Array = []
    for frame in manifest.get(state_id, {}).get("frames", []):
        var argv: Array = JSON.parse_string(FileAccess.get_file_as_string(frame.json)).argv
        var at := argv.find("--face-expression")
        faces.append([] if at < 0 else [argv[at + 1], int(argv[argv.find("--face-frame") + 1])])
    return faces


func _check_each_frame_asks_for_the_packs_face(overlay: StubbedOverlay) -> void:
    var manifest: Dictionary = await _redraw(overlay)
    for state_id in overlay.ASSEMBLER_STATE_ACTION_MAP:
        var expected := _pack_face(state_id)
        var asked := _asked(manifest, state_id)
        if asked.is_empty() or asked.any(func(face: Array) -> bool: return face != expected):
            _failures.append("%s: its frames asked for %s, and the pack's art has %s" % [state_id, asked, expected])


func _check_a_new_map_draws_again(overlay: StubbedOverlay) -> void:
    var pack_map: Dictionary = overlay._state_emote_map.duplicate()
    overlay._state_emote_map["happy"] = "angry"
    var manifest: Dictionary = await _redraw(overlay)
    var asked := _asked(manifest, "happy")
    if asked.is_empty() or asked.any(func(face: Array) -> bool: return face != ["angry", 0]):
        _failures.append("a changed face map kept the old drawing: %s" % [asked])
    overlay._state_emote_map = pack_map


func _check_another_failure_keeps_the_face(overlay: StubbedOverlay) -> void:
    overlay._state_emote_map["happy"] = "hum"
    var busy := FileAccess.open(WORK + "/busy", FileAccess.WRITE)
    busy.store_string("2")  # one try with python, and one with py where there is one
    busy.close()
    var asked := _asked(await _redraw(overlay), "happy")
    if FileAccess.file_exists(WORK + "/busy"):
        _failures.append("the failure was never met")
    if asked.is_empty() or asked.any(func(face: Array) -> bool: return face != ["hum", 0]):
        _failures.append("after a passing failure, happy asked for %s" % [asked])
    overlay._state_emote_map["happy"] = "happy"


func _check_a_face_without_them_still_draws(overlay: StubbedOverlay) -> void:
    overlay._assembler_default_parts["face_id"] = FACE_WITHOUT_EXPRESSIONS
    var manifest: Dictionary = await _redraw(overlay)
    for state_id in overlay.ASSEMBLER_STATE_ACTION_MAP:
        var asked := _asked(manifest, state_id)
        if asked.is_empty() or asked.any(func(face: Array) -> bool: return not face.is_empty()):
            _failures.append("%s: not drawn with the default look: %s" % [state_id, asked])


# A pack's face name goes onto a command line: a shell reads it on Linux and macOS, and
# one too long stops the renderer starting.
func _check_only_plain_names_are_asked_for(overlay: StubbedOverlay) -> void:
    for bad in ["smile$(echo pwned)", "a".repeat(65)]:
        overlay._face_emote_manifest["happy"] = bad
        var faces: Dictionary = overlay._assembler_faces()
        if faces.has("happy") or not faces.has("sleep"):
            _failures.append("a face name that isn't a short plain word was asked for: %s" % str(faces).left(200))


func _remove(path: String) -> void:
    var dir := DirAccess.open(path)
    if dir == null:
        return
    for folder in dir.get_directories():
        _remove(path.path_join(folder))
    for file_name in dir.get_files():
        dir.remove(file_name)
    DirAccess.remove_absolute(ProjectSettings.globalize_path(path))
