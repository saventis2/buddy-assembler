extends Node

# Plan 14 step 4: the 3D view of the land (LandView). What it builds from what
# the buddy knows, where the card stands and how it walks, the light for the
# hour and the weather, and the mist over what is not found yet. Headless, so
# nothing here looks at the drawn view; the render harness does that by eye.
#
# Expected noise: Godot 4.2's headless (dummy) renderer prints
# 'Parameter "m" is null' (mesh_get_surface_count) once for each primitive
# shape and each Label3D the view makes. It is the engine's, not a failure.

const LandView = preload("res://scripts/land_view.gd")
const LandData = preload("res://scripts/services/land_data.gd")
const WorldService = preload("res://scripts/services/world_service.gd")

const NOW := 1800000000
# Pacific/Auckland in summer, so the local clock is 13 hours ahead.
const BIAS := 780

var _failed := 0
var _ran := 0
var _layout := {}


func _ready() -> void:
	_layout = WorldService.new().town_map(LandData.LAND)
	_run_all()
	if _failed == 0:
		print("land_view_test: PASS (%d cases)" % _ran)
		get_tree().quit(0)
	else:
		push_error("land_view_test: FAIL (%d/%d failed)" % [_failed, _ran])
		get_tree().quit(1)


func _run_all() -> void:
	_case("snapshot_from_the_save", func(): return _test_snapshot_from())
	_case("routes_follow_known_paths", func(): return _test_routes())
	_case("walking_takes_time_and_arrives", func(): return _test_walking())
	_case("it_builds_what_it_knows", func(): return _test_builds())
	_case("the_card_stands_where_it_is", func(): return _test_card_stands())
	_case("the_card_stands_on_its_shadow", func(): return _test_card_on_its_shadow())
	_case("the_orbit_centres_on_the_body", func(): return _test_orbit_centres_on_body())
	_case("a_new_decision_is_walked", func(): return _test_new_decision())
	_case("indoors_the_roof_comes_off", func(): return _test_roof())
	_case("the_sky_follows_the_clock_and_weather", func(): return _test_sky())
	_case("a_found_place_clears_its_mist", func(): return _test_mist_clears())


func _case(name: String, body: Callable) -> void:
	_ran += 1
	var err: Variant = body.call()
	if err != null and typeof(err) == TYPE_STRING and err != "":
		_failed += 1
		push_error("land_view_test[%s]: %s" % [name, err])
	else:
		print("land_view_test[%s]: ok" % name)


# --- helpers -------------------------------------------------------------

func _known(found: Array, signs: Array = []) -> Dictionary:
	var out := {}
	for id in found:
		out[id] = {"stage": "found"}
	for id in signs:
		out[id] = {"stage": "sign"}
	return out


func _entry(t: int, place_id: String, intent: String, extra: Dictionary = {}) -> Dictionary:
	var entry := {"t": t, "place_id": place_id, "intent": intent, "activity_id": "act_%s" % intent,
		"activity_label": "doing %s" % intent}
	for key in extra.keys():
		entry[key] = extra[key]
	return entry


func _profile(found: Array, signs: Array, where: String, journal: Array, busy_until: int) -> Dictionary:
	return {"personality_seed": 21, "mind": {"location": where, "busy_until": busy_until,
		"known_places": _known(found, signs), "journal": journal}}


func _snap(profile: Dictionary, now: int = NOW, small: bool = true) -> Dictionary:
	return LandView.snapshot_from(profile, LandData.LAND, _layout, small, now, BIAS, "Pip")


func _point(id: String) -> Vector3:
	return LandView.place_point((_layout["positions"] as Dictionary)[id])


func _view(snapshot: Dictionary) -> Node:
	var view = LandView.new()
	view.live = false
	view.size = Vector2(320, 200)
	add_child(view)
	view.set_snapshot(snapshot)
	return view


func _drop(view: Node) -> void:
	remove_child(view)
	view.free()


func _flat(a: Vector3, b: Vector3) -> float:
	return Vector2(a.x - b.x, a.z - b.z).length()


func _tick(view: Node, seconds: float, step: float = 0.5) -> void:
	var left := seconds
	while left > 0.0:
		view.tick(minf(step, left))
		left -= step


const DAY3 := ["home", "yard", "wood_heap", "big_tree", "patch"]


