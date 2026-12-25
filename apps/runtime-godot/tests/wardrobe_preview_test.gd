extends Node

# A look tried on in the Wardrobe shows on the buddy only while the Wardrobe shows. Each
# way out of it puts the worn look back, each way in starts from what the buddy wears
# now, and the Wardrobe tab reached from the Inventory tries looks on too. When the buddy
# puts something on or takes it off while the Wardrobe shows, the next look tried on
# starts from what it wears then. A stand-in records each look the buddy is asked to be
# drawn in, so no game data is needed. The buddy is given test items and puts them on,
# so this runs only with --no-save, which never opens the save files.

const EconomyService = preload("res://scripts/services/economy_service.gd")

# The buddy wears the first hat and tries the second one on. The cape is put on from the
# Inventory. Each wzId is the part the buddy is drawn with.
const WORN_HAT := {
    "id": "wardrobe-test-worn-hat", "name": "Worn Hat", "category": "gear",
    "rarity": "common", "equipSlot": "hat", "wzId": 1002001,
}
const TRIED_HAT := {
    "id": "wardrobe-test-tried-hat", "name": "Tried Hat", "category": "gear",
    "rarity": "common", "equipSlot": "hat", "wzId": 1002002,
}
const CAPE := {
    "id": "wardrobe-test-cape", "name": "Cape", "category": "gear",
    "rarity": "common", "equipSlot": "cape", "wzId": 1102001,
}
const NO_CAPE := -1
const NO_HAT := -1


class StubbedOverlay extends "res://scripts/buddy_overlay.gd":
    # The parts of each look the buddy was asked to be drawn in, oldest first.
    var asked: Array[Dictionary] = []

    func _request_assembled_refresh_for_part_ids(part_ids: Dictionary, _reason: String = "refresh") -> void:
        asked.append(part_ids.duplicate(true))

    # Lets a redraw get as far as asking for a look. Nothing is run from this path.
    func _assembler_script_path() -> String:
        return ProjectSettings.globalize_path("res://project.godot")

    # The buddy's lines go to its balloon and chat, and the telemetry panel is the
    # scene's too: only the scene has them.
    func _buddy_say(_line: String, _source_kind: String = "") -> void:
        pass

    func _refresh_telemetry() -> void:
        pass

    # Placing a window needs a screen. What is checked is the look and the menu's state.
    func _layout_popup_window(_target_window: Window, _is_open: bool, _layout_config: Dictionary) -> void:
        pass


var _failures: Array[String] = []
var _ids := {}  # item id: instance id


func _checks() -> Array[Callable]:
    return [
        _check_the_close_button_puts_the_worn_look_back,
        _check_the_window_x_puts_the_worn_look_back,
        _check_pressing_w_again_puts_the_worn_look_back,
        _check_another_tab_puts_the_worn_look_back,
        _check_pressing_i_puts_the_worn_look_back,
        _check_the_wardrobe_tab_from_the_inventory_tries_looks_on,
        _check_the_wardrobe_starts_from_what_is_worn_now,
        _check_the_wardrobe_tab_again_keeps_the_try_on,
        _check_a_try_on_left_behind_is_gone_next_time,
        _check_a_try_on_after_wear_keeps_the_cape,
        _check_a_try_on_after_dropping_the_cape_on_the_doll_keeps_it,
        _check_a_try_on_after_take_off_leaves_the_hat_off,
        _check_a_try_on_after_dropping_the_hat_on_the_grid_leaves_it_off,
        _check_dropping_the_worn_hat_on_its_slot_ends_the_try_on,
        _check_a_try_on_after_the_buddy_puts_the_cape_on_keeps_it,
    ]


func _ready() -> void:
    if not AppState.is_simulating():
        _failures.append("start this with -- %s so the save files are never opened" % AppState.NO_SAVE_ARG)
    elif _stock_the_buddy():
        for check in _checks():
            _wear_only_the_worn_hat()
            var overlay := _overlay()
            check.call(overlay)
            overlay.free()
    if _failures.is_empty():
        print("wardrobe_preview_test: PASS (%d cases)" % _checks().size())
        get_tree().quit(0)
        return
    for failure in _failures:
        push_error("wardrobe_preview_test: %s" % failure)
    get_tree().quit(1)


