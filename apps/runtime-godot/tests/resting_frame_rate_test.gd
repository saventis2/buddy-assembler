extends Node

# Asleep, or away at home, the buddy is a still picture, so it is drawn RESTING_MAX_FPS
# times a second instead of at the screen's rate. Another window showing, a drag or a
# glide to the floor keeps the full rate, and waking, coming back or the buddy going puts
# back the cap there was before. Each check runs the buddy's own frame step. The timers
# fill the menus and the telemetry panel only while one of them can be seen: filling
# them copies the whole world. Putting it to sleep is recorded as something you did with
# it, so this runs only with --no-save, which never opens the save files.

const VisitController = preload("res://scripts/visit_controller.gd")
const FRAME := 0.1


class StubbedOverlay extends "res://scripts/buddy_overlay.gd":
    # Whether a window other than the buddy's own shows. A test has no desktop.
    var other_window := false

    func _other_window_shows() -> bool:
        return other_window

    # Where it stands and how its window moves need a screen, and its look and lines need
    # the scene. What is checked is the engine's frame rate cap.
    func _floor_point() -> Vector2:
        return Vector2.ZERO

    func _update_window_roam(_delta: float) -> void:
        pass

    func _set_visual_for_state(_action_id: String, _force_reset: bool = false) -> void:
        pass

    func _buddy_say(_line: String, _source_kind: String = "") -> void:
        pass

    # How many times the menus and the telemetry panel were filled.
    var fills := 0

    func _refresh_telemetry() -> void:
        fills += 1


var _failures: Array[String] = []
var _resting := 0


func _checks() -> Array[Callable]:
    return [
        _check_asleep_by_right_click_it_is_drawn_less_often,
        _check_waking_by_right_click_puts_the_full_rate_back,
        _check_asleep_by_itself_it_is_drawn_less_often,
        _check_away_at_home_it_is_drawn_less_often,
        _check_another_window_keeps_the_full_rate,
        _check_a_drag_keeps_the_full_rate,
        _check_a_glide_to_the_floor_keeps_the_full_rate,
        _check_a_cap_set_before_comes_back,
        _check_a_lower_cap_set_before_stays,
        _check_the_buddy_going_puts_the_full_rate_back,
        _check_the_timer_fills_nothing_while_nothing_else_shows,
        _check_the_timer_fills_the_menus_while_another_window_shows,
        _check_the_timer_fills_the_telemetry_panel_while_it_is_on,
        _check_a_tick_asleep_fills_nothing_while_nothing_else_shows,
    ]


func _ready() -> void:
    if not AppState.is_simulating():
        _failures.append("start this with -- %s so the save files are never opened" % AppState.NO_SAVE_ARG)
    else:
        for check in _checks():
            Engine.max_fps = 0
            var overlay := StubbedOverlay.new()
            _resting = overlay.RESTING_MAX_FPS
            check.call(overlay)
            overlay.free()
        Engine.max_fps = 0
    if _failures.is_empty():
        print("resting_frame_rate_test: PASS (%d cases)" % _checks().size())
        get_tree().quit(0)
        return
    for failure in _failures:
        push_error("resting_frame_rate_test: %s" % failure)
    get_tree().quit(1)


func _check_asleep_by_right_click_it_is_drawn_less_often(overlay: StubbedOverlay) -> void:
    if _resting < 1 or _resting > 30:
        _failures.append("RESTING_MAX_FPS is %d, not a slow but working rate" % _resting)
    overlay._process(FRAME)
    _expect_cap(0, "awake,")
    overlay._toggle_sleep_state()
    overlay._process(FRAME)
    _expect_cap(_resting, "asleep by right-click,")


func _check_waking_by_right_click_puts_the_full_rate_back(overlay: StubbedOverlay) -> void:
    overlay._toggle_sleep_state()
    overlay._process(FRAME)
    overlay._toggle_sleep_state()
    overlay._process(FRAME)
    _expect_cap(0, "woken by right-click,")


# The tick and the night rule put it to sleep by setting its state.
func _check_asleep_by_itself_it_is_drawn_less_often(overlay: StubbedOverlay) -> void:
    overlay._state = "sleep"
    overlay._process(FRAME)
    _expect_cap(_resting, "asleep by itself,")
    overlay._state = "idle"
    overlay._process(FRAME)
    _expect_cap(0, "awake by itself,")