# A frame as the renderer makes one: the body with 10 clear pixels round it and
# `below` more under it. A row too faint for the sprite's alpha cut lies 3 px
# under the feet and another 6 px over the head: the card is not drawn there,
# so it must neither stand on the one nor count the other in its height.
func _padded_frame(body: Vector2i, below: int) -> Texture2D:
	var image := Image.create_empty(body.x + 20, body.y + 20 + below, false, Image.FORMAT_RGBA8)
	image.fill_rect(Rect2i(Vector2i(10, 10), body), Color(0.9, 0.6, 0.3))
	var faint := Color(0.2, 0.2, 0.2, 0.3)
	image.fill_rect(Rect2i(10, 10 + body.y + 3, body.x, 1), faint)
	image.fill_rect(Rect2i(10, 4, body.x, 1), faint)
	return ImageTexture.create_from_image(image)


# A view with these frames, its card in the pose (idle, wander, sit, sleep or
# happy). It walks from the yard to the big tree, or back when reverse.
func _posed_view(pose: String, frames: Dictionary, reverse := false) -> Node:
	var intents := {"sleep": "rest", "happy": "explore"}
	var intent: String = intents.get(pose, "tend_home")
	var busy := NOW - 10 if pose == "idle" else NOW + 3600
	var start := "big_tree" if reverse else "yard"
	var journal := [_entry(NOW - 3600, start, intent)]
	var view := _view(_snap(_profile(DAY3, [], start, journal, busy)))
	view.set_card_frames(frames)
	if pose == "wander":
		var goal := "yard" if reverse else "big_tree"
		var walk := journal.duplicate(true)
		walk.append(_entry(NOW + 4, goal, "explore"))
		view.set_snapshot(_snap(_profile(DAY3, [], goal, walk, NOW + 900), NOW + 5))
	view.tick(0.5)
	return view


# How far, in metres, the frame's ground contact (the row under its feet, known
# from how the frame was made) and its pivot's x land from the card's origin,
# with the sprite where it really is in the card; "" when both are within half
# a pixel, the sprite is centred and upright, and the shadow is at the origin
# (it lies 0.02 m over it, clear of the ground).
func _feet_error(sprite: Sprite3D, contact: float, pivot: Vector2) -> String:
	if not sprite.centered or not sprite.transform.basis.is_equal_approx(Basis.IDENTITY):
		return "the sprite is not centred and upright in the card, so its offset no longer places the frame"
	var shadow := sprite.get_parent().get_node("Shadow") as Node3D
	if shadow.position.length() > 0.03:
		return "the shadow is %.3f m from the card's origin" % shadow.position.length()
	var texture := sprite.texture
	var w := float(texture.get_width())
	var h := float(texture.get_height())
	var px := sprite.pixel_size
	var feet := sprite.position.y + (sprite.offset.y + h * 0.5 - contact) * px
	var x := pivot.x if pivot.x >= 0.0 else w * 0.5
	if sprite.flip_h:
		x = w - x
	var across := absf((x - w * 0.5 + sprite.offset.x) * px) + Vector2(sprite.position.x, sprite.position.z).length()
	if absf(feet) > px * 0.5:
		return "its ground contact is %.3f m (%.1f px) above the card's origin" % [feet, feet / px]
	if across > px * 0.5:
		return "its pivot is %.3f m (%.1f px) across from the card's origin" % [across, across / px]
	return ""


# --- cases ---------------------------------------------------------------