func _check_the_close_button_puts_the_worn_look_back(overlay: StubbedOverlay) -> void:
    _try_the_other_hat_on(overlay)
    overlay._menu_rebuild_btn_close.pressed.emit()
    _expect_look(overlay, WORN_HAT.wzId, NO_CAPE, "after Close,")
    _expect_menu(overlay, false, false, "after Close,")


func _check_the_window_x_puts_the_worn_look_back(overlay: StubbedOverlay) -> void:
    _try_the_other_hat_on(overlay)
    overlay._menu_rebuild_window.close_requested.emit()
    _expect_look(overlay, WORN_HAT.wzId, NO_CAPE, "after the window's X,")
    _expect_menu(overlay, false, false, "after the window's X,")


func _check_pressing_w_again_puts_the_worn_look_back(overlay: StubbedOverlay) -> void:
    _try_the_other_hat_on(overlay)
    overlay._toggle_wardrobe_menu()
    _expect_look(overlay, WORN_HAT.wzId, NO_CAPE, "after W again,")
    _expect_menu(overlay, false, false, "after W again,")


func _check_another_tab_puts_the_worn_look_back(overlay: StubbedOverlay) -> void:
    _try_the_other_hat_on(overlay)
    overlay._menu_rebuild_tabs["all"].pressed.emit()
    _expect_look(overlay, WORN_HAT.wzId, NO_CAPE, "on the All tab,")
    _expect_menu(overlay, true, false, "on the All tab,")


func _check_pressing_i_puts_the_worn_look_back(overlay: StubbedOverlay) -> void:
    _try_the_other_hat_on(overlay)
    overlay._toggle_inventory_menu()
    _expect_look(overlay, WORN_HAT.wzId, NO_CAPE, "after I,")
    _expect_menu(overlay, true, false, "after I,")


func _check_the_wardrobe_tab_from_the_inventory_tries_looks_on(overlay: StubbedOverlay) -> void:
    overlay._toggle_inventory_menu()
    overlay._menu_rebuild_tabs["wardrobe"].pressed.emit()
    _expect_menu(overlay, false, true, "on the Wardrobe tab,")
    _try_on(overlay, TRIED_HAT)
    _expect_look(overlay, TRIED_HAT.wzId, NO_CAPE, "trying a hat on in the Wardrobe tab,")


# The cape is put on from the Inventory, after the app started and before the Wardrobe
# opens. Trying a hat on must keep it.
func _check_the_wardrobe_starts_from_what_is_worn_now(overlay: StubbedOverlay) -> void:
    overlay._toggle_inventory_menu()
    _click(overlay, CAPE)
    overlay._menu_rebuild_btn_equip.pressed.emit()
    overlay._toggle_inventory_menu()
    _expect_look(overlay, WORN_HAT.wzId, CAPE.wzId, "with the cape worn,")
    overlay._toggle_wardrobe_menu()
    _try_on(overlay, TRIED_HAT)
    _expect_look(overlay, TRIED_HAT.wzId, CAPE.wzId, "trying a hat on over the cape,")


func _check_the_wardrobe_tab_again_keeps_the_try_on(overlay: StubbedOverlay) -> void:
    _try_the_other_hat_on(overlay)
    overlay._menu_rebuild_tabs["wardrobe"].pressed.emit()
    _expect_look(overlay, TRIED_HAT.wzId, NO_CAPE, "after the Wardrobe tab again,")
    _expect_menu(overlay, false, true, "after the Wardrobe tab again,")


# A hat tried on and left behind is not on when the Wardrobe opens again.
func _check_a_try_on_left_behind_is_gone_next_time(overlay: StubbedOverlay) -> void:
    _try_the_other_hat_on(overlay)
    overlay._toggle_wardrobe_menu()
    overlay._toggle_wardrobe_menu()
    _try_on(overlay, CAPE)
    _expect_look(overlay, WORN_HAT.wzId, CAPE.wzId, "trying the cape on in the Wardrobe opened again,")


# In the Wardrobe, the buddy puts the cape on or takes the worn hat off, each way it can,
# and then a look is tried on: it must start from what the buddy wears after the change.
func _check_a_try_on_after_wear_keeps_the_cape(overlay: StubbedOverlay) -> void:
    overlay._toggle_wardrobe_menu()
    _click(overlay, CAPE)
    overlay._menu_rebuild_btn_equip.pressed.emit()
    _expect_look(overlay, WORN_HAT.wzId, CAPE.wzId, "after Wear on the cape,")
    _try_on(overlay, TRIED_HAT)
    _expect_look(overlay, TRIED_HAT.wzId, CAPE.wzId, "trying a hat on after Wear,")