# At home its state stays what it was when it left, and the away panel shows.
func _check_away_at_home_it_is_drawn_less_often(overlay: StubbedOverlay) -> void:
    var visit := VisitController.new()  # Never started, so no visit: the buddy is at home.
    overlay._visit = visit
    overlay._process(FRAME)
    _expect_cap(_resting, "away at home,")
    overlay._visit = null
    overlay._process(FRAME)
    _expect_cap(0, "back from home,")
    visit.free()


func _check_another_window_keeps_the_full_rate(overlay: StubbedOverlay) -> void:
    overlay._state = "sleep"
    overlay.other_window = true
    overlay._process(FRAME)
    _expect_cap(0, "asleep with another window showing,")
    overlay.other_window = false
    overlay._process(FRAME)
    _expect_cap(_resting, "asleep once the other window has gone,")
    overlay.other_window = true
    overlay._process(FRAME)
    _expect_cap(0, "asleep when another window opens,")


func _check_a_drag_keeps_the_full_rate(overlay: StubbedOverlay) -> void:
    overlay._state = "sleep"
    overlay._process(FRAME)
    overlay._dragging = true
    overlay._process(FRAME)
    _expect_cap(0, "asleep while dragged,")
    overlay._dragging = false
    overlay._process(FRAME)
    _expect_cap(_resting, "asleep once dropped,")


func _check_a_glide_to_the_floor_keeps_the_full_rate(overlay: StubbedOverlay) -> void:
    overlay._state = "sleep"
    overlay._floor_settle_active = true
    overlay._process(FRAME)
    _expect_cap(0, "asleep while gliding to the floor,")
    overlay._floor_settle_active = false
    overlay._process(FRAME)
    _expect_cap(_resting, "asleep on the floor,")


func _check_a_cap_set_before_comes_back(overlay: StubbedOverlay) -> void:
    Engine.max_fps = 30
    overlay._state = "sleep"
    overlay._process(FRAME)
    _expect_cap(_resting, "asleep with a cap of 30 before,")
    overlay._state = "idle"
    overlay._process(FRAME)
    _expect_cap(30, "woken with a cap of 30 before,")


func _check_a_lower_cap_set_before_stays(overlay: StubbedOverlay) -> void:
    Engine.max_fps = 5
    overlay._state = "sleep"
    overlay._process(FRAME)
    _expect_cap(5, "asleep with a cap of 5 before,")
    overlay._state = "idle"
    overlay._process(FRAME)
    _expect_cap(5, "woken with a cap of 5 before,")


func _check_the_buddy_going_puts_the_full_rate_back(overlay: StubbedOverlay) -> void:
    overlay._state = "sleep"
    overlay._process(FRAME)
    _expect_cap(_resting, "asleep before the buddy goes,")
    overlay._exit_tree()  # What the engine calls when the buddy's scene goes.
    _expect_cap(0, "after the buddy has gone,")


func _check_the_timer_fills_nothing_while_nothing_else_shows(overlay: StubbedOverlay) -> void:
    overlay._on_telemetry_timer_timeout()
    overlay._state = "sleep"
    overlay._on_telemetry_timer_timeout()
    _expect_fills(overlay, 0, "with nothing else showing, awake and then asleep,")


func _check_the_timer_fills_the_menus_while_another_window_shows(overlay: StubbedOverlay) -> void:
    overlay.other_window = true
    overlay._on_telemetry_timer_timeout()
    _expect_fills(overlay, 1, "with another window showing,")


func _check_the_timer_fills_the_telemetry_panel_while_it_is_on(overlay: StubbedOverlay) -> void:
    overlay._telemetry_enabled = true
    overlay._on_telemetry_timer_timeout()
    _expect_fills(overlay, 1, "with the telemetry panel on,")


# The buddy's four-second tick fills them too, asleep or not.
func _check_a_tick_asleep_fills_nothing_while_nothing_else_shows(overlay: StubbedOverlay) -> void:
    overlay._is_paused = true
    overlay._state = "sleep"
    overlay._on_tick_timer_timeout()
    _expect_fills(overlay, 0, "after a tick asleep with nothing else showing,")
    overlay.other_window = true
    overlay._on_tick_timer_timeout()
    _expect_fills(overlay, 1, "after a tick asleep with another window showing,")


func _expect_fills(overlay: StubbedOverlay, expected: int, where: String) -> void:
    if overlay.fills != expected:
        _failures.append("%s the menus were filled %d times, expected %d" % [where, overlay.fills, expected])


func _expect_cap(expected: int, where: String) -> void:
    if Engine.max_fps != expected:
        _failures.append("%s the frame rate cap is %d, expected %d" % [where, Engine.max_fps, expected])