func _test_snapshot_from() -> Variant:
	var journal := [
		_entry(NOW - 7200, "yard", "tend_home"),
		_entry(NOW - 3600, "big_tree", "explore", {"sign_of": "gate"}),
	]
	var profile := {"personality_seed": 21, "mind": {"location": "big_tree", "busy_until": NOW + 600,
		"known_places": {"yard": {"stage": "found"}, "gate": {"stage": "sign"}, "water": {"stage": "seen"},
			"patch": "not a record"},
		"journal": journal}}
	var snap := _snap(profile)
	var known: Dictionary = snap["known"]
	if known != {"yard": "found", "gate": "sign", "home": "found"}:
		return "known was %s" % str(known)
	if str(snap["where"]) != "big_tree" or int(snap["busy_until"]) != NOW + 600:
		return "where/busy_until: %s %s" % [snap["where"], snap["busy_until"]]
	var last: Dictionary = snap["last"]
	if int(last["t"]) != NOW - 3600 or str(last["place_id"]) != "big_tree" or str(last["intent"]) != "explore":
		return "last was %s" % str(last)
	if str(last["activity_id"]) != "act_explore" or str(last["label"]) != "doing explore":
		return "last activity was %s" % str(last)
	if str(last["edge"]) != "sign" or str(last["toward"]) != "gate":
		return "edge was %s toward %s" % [last["edge"], last["toward"]]
	if str(snap["came_from"]) != "yard":
		return "came_from was %s" % snap["came_from"]
	if str(snap["name"]) != "Pip" or not bool(snap["small"]) or str(snap["home"]) != "home":
		return "name/small/home: %s" % str(snap)
	if (snap["places"] as Array).size() != (LandData.LAND["places"] as Array).size():
		return "not every place came through: %d" % (snap["places"] as Array).size()
	if (snap["paths"] as Array).size() != (LandData.LAND["paths"] as Array).size():
		return "not every path came through"
	var weather: Dictionary = snap["weather"]
	if not ["clear", "cloudy", "rain"].has(str(weather["kind"])):
		return "weather was %s" % str(weather)
	var blocked := _snap({"mind": {"journal": [_entry(NOW, "home", "explore", {"blocked_at": "water"})]}})
	if str((blocked["last"] as Dictionary)["edge"]) != "blocked" or str((blocked["last"] as Dictionary)["toward"]) != "water":
		return "a blocked try was %s" % str(blocked["last"])
	# No mind at all: at home, nothing known but home.
	var bare := _snap({})
	if str(bare["where"]) != "home" or not (bare["last"] as Dictionary).is_empty() or bare["known"] != {"home": "found"}:
		return "a missing mind gave %s" % str(bare)
	if str(bare["came_from"]) != "" or int(bare["busy_until"]) != 0:
		return "a missing mind gave came_from/busy_until %s %s" % [bare["came_from"], bare["busy_until"]]
	# The old town: every place found.
	var town := _snap(profile, NOW, false)
	var town_known: Dictionary = town["known"]
	if town_known.size() != (town["places"] as Array).size():
		return "the town should have every place found, got %d" % town_known.size()
	for id in town_known.keys():
		if str(town_known[id]) != "found":
			return "town place %s was %s" % [id, town_known[id]]
	# The save is data: wrong types must not crash.
	var odd: Array = [
		{"mind": "nope"},
		{"mind": {"journal": "x", "known_places": 5, "location": 7, "busy_until": "9"}},
		{"mind": {"journal": [1, "a", null, {"t": "x"}], "known_places": {"yard": 3}}, "personality_seed": "abc"},
		{"mind": {"location": null, "busy_until": [1], "journal": [{"place_id": 4, "sign_of": 2}]}},
	]
	for profile_variant in odd:
		var made := _snap(profile_variant)
		if typeof(made.get("known", null)) != TYPE_DICTIONARY:
			return "a strange profile gave no known: %s" % str(profile_variant)
	var no_layout := LandView.snapshot_from({}, {}, {}, true, NOW, 0, "")
	if str(no_layout["name"]) != "Buddy" or not (no_layout["places"] as Array).is_empty():
		return "an empty land gave %s" % str(no_layout)
	return ""


func _test_routes() -> Variant:
	var paths: Array = (_layout["paths"] as Array)
	var open := {}
	for id in ["home", "yard", "patch", "long_grass", "water"]:
		open[id] = true
	var way: Array = LandView.route(paths, "home", "water", open)
	if way != ["home", "yard", "patch", "long_grass", "water"]:
		return "the way to the water was %s" % str(way)
	open.erase("long_grass")
	var blocked: Array = LandView.route(paths, "home", "water", open)
	if not blocked.is_empty():
		return "with the long grass unknown there should be no way, got %s" % str(blocked)
	var same: Array = LandView.route(paths, "yard", "yard", {})
	if same != ["yard"]:
		return "the same place should be [id], got %s" % str(same)
	var next_door: Array = LandView.route(paths, "home", "yard", {})
	if next_door != ["home", "yard"]:
		return "the way to a neighbour was %s" % str(next_door)
	return ""