func _check_a_try_on_after_dropping_the_cape_on_the_doll_keeps_it(overlay: StubbedOverlay) -> void:
    overlay._toggle_wardrobe_menu()
    _drop_on_doll(overlay, CAPE)
    _expect_look(overlay, WORN_HAT.wzId, CAPE.wzId, "after the cape is dropped on the doll,")
    _try_on(overlay, TRIED_HAT)
    _expect_look(overlay, TRIED_HAT.wzId, CAPE.wzId, "trying a hat on after that drop,")


func _check_a_try_on_after_take_off_leaves_the_hat_off(overlay: StubbedOverlay) -> void:
    overlay._toggle_wardrobe_menu()
    overlay._menu_rebuild_doll_slots["hat"].pressed.emit()
    overlay._menu_rebuild_btn_unequip.pressed.emit()
    _expect_look(overlay, NO_HAT, NO_CAPE, "after Take off on the hat,")
    _try_on(overlay, CAPE)
    _expect_look(overlay, NO_HAT, CAPE.wzId, "trying the cape on after Take off,")


func _check_a_try_on_after_dropping_the_hat_on_the_grid_leaves_it_off(overlay: StubbedOverlay) -> void:
    overlay._toggle_wardrobe_menu()
    _drop_on_grid(overlay, WORN_HAT)
    _expect_look(overlay, NO_HAT, NO_CAPE, "after the hat is dropped on the grid,")
    _try_on(overlay, CAPE)
    _expect_look(overlay, NO_HAT, CAPE.wzId, "trying the cape on after that drop,")


# Dropping the worn hat on its own slot changes nothing the buddy wears, but it is drawn
# in its worn look again, so the hat tried on before is off and can be tried on again.
func _check_dropping_the_worn_hat_on_its_slot_ends_the_try_on(overlay: StubbedOverlay) -> void:
    _try_the_other_hat_on(overlay)
    _drop_on_doll(overlay, WORN_HAT)
    _expect_look(overlay, WORN_HAT.wzId, NO_CAPE, "after the worn hat is dropped on its slot,")
    _try_on(overlay, TRIED_HAT)
    _expect_look(overlay, TRIED_HAT.wzId, NO_CAPE, "trying the other hat on again,")


# The buddy can buy a thing it wanted and put it on by itself while the Wardrobe shows.
# Its worn look is then refreshed, as here.
func _check_a_try_on_after_the_buddy_puts_the_cape_on_keeps_it(overlay: StubbedOverlay) -> void:
    overlay._toggle_wardrobe_menu()
    if not bool(AppState.equip_inventory_item(int(_ids[CAPE.id])).get("ok", false)):
        _failures.append("the buddy could not put the Cape on by itself")
    overlay._refresh_equipped_visual_state()
    _expect_look(overlay, WORN_HAT.wzId, CAPE.wzId, "after the buddy puts the cape on,")
    _try_on(overlay, TRIED_HAT)
    _expect_look(overlay, TRIED_HAT.wzId, CAPE.wzId, "trying a hat on after that,")


# Opens the Wardrobe with W and tries the other hat on, which must show.
func _try_the_other_hat_on(overlay: StubbedOverlay) -> void:
    overlay._toggle_wardrobe_menu()
    _try_on(overlay, TRIED_HAT)
    _expect_look(overlay, TRIED_HAT.wzId, NO_CAPE, "trying a hat on,")


# Double-clicks an item in the menu: in the Wardrobe, that tries it on.
func _try_on(overlay: StubbedOverlay, item: Dictionary) -> void:
    var click := InputEventMouseButton.new()
    click.button_index = MOUSE_BUTTON_LEFT
    click.pressed = true
    click.double_click = true
    var button := _slot(overlay, item)
    if button != null:
        button.gui_input.emit(click)


# Clicks an item in the menu, which selects it.
func _click(overlay: StubbedOverlay, item: Dictionary) -> void:
    var button := _slot(overlay, item)
    if button != null:
        button.pressed.emit()


