"""The left hand is drawn, and drawn on the body's side of the weapon.

In the alert pose the left hand shares no anchor with the body: it has only handMove, which no
part placed before it has. Such a part is placed from its asset's first part, the body. Placed
from the arm, as it once was, the hand landed on the face, where it was hidden or deleted.
"""

from __future__ import annotations

import copy
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path, PureWindowsPath
from xml.etree import ElementTree

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from export_runtime_character_sprites import STATE_CONFIGS  # noqa: E402
from render_character_frame import DrawEntry, place_entries, render  # noqa: E402

FIXTURE = Path(__file__).parent / "fixtures" / "synthetic_base_wz"
CHARACTER = Path(__file__).resolve().parents[3] / "apps/runtime-godot/content/core_pack/character"
AXE, BOW = 1312007, 1452000
WEAPON_XML = """<imgdir name="weapon.img"><imgdir name="info"/><imgdir name="alert"><imgdir name="0">
  <canvas name="weapon" width="8" height="12">
    <vector name="origin" x="4" y="6"/>
    <imgdir name="map"><vector name="navel" x="8" y="2"/></imgdir>
    <string name="z" value="weapon"/>
  </canvas>
</imgdir></imgdir></imgdir>"""
# The game has no drawing of the axe for these poses.
NO_AXE = {"sit", "climb"}
# The poses whose left hand is a drawing of its own; elsewhere it is part of the arm or out of sight.
LEFT_HAND = {"happy", "gift", "fly"}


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


# Body 2000's alert frame 1, as in the game data.
BODY = _part("body", (16, 30), {"navel": (-3, -19), "neck": (-4, -30)})
ARM = _part("arm", (7, 8), {"navel": (-11, 1), "hand": (-6, 6)})
L_HAND = _part("lHand", (15, 23), {"handMove": (-13, -19)})
# The body's own origin lands at (3, 19), so the hand's top left is that less its origin.
ON_THE_HANDLE = (-12, -4)


def _drawn(meta: dict, png: str) -> list[dict]:
    """The parts drawn from pictures named `png`, by the drawing's own record."""
    return [part for part in meta["draw_order"] if PureWindowsPath(part["png"]).name == png]


def _skin_pixels(picture: Path, meta: dict, part: dict) -> int:
    """How many skin-coloured pixels a picture shows in the 10 by 10 px where `part` was drawn."""
    x = part["top_left"][0] - meta["frame_bounds_world"]["left"]
    y = part["top_left"][1] - meta["frame_bounds_world"]["top"]
    with Image.open(picture) as image:
        box = image.convert("RGBA").crop((x, y, x + 10, y + 10))
    pixels = (box.getpixel((i, j)) for i in range(10) for j in range(10))
    return sum(a == 255 and r > 200 and g > 140 and r > b + 25 for r, g, b, a in pixels)


class PlacementTests(unittest.TestCase):
    def _hand(self, *parts: DrawEntry) -> tuple[tuple[int, int], str]:
        placed, _unresolved, _anchors = place_entries(list(parts), {})
        hand = next(entry for entry in placed if entry.draw is L_HAND)
        return hand.top_left, hand.used_anchor

    def test_the_hand_is_placed_from_the_body_not_the_arm(self) -> None:
        self.assertEqual(self._hand(BODY, ARM, L_HAND), (ON_THE_HANDLE, "asset_origin_inherit"))

    def test_a_hand_listed_first_waits_for_the_body(self) -> None:
        self.assertEqual(self._hand(L_HAND, BODY, ARM), (ON_THE_HANDLE, "asset_origin_inherit"))


class DrawingTests(unittest.TestCase):
    """The whole drawing, of the synthetic character given an alert pose with a left hand and a weapon."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        self.base = self.tmp / "Base.wz"
        shutil.copytree(FIXTURE, self.base)
        body = self.base / "Character/Character.wz/00002000.img"
        shutil.copytree(body / "stand1", body / "alert")
        shutil.copy(body / "alert/0/arm.png", body / "alert/0/lHand.png")
        xml = body.with_name("00002000.img.xml")
        tree = ElementTree.parse(xml)
        root = tree.getroot()
        alert = copy.deepcopy(root.find("imgdir[@name='stand1']"))
        alert.set("name", "alert")
        frame = alert.find("imgdir")
        hand = copy.deepcopy(frame.find("canvas[@name='arm']"))
        hand.set("name", "lHand")
        hand.find("imgdir/vector").set("name", "handMove")
        hand.find("string").set("value", "handBelowWeapon")
        frame.append(hand)
        root.append(alert)
        tree.write(xml, encoding="UTF-8")
        for weapon in (AXE, BOW):
            picture = self.base / f"Character/Character.wz/Weapon/{weapon:08d}.img/alert/0/weapon.png"
            picture.parent.mkdir(parents=True)
            shutil.copy(body / "alert/0/arm.png", picture)
            picture.parents[2].with_suffix(".img.xml").write_text(WEAPON_XML, encoding="utf-8")

    def test_the_hand_is_drawn_beside_the_body_whatever_the_weapon(self) -> None:
        for weapon in (AXE, BOW):
            with self.subTest(weapon=weapon):
                meta = render(
                    base_wz=self.base,
                    output_png=self.tmp / "drawn.png",
                    output_json=None,
                    action="alert",
                    frame=0,
                    base_id=2000,
                    head_id=12000,
                    face_id=20000,
                    hair_id=30000,
                    accessory_id=None,
                    cap_id=None,
                    coat_id=None,
                    longcoat_id=None,
                    pants_id=None,
                    shoes_id=None,
                    glove_id=None,
                    cape_id=None,
                    shield_id=None,
                    weapon_id=weapon,
                )
                self.assertEqual(len(_drawn(meta, "weapon.png")), 1)
                (body,) = _drawn(meta, "body.png")
                hands = [part["asset_origin_world"] for part in _drawn(meta, "lHand.png")]
                self.assertEqual(hands, [body["asset_origin_world"]])


class BuiltInPicturesTests(unittest.TestCase):
    def test_every_pose_shows_the_axe_and_its_left_hand(self) -> None:
        for state in STATE_CONFIGS:
            frames = sorted((CHARACTER / "animations" / state / "frames").glob("*.json"))
            self.assertTrue(frames, state)
            pictures = {CHARACTER / "meta" / f"{state}.json": CHARACTER / f"{state}.png"}
            pictures.update((path, path.with_suffix(".png")) for path in frames)
            for record, picture in pictures.items():
                with self.subTest(picture=picture.relative_to(CHARACTER).as_posix()):
                    meta = json.loads(record.read_text(encoding="utf-8"))
                    kinds = [part["asset_kind"] for part in meta["draw_order"]]
                    self.assertEqual("weapon" in kinds, state not in NO_AXE)
                    hands = _drawn(meta, "lHand.png")
                    self.assertEqual(len(hands), int(state in LEFT_HAND))
                    # The axe handle and the sleeve cover the rest of the hand.
                    for hand in hands:
                        self.assertGreaterEqual(_skin_pixels(picture, meta, hand), 6)


if __name__ == "__main__":
    unittest.main()