func _test_walking() -> Variant:
	var a := Vector3(0, 0, 0)
	var b := Vector3(8, 0, 0)
	var c := Vector3(8, 0, 6)
	var points: Array = [a, b, c]
	var total := 14.0
	var speed := LandView.WALK_SPEED
	var at_start: Dictionary = LandView.walk_at(points, 100.0, 100.0)
	if (at_start["pos"] as Vector3).distance_to(a) > 0.001 or not bool(at_start["walking"]):
		return "at the start: %s" % str(at_start)
	var before: Dictionary = LandView.walk_at(points, 100.0, 90.0)
	if (before["pos"] as Vector3).distance_to(a) > 0.001:
		return "before the start it should wait at the first point: %s" % str(before)
	var half: Dictionary = LandView.walk_at(points, 100.0, 100.0 + total * 0.5 / speed)
	# Half of 14 m is 7 m: still on the first segment, heading +X.
	if (half["pos"] as Vector3).distance_to(Vector3(7, 0, 0)) > 0.001 or not bool(half["walking"]):
		return "halfway: %s" % str(half)
	if (half["dir"] as Vector3).distance_to(Vector3(1, 0, 0)) > 0.001:
		return "the first segment heads +X, got %s" % str(half["dir"])
	var turned: Dictionary = LandView.walk_at(points, 100.0, 100.0 + 11.0 / speed)
	if (turned["pos"] as Vector3).distance_to(Vector3(8, 0, 3)) > 0.001 or (turned["dir"] as Vector3).distance_to(Vector3(0, 0, 1)) > 0.001:
		return "after the corner: %s" % str(turned)
	var done: Dictionary = LandView.walk_at(points, 100.0, 100.0 + total / speed + 1.0)
	if (done["pos"] as Vector3).distance_to(c) > 0.001 or bool(done["walking"]) or (done["dir"] as Vector3).length() > 0.001:
		return "at the end: %s" % str(done)
	return ""


func _test_builds() -> Variant:
	var profile := _profile(DAY3, ["gate"], "home", [_entry(NOW - 3600, "home", "reflect")], NOW + 600)
	var view := _view(_snap(profile))
	for id in DAY3:
		if view.place_node(id) == null:
			_drop(view)
			return "no place node for %s" % id
	for id in ["gate", "water", "dark_trees"]:
		if view.place_node(id) != null:
			_drop(view)
			return "%s should be under mist, not built" % id
	# Paths only between found places: home-yard, yard-wood_heap, yard-big_tree, yard-patch.
	if view.path_count() != 4:
		var n: int = view.path_count()
		_drop(view)
		return "expected 4 paths, got %d" % n
	if view.label_count() != DAY3.size():
		var n: int = view.label_count()
		_drop(view)
		return "expected %d labels, got %d" % [DAY3.size(), n]
	var water: String = view.mist_blob_near(_point("water"))
	if water != "dense":
		_drop(view)
		return "mist near the water should be dense, got '%s'" % water
	var gate: String = view.mist_blob_near(_point("gate"))
	if gate != "thin":
		_drop(view)
		return "mist near the gate should be thin, got '%s'" % gate
	var yard: String = view.mist_blob_near(_point("yard"))
	if yard != "":
		_drop(view)
		return "there should be no mist at the yard, got '%s'" % yard
	var states: Dictionary = view.mist_states()
	if int(states.get("dense", 0)) <= 0 or int(states.get("thin", 0)) <= 0 or int(states.get("clear", 0)) != 0:
		_drop(view)
		return "mist states were %s" % str(states)
	_drop(view)
	var land_all := {}
	for place_variant in (LandData.LAND["places"] as Array):
		land_all[(place_variant as Dictionary)["id"]] = true
	var full_profile := _profile(land_all.keys(), [], "home", [], 0)
	var full := _view(_snap(full_profile))
	var full_meshes: int = full.mesh_count()
	var full_places := 0
	for id in land_all.keys():
		if full.place_node(id) != null:
			full_places += 1
	_drop(full)
	print("land_view_test: with the whole land found: %d meshes" % full_meshes)
	if full_places != land_all.size():
		return "with everything found %d of %d places were built" % [full_places, land_all.size()]
	if full_meshes >= 700:
		return "the whole land is %d meshes, expected under 700" % full_meshes
	return ""