# Drops an item from the grid on the doll's slot for it, which puts it on, and a worn item
# from the doll on the grid, which takes it off. Each drop carries what a drag from there
# carries; a drag itself needs a mouse.
func _drop_on_doll(overlay: StubbedOverlay, item: Dictionary) -> void:
    var dragged := {"kind": "buddy_item", "instance_id": int(_ids[item.id])}
    overlay._rebuild_drop_on_doll(Vector2.ZERO, dragged, str(item.equipSlot))


func _drop_on_grid(overlay: StubbedOverlay, item: Dictionary) -> void:
    var dragged := {"kind": "buddy_worn", "slot_id": str(item.equipSlot), "instance_id": int(_ids[item.id])}
    overlay._rebuild_drop_on_grid(Vector2.ZERO, dragged)


func _slot(overlay: StubbedOverlay, item: Dictionary) -> Button:
    var button := overlay._menu_rebuild_slot_buttons_by_instance.get(int(_ids[item.id])) as Button
    if button == null:
        _failures.append("the menu shows no %s" % item.name)
    return button


# The look the buddy was last asked to be drawn in must have this hat and cape.
func _expect_look(overlay: StubbedOverlay, hat: int, cape: int, when: String) -> void:
    var shown: Dictionary = overlay.asked.back() if not overlay.asked.is_empty() else {}
    var shown_hat := int(shown.get("cap_id", -1))
    var shown_cape := int(shown.get("cape_id", NO_CAPE))
    if shown_hat != hat or shown_cape != cape:
        _failures.append("%s the buddy shows hat %d and cape %d, not hat %d and cape %d" % [
            when, shown_hat, shown_cape, hat, cape
        ])


func _expect_menu(overlay: StubbedOverlay, inventory_open: bool, wardrobe_open: bool, when: String) -> void:
    if overlay._inventory_menu_open != inventory_open or overlay._wardrobe_menu_open != wardrobe_open:
        _failures.append("%s the menu has Inventory %s and Wardrobe %s, not %s and %s" % [
            when, overlay._inventory_menu_open, overlay._wardrobe_menu_open, inventory_open, wardrobe_open
        ])


# Gives the buddy the three test items and nothing else.
func _stock_the_buddy() -> bool:
    var economy := EconomyService.new()
    var world: Dictionary = AppState.world_state.duplicate(true)
    var catalog: Dictionary = world.get("item_catalog", {})
    for item in [WORN_HAT, TRIED_HAT, CAPE]:
        catalog[item.id] = item.duplicate(true)
    world["item_catalog"] = catalog
    world["inventory"] = []
    for item in [WORN_HAT, TRIED_HAT, CAPE]:
        world = economy.grant_item(world, "wardrobe_preview_test", item.duplicate(true))
    AppState.world_state = world
    for row in AppState.get_inventory_snapshot().get("inventory", []):
        _ids[str(row.get("id", ""))] = int(row.get("instance_id", -1))
    for item in [WORN_HAT, TRIED_HAT, CAPE]:
        if int(_ids.get(item.id, -1)) <= 0:
            _failures.append("the buddy could not be given the %s" % item.name)
    return _failures.is_empty()


func _wear_only_the_worn_hat() -> void:
    AppState.unequip_inventory_slot("cape")
    if not bool(AppState.equip_inventory_item(int(_ids[WORN_HAT.id])).get("ok", false)):
        _failures.append("the buddy could not wear the Worn Hat")


# An overlay as the app has it once started: the menu's own window is built, and the
# scene's two other windows, which the menu hides as it opens, are plain ones.
func _overlay() -> StubbedOverlay:
    var overlay := StubbedOverlay.new()
    overlay.inventory_window = Window.new()
    overlay.wardrobe_window = Window.new()
    overlay.add_child(overlay.inventory_window)
    overlay.add_child(overlay.wardrobe_window)
    overlay._wz_icon_root = ProjectSettings.globalize_path("res://tests")
    overlay._assembler_default_parts = {"cap_id": -1, "cape_id": NO_CAPE}
    overlay._configure_menu_rebuild_window()
    overlay._sync_wardrobe_draft_from_equipped()
    overlay._refresh_equipped_visual_state()
    _expect_look(overlay, WORN_HAT.wzId, NO_CAPE, "at the start,")
    return overlay
