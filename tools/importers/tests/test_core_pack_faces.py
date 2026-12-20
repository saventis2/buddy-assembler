"""The shipped character art has its face (land view row 1a).

The runtime draws only faces embedded in the art; it has no face overlay. The
core pack's pictures were once exported without the face layer, which left an
orange smudge where the eyes belong, in the land view's card and on the
desktop alike. These tests read the committed pictures and their render
metadata and look for the eyes' dark outline just under the brow anchor, in
every picture that shows the buddy's front. Run with:

    python -m unittest discover -s tools/importers/tests -v
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import export_runtime_character_sprites  # noqa: E402

CHARACTER = Path(__file__).resolve().parents[3] / "apps" / "runtime-godot" / "content" / "core_pack" / "character"

# Poses that show the buddy's back, so no face.
BACK_VIEWS = {"climb"}
# The eye window: 21 px across, centred on the brow anchor, and the 10 rows under it.
EYE_HALF_WIDTH = 10
EYE_ROWS = 10
# An eye's outline: drawn (alpha at least half) and darker than any skin tone.
DARK = 80
# The face draws 32 such pixels in the window. Without it there are none, except
# where something else crosses the face: the axe in the flying pose (23).
MIN_EYE_PIXELS = 28


def eye_pixels(image: Image.Image, brow: tuple[int, int]) -> int:
    """Dark, drawn pixels in the eye window under the brow at pixel `brow`."""
    bx, by = brow
    count = 0
    for y in range(by, by + EYE_ROWS):
        for x in range(bx - EYE_HALF_WIDTH, bx + EYE_HALF_WIDTH + 1):
            if 0 <= x < image.width and 0 <= y < image.height:
                r, g, b, a = image.getpixel((x, y))
                if a >= 128 and max(r, g, b) < DARK:
                    count += 1
    return count


def front_pictures(character: Path) -> list[tuple[str, Image.Image, tuple[int, int]]]:
    """Every shipped picture of the buddy's front: (name, image, brow pixel).

    The still pictures, placed by their render metadata, and every frame of
    every animation sheet, placed by the sheet's pivot and the frame's own
    render metadata.
    """
    pictures: list[tuple[str, Image.Image, tuple[int, int]]] = []
    for meta_path in sorted((character / "meta").glob("*.json")):
        state = meta_path.stem
        png = character / f"{state}.png"
        if state in BACK_VIEWS or not png.exists():
            continue
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        bounds = meta["frame_bounds_world"]
        bx, by = meta["world_anchors"]["brow"]
        pictures.append((f"{state}.png", Image.open(png).convert("RGBA"), (bx - bounds["left"], by - bounds["top"])))
    for anim_path in sorted((character / "animations").glob("*.json")):
        anim = json.loads(anim_path.read_text(encoding="utf-8"))
        state = str(anim["state"])
        if state in BACK_VIEWS:
            continue
        sheet = Image.open(character / "animations" / f"{state}_sheet.png").convert("RGBA")
        for frame in anim["frames"]:
            x, y, w, h = frame["rect"]
            frame_meta_path = character / "animations" / state / "frames" / f"{int(frame['index']):03d}.json"
            frame_meta = json.loads(frame_meta_path.read_text(encoding="utf-8"))
            bx, by = frame_meta["world_anchors"]["brow"]
            px = bx - frame["pivot_world"][0] + frame["pivot_px"][0]
            py = by - frame["pivot_world"][1] + frame["pivot_px"][1]
            pictures.append((f"{state}_sheet.png frame {frame['index']}", sheet.crop((x, y, x + w, y + h)), (px, py)))
    return pictures


class CorePackFacesTest(unittest.TestCase):
    def test_every_front_picture_has_its_eyes(self) -> None:
        pictures = front_pictures(CHARACTER)
        names = {name for name, _, _ in pictures}
        for still in ("idle.png", "wander.png", "sit.png", "sleep.png", "happy.png"):
            self.assertIn(still, names, "the land view's fallback card pictures must be checked")
        self.assertGreaterEqual(len(pictures), 40)
        faceless = [f"{name} ({eye_pixels(image, brow)} eye pixels)" for name, image, brow in pictures if eye_pixels(image, brow) < MIN_EYE_PIXELS]
        self.assertEqual(
            faceless,
            [],
            "these pictures have no eyes under the brow; re-export them with the face baked in "
            "(tools/importers/export_runtime_character_sprites.py does by default)",
        )

    def test_a_blank_face_is_caught(self) -> None:
        name, image, brow = next(p for p in front_pictures(CHARACTER) if p[0] == "idle.png")
        self.assertGreaterEqual(eye_pixels(image, brow), MIN_EYE_PIXELS, name)
        # Paint the eye window over with the skin just above the brow, as a
        # picture exported without its face looks.
        blank = image.copy()
        skin = image.getpixel((brow[0], brow[1] - 2))
        for y in range(brow[1], brow[1] + EYE_ROWS):
            for x in range(brow[0] - EYE_HALF_WIDTH, brow[0] + EYE_HALF_WIDTH + 1):
                if blank.getpixel((x, y))[3] >= 128:
                    blank.putpixel((x, y), skin)
        self.assertLess(eye_pixels(blank, brow), MIN_EYE_PIXELS)


class ExportDefaultsTest(unittest.TestCase):
    def test_the_face_is_baked_in_by_default(self) -> None:
        parser = export_runtime_character_sprites._build_parser()
        self.assertTrue(parser.parse_args([]).bake_face)
        self.assertTrue(parser.parse_args(["--bake-face"]).bake_face)
        self.assertFalse(parser.parse_args(["--no-bake-face"]).bake_face)


if __name__ == "__main__":
    unittest.main()