func _test_card_stands() -> Variant:
	var yard := _point("yard")
	var cases: Array = [
		["tend_home", NOW + 3600, "sit"],
		["rest", NOW + 3600, "sleep"],
		["explore", NOW + 3600, "happy"],
		["tend_home", NOW - 10, "idle"],
	]
	for row_variant in cases:
		var row: Array = row_variant
		var profile := _profile(DAY3, [], "yard", [_entry(NOW - 3600, "yard", str(row[0]))], int(row[1]))
		var view := _view(_snap(profile))
		view.tick(0.0)
		var card: Node3D = view.card_node()
		var off := _flat(card.position, yard)
		var pose: String = view.card_pose_now()
		var walking: bool = view.card_walking()
		var shown := card.visible
		_drop(view)
		if off > 0.2:
			return "%s: the card is %.2f m from the yard" % [row[0], off]
		if pose != str(row[2]) or walking or not shown:
			return "%s busy until %d: pose '%s' walking %s shown %s, expected '%s'" % [row[0], int(row[1]) - NOW, pose, walking, shown, row[2]]
	var away := _view(_snap(_profile(DAY3, [], "visiting", [_entry(NOW - 3600, "yard", "tend_home")], NOW + 600)))
	away.tick(0.0)
	var hidden: bool = not away.card_node().visible
	var pose_away: String = away.card_pose_now()
	_drop(away)
	if not hidden or pose_away != "":
		return "while visiting the card should be hidden with no pose, got shown=%s pose '%s'" % [not hidden, pose_away]
	return ""


# Frame anchors for stand, walk, sit and lie (and the happy look about): every
# frame of every pose lands its ground contact on the card's origin, where its
# shadow is, under the frame's pivot when it has one, facing either way, and
# the standing body is CARD_HEIGHT tall. For the pictures that ship with the
# app (no pivots, 10 clear pixels under the feet) and for frames made like the
# renderer's: several per pose, each with its own size, clear space and pivot
# (on the pack's floor line, 10 px below the feet, 15 px when walking), the
# standing and happy ones played forwards and back as stand1 and alert are.
func _test_card_on_its_shadow() -> Variant:
	var bodies := {"idle": [Vector2i(30, 60), Vector2i(30, 59), Vector2i(31, 58)],
		"wander": [Vector2i(34, 56), Vector2i(36, 55), Vector2i(34, 57), Vector2i(35, 56)],
		"sit": [Vector2i(32, 46), Vector2i(33, 45)], "sleep": [Vector2i(60, 28), Vector2i(61, 27)],
		"happy": [Vector2i(32, 58), Vector2i(33, 57), Vector2i(32, 59)]}
	var shipped := {}
	var made := {}
	var known := {}  # texture -> [its ground contact row, its pivot]
	for pose in bodies.keys():
		var picture: Texture2D = load("res://content/core_pack/character/%s.png" % pose)
		shipped[pose] = {"frames": [picture], "pivots": [Vector2(-1.0, -1.0)], "seconds": 0.5, "ping_pong": false}
		known[picture] = [float(picture.get_height() - 10), Vector2(-1.0, -1.0)]
		var floor_below := 15.0 if pose == "wander" else 10.0
		var frames: Array = []
		var pivots: Array = []
		for k in (bodies[pose] as Array).size():
			var body: Vector2i = bodies[pose][k]
			var frame := _padded_frame(body, k)
			var pivot := Vector2(10.0 + body.x * 0.4 + k, 10.0 + body.y + floor_below)
			frames.append(frame)
			pivots.append(pivot)
			known[frame] = [10.0 + body.y, pivot]
		made[pose] = {"frames": frames, "pivots": pivots, "seconds": 0.25, "ping_pong": pose in ["idle", "happy"]}
	var standing := {"shipped": float((shipped["idle"]["frames"][0] as Texture2D).get_height() - 20),
		"made": float((bodies["idle"][0] as Vector2i).y)}
	for art in [["shipped", shipped], ["made", made]]:
		var frames: Dictionary = art[1]
		for pose in bodies.keys():
			var faced := {}
			for reverse in ([false, true] if pose == "wander" else [false]):
				var view := _posed_view(pose, frames, reverse)
				var err := _play_on_its_shadow(view, pose, frames[pose], known, float(standing[art[0]]), faced)
				_drop(view)
				if err != "":
					return "%s art, %s: %s" % [art[0], pose, err]
			if pose == "wander" and faced.size() != 2:
				return "%s art: walking both ways should face both ways, faced %s" % [art[0], faced.keys()]
	return ""


