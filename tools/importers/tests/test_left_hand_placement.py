"""A part with no shared anchor is placed from its asset's first part, and the left hand is
kept. The numbers are those of body 2000's alert frame: the body and arm share the navel, and
the left hand has only handMove, which no part placed before it has. Placed from the arm, it
landed on the face.

The built-in pictures are checked too: the axe in every pose the game draws it in, and no hand
left out.
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from export_runtime_character_sprites import STATE_CONFIGS  # noqa: E402
from render_character_frame import (  # noqa: E402
    DrawEntry,
    apply_offhand_visibility_policy,
    place_entries,
)

AXE, BOW = 1312007, 1452000
CHARACTER = Path(__file__).resolve().parents[3] / "apps/runtime-godot/content/core_pack/character"
# The game has no drawing of the axe for these poses.
EMPTY_HANDED = {"sit", "climb"}


def _part(node: str, origin: tuple[int, int], anchors: dict[str, tuple[int, int]]) -> DrawEntry:
    return DrawEntry(
        asset_kind="body",
        part_id=2000,
        node_path=("00002000.img", "alert", "1", node),
        png_path=Path(f"{node}.png"),
        z=node,
        origin=origin,
        anchors=anchors,
    )


BODY = _part("body", (16, 30), {"navel": (-3, -19), "neck": (-4, -30)})
ARM = _part("arm", (7, 8), {"navel": (-11, 1), "hand": (-6, 6)})
L_HAND = _part("lHand", (15, 23), {"handMove": (-13, -19)})
# The body's own origin lands at (3, 19), so the hand's top left is that less its origin.
ON_THE_HANDLE = (-12, -4)


class LeftHandPlacementTests(unittest.TestCase):
    def _placed(self, *parts: DrawEntry) -> dict:
        placed, _unresolved, _anchors = place_entries(list(parts), {})
        return {entry.draw.node_path[-1]: entry for entry in placed}

    def test_the_hand_is_placed_from_the_body_not_the_arm(self) -> None:
        hand = self._placed(BODY, ARM, L_HAND)["lHand"]
        self.assertEqual((hand.top_left, hand.used_anchor), (ON_THE_HANDLE, "asset_origin_inherit"))

    def test_a_hand_listed_first_waits_for_the_body(self) -> None:
        self.assertEqual(self._placed(L_HAND, BODY, ARM)["lHand"].top_left, ON_THE_HANDLE)

    def test_a_melee_weapon_keeps_the_hand_and_a_ranged_one_does_not(self) -> None:
        entries = list(self._placed(BODY, ARM, L_HAND).values())
        for action in ("alert", "heal"):
            kept, report = apply_offhand_visibility_policy(entries, action, AXE)
            self.assertEqual((kept, report["removed_node_paths"]), (entries, []), action)
            kept, report = apply_offhand_visibility_policy(entries, action, BOW)
            self.assertEqual(len(kept), 2, action)
            self.assertEqual(report["removed_node_paths"], ["00002000.img/alert/1/lHand"], action)


class BuiltInPicturesTests(unittest.TestCase):
    def test_every_pose_holds_the_axe_and_no_hand_is_left_out(self) -> None:
        for state in STATE_CONFIGS:
            frames = sorted((CHARACTER / "animations" / state / "frames").glob("*.json"))
            self.assertTrue(frames, state)
            for path in [CHARACTER / "meta" / f"{state}.json", *frames]:
                meta = json.loads(path.read_text(encoding="utf-8"))
                drawn = [part["asset_kind"] for part in meta["draw_order"]]
                with self.subTest(picture=path.relative_to(CHARACTER).as_posix()):
                    self.assertEqual("weapon" in drawn, state not in EMPTY_HANDED)
                    self.assertEqual(meta["offhand_policy"]["removed_node_paths"], [])


if __name__ == "__main__":
    unittest.main()