# Plays the pose's frames twice over and checks each one shown: that it is one
# of the pose's own, on its shadow under its pivot, with the standing body
# CARD_HEIGHT tall, and that they come in order. Notes which way it faced.
func _play_on_its_shadow(view: Node, pose: String, entry: Dictionary, known: Dictionary, standing: float, faced: Dictionary) -> String:
	var frames: Array = entry["frames"]
	var order: Array = []
	for _step in frames.size() * 2:
		var sprite := view.card_node().get_node("Sprite") as Sprite3D
		var shown: String = view.card_pose_now()
		if shown != pose:
			return "expected the card in '%s', got '%s'" % [pose, shown]
		var index := frames.find(sprite.texture)
		if index < 0:
			return "it shows a frame that is not one of its own"
		if absf(sprite.pixel_size * standing - LandView.CARD_HEIGHT) > 0.001:
			return "the standing body is %.3f m tall, not %.1f" % [sprite.pixel_size * standing, LandView.CARD_HEIGHT]
		var frame_known: Array = known[sprite.texture]
		var err := _feet_error(sprite, frame_known[0], frame_known[1])
		if err != "":
			return "frame %d: %s" % [index, err]
		order.append(index)
		faced[sprite.flip_h] = true
		view.tick(float(entry["seconds"]))
	return _order_error(order, frames.size(), bool(entry["ping_pong"]))


# "" when the frames shown step one at a time: round and round, or (bounce, with
# more than two) forwards and back, 0 1 2 1 0 ..., turning only at the ends and
# playing back at least once.
func _order_error(order: Array, count: int, bounce: bool) -> String:
	var direction := 0
	var played_back := false
	for i in range(1, order.size()):
		var a: int = order[i - 1]
		var b: int = order[i]
		if not bounce or count <= 2:
			if b != (a + 1) % count:
				return "frames went %s, not round in order" % [order]
			continue
		var step := b - a
		var at_end := a == 0 or a == count - 1
		if absi(step) != 1 or (not at_end and direction != 0 and step != direction):
			return "frames went %s, not forwards and back" % [order]
		if a == count - 1:
			played_back = true
		direction = step
	if bounce and count > 2 and not played_back:
		return "frames went %s, never back" % [order]
	return ""


# The orbit aims at the middle of the buddy's body on the ground it stands on,
# on the flat and on the high ground's mound, stays on it as time passes, and
# follows it: after a walk from the yard up onto the high ground the view is
# on the body again, in front of the camera.
func _test_orbit_centres_on_body() -> Variant:
	var found := DAY3 + ["high_ground"]
	for where in ["yard", "high_ground"]:
		var view := _view(_snap(_profile(found, [], where, [_entry(NOW - 3600, where, "tend_home")], NOW + 3600)))
		for seconds in [0.0, 2.0]:
			view.tick(seconds)
			var err := _aim_error(view, where == "high_ground")
			if err != "":
				_drop(view)
				return "%s after %.0f s: %s" % [where, seconds, err]
		_drop(view)
	var journal := [_entry(NOW - 3600, "yard", "tend_home")]
	var walker := _view(_snap(_profile(found, [], "yard", journal, NOW + 600)))
	walker.tick(0.0)
	var walk := journal.duplicate(true)
	walk.append(_entry(NOW + 4, "high_ground", "explore"))
	walker.set_snapshot(_snap(_profile(found, [], "high_ground", walk, NOW + 900), NOW + 5))
	var walked := 0.0
	while walker.card_walking() and walked < 120.0:
		walker.tick(0.5)
		walked += 0.5
	# The view eases after the buddy; 4 s leaves it a few hundredths of a millimetre behind.
	walker.tick(4.0)
	var arrived := _aim_error(walker, true)
	_drop(walker)
	if walked <= 0.0 or walked >= 120.0:
		return "the walk up onto the high ground took %.1f s" % walked
	if arrived != "":
		return "after walking up onto the high ground: %s" % arrived
	return ""


# "" when the camera looks straight at the middle of the card's body, with the
# body in front of it, and (on_hill) the card stands up on the high ground.
func _aim_error(view: Node, on_hill: bool) -> String:
	var card: Node3D = view.card_node()
	var body := card.global_position + Vector3(0.0, LandView.CARD_HEIGHT * 0.5, 0.0)
	var eye: Transform3D = view.viewport().get_camera_3d().global_transform
	var ahead := -eye.basis.z
	var to_body := body - eye.origin
	var miss := (to_body - ahead * to_body.dot(ahead)).length()
	if to_body.dot(ahead) <= 0.0 or miss > 0.01:
		return "the orbit aims %.2f m off the middle of the body (%.2f m ahead; the card is %.2f m up)" % [miss, to_body.dot(ahead), card.global_position.y]
	if on_hill and card.global_position.y < 1.0:
		return "the card should stand up on the high ground, it is %.2f m up" % card.global_position.y
	return ""


func _test_new_decision() -> Variant:
	var yard := _point("yard")
	var tree := _point("big_tree")
	var first_journal := [_entry(NOW - 3600, "yard", "tend_home")]
	var view := _view(_snap(_profile(DAY3, [], "yard", first_journal, NOW + 600)))
	view.tick(0.0)
	if view.card_walking():
		_drop(view)
		return "it should be standing at the yard to begin with"
	var second_journal := first_journal.duplicate(true)
	second_journal.append(_entry(NOW + 4, "big_tree", "explore"))
	view.set_snapshot(_snap(_profile(DAY3, [], "big_tree", second_journal, NOW + 900), NOW + 5))
	if not view.card_walking() or view.card_pose_now() != "wander":
		var pose: String = view.card_pose_now()
		_drop(view)
		return "a new decision should start a walk, got pose '%s'" % pose
	view.tick(2.0)
	var pos: Vector3 = view.card_node().position
	var from_yard := _flat(pos, yard)
	var to_tree := _flat(pos, tree)
	var span := _flat(yard, tree)
	if from_yard < 1.0 or to_tree < 1.0 or absf(from_yard + to_tree - span) > 0.2:
		_drop(view)
		return "after 2 s it should be between the yard and the tree: %.2f from the yard, %.2f from the tree, span %.2f" % [from_yard, to_tree, span]
	# The desktop's next refresh carries a whole second that is behind the view's
	# clock (NOW + 6 against NOW + 7): the walk must not jump back.
	view.set_snapshot(_snap(_profile(DAY3, [], "big_tree", second_journal, NOW + 900), NOW + 6))
	var refreshed := _flat(view.card_node().position, yard)
	if refreshed < from_yard - 0.001:
		_drop(view)
		return "a refresh moved the walk back from %.2f to %.2f m out of the yard" % [from_yard, refreshed]
	_tick(view, span / LandView.WALK_SPEED + 2.0)
	var arrived := _flat(view.card_node().position, tree)
	var walking: bool = view.card_walking()
	var pose_after: String = view.card_pose_now()
	_drop(view)
	if arrived > 0.2 or walking:
		return "it should have arrived at the tree: %.2f m away, walking %s" % [arrived, walking]
	if pose_after != "happy":
		return "arrived and busy exploring, expected 'happy', got '%s'" % pose_after
	return ""


func _test_roof() -> Variant:
	var home_view := _view(_snap(_profile(DAY3, [], "home", [_entry(NOW - 3600, "home", "rest")], NOW + 600)))
	home_view.tick(0.0)
	var indoors: bool = not home_view.roof_visible()
	_drop(home_view)
	if not indoors:
		return "at home the roof should come off"
	var yard_view := _view(_snap(_profile(DAY3, [], "yard", [_entry(NOW - 3600, "yard", "tend_home")], NOW + 600)))
	yard_view.tick(0.0)
	var roofed: bool = yard_view.roof_visible()
	_drop(yard_view)
	if not roofed:
		return "away from home the roof should be on"
	return ""


func _test_sky() -> Variant:
	var clear := {"cover": 0.0, "rain": 0.0}
	var noon: Dictionary = LandView.sky_at(12.0, clear)
	if float(noon["sun_energy"]) < 0.9 or float(noon["night"]) > 0.01:
		return "noon: %s" % str(noon)
	var midnight: Dictionary = LandView.sky_at(0.0, clear)
	if float(midnight["night"]) < 0.99 or (midnight["sky"] as Color).get_luminance() >= 0.15:
		return "midnight: %s" % str(midnight)
	var dusk: Dictionary = LandView.sky_at(19.5, clear)
	var sun_color: Color = dusk["sun_color"]
	if sun_color.r - sun_color.b <= 0.3:
		return "dusk light should be warm, got %s" % str(sun_color)
	var wet: Dictionary = LandView.sky_at(12.0, {"cover": 1.0, "rain": 0.9})
	if float(wet["sun_energy"]) >= 0.6 * float(noon["sun_energy"]):
		return "rain should dim the sun: %s against %s" % [wet["sun_energy"], noon["sun_energy"]]
	var sun_dir: Vector3 = noon["sun_dir"]
	if sun_dir.y >= 0.0:
		return "the light should travel downward, got %s" % str(sun_dir)
	# In a view: it rains, and the rain shows.
	var profile := _profile(DAY3, [], "home", [_entry(NOW - 3600, "home", "reflect")], NOW + 600)
	var rainy := _snap(profile)
	rainy["weather"] = {"kind": "rain", "day": "wet", "cover": 1.0, "rain": 0.9, "from": NOW, "until": NOW + 10800}
	var view := _view(rainy)
	_tick(view, 30.0)
	var raining: bool = view.rain_emitting()
	_drop(view)
	if not raining:
		return "in rain the rain should be emitting"
	var dry := _snap(profile)
	dry["weather"] = {"kind": "clear", "day": "fair", "cover": 0.0, "rain": 0.0, "from": NOW, "until": NOW + 10800}
	var dry_view := _view(dry)
	_tick(dry_view, 30.0)
	var drizzling: bool = dry_view.rain_emitting()
	_drop(dry_view)
	if drizzling:
		return "in clear weather there should be no rain"
	return ""


func _test_mist_clears() -> Variant:
	# Each spot of land belongs to its nearest place (a found, b a sign, c unknown).
	var pts := {"a": Vector3(0, 0, 0), "b": Vector3(20, 0, 0), "c": Vector3(0, 0, 20)}
	var stages := {"a": "found", "b": "sign"}
	var rule_cases: Array = [
		[Vector3(9, 0, 0), "clear", "nearest a found place, though past CLEAR_RADIUS"],
		[Vector3(12, 0, 0), "thin", "nearest a place it has a sign of"],
		[Vector3(0, 0, 12), "dense", "nearest a place it has not found"],
		[Vector3(-20, 0, 0), "dense", "farther than MIST_NEAR from every place"],
	]
	for rule_variant in rule_cases:
		var rule: Array = rule_variant
		var got: String = LandView.mist_state(rule[0], pts, stages, [])
		if got != str(rule[1]):
			return "%s: expected %s, got %s" % [rule[2], rule[1], got]
	var near_found: String = LandView.mist_state(Vector3(4, 0, 0), {"a": Vector3.ZERO, "z": Vector3(5, 0, 0)}, {"a": "found"}, [])
	if near_found != "clear":
		return "within CLEAR_RADIUS of a found place it should be clear, got %s" % near_found
	var water := _point("water")
	var journal := [_entry(NOW - 3600, "home", "reflect")]
	var before := _view(_snap(_profile(DAY3, [], "home", journal, NOW + 600)))
	var dense: String = before.mist_blob_near(water)
	if dense != "dense":
		_drop(before)
		return "before it is found the mist at the water should be dense, got '%s'" % dense
	if before.place_node("water") != null:
		_drop(before)
		return "the water should not be built before it is found"
	var found := DAY3 + ["water"]
	before.set_snapshot(_snap(_profile(found, [], "home", journal, NOW + 600), NOW + 1))
	_tick(before, 5.0)
	var after: String = before.mist_blob_near(water)
	var built: bool = before.place_node("water") != null
	_drop(before)
	if after != "":
		return "after it is found the mist at the water should be gone, got '%s'" % after
	if not built:
		return "the water should be built once it is found"
	return ""
