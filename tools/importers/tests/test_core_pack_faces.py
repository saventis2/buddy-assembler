"""The shipped character art has its face (land view row 1a).

The runtime draws only faces embedded in the art; it has no face overlay. The
core pack's pictures were once exported without the face layer, which left an
orange smudge where the eyes belong, in the land view's card and on the
desktop alike. These tests follow the pack the way the runtime does (the
manifest's sprites, the sheets its animation files name, the portable
fallback's picture), add every other picture in the character folder, and look
for the eyes' dark outline just under the brow anchor of each picture that
shows the buddy's front. Each picture must also be the one its render metadata
describes: a manifest entry shows its own pose, an animation plays its rendered
frames in order, and each frame's pivot is where the render put it. Run with:

    python -m unittest discover -s tools/importers/tests -v
"""

from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path, PurePosixPath
from typing import Any, Callable

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import export_runtime_character_sprites  # noqa: E402

RUNTIME = Path(__file__).resolve().parents[3] / "apps" / "runtime-godot"
PACK = RUNTIME / "content" / "core_pack"
FALLBACK_SCRIPT = RUNTIME / "scripts" / "visual" / "portable_buddy_fallback.gd"
PACK_RES = "res://content/core_pack/"
# The action and key frame the exporter renders for each pose.
POSES = export_runtime_character_sprites.STATE_CONFIGS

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

Picture = tuple[str, Image.Image, tuple[int, int]]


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


def _file_name(path: str) -> str:
    """The file name in a path written on any system."""
    return re.split(r"[\\/]", path)[-1]


def _pack_file(pack: Path, ref: str, what: str, problems: list[str]) -> Path | None:
    """The file a pack reference names, resolved as the runtime does: relative to the
    pack, or a res:// path inside it. Anything else can't be checked, so it's a problem."""
    if ref.startswith(PACK_RES):
        ref = ref[len(PACK_RES) :]
    parts = PurePosixPath(ref).parts
    if ref == "" or "://" in ref or ref.startswith("/") or re.match(r"^[A-Za-z]:", ref) or ".." in parts:
        problems.append(f"{what}: {ref!r} is not a file in the core pack")
        return None
    path = pack.joinpath(*parts)
    if not path.is_file():
        problems.append(f"{what}: {ref!r} is not a file in the core pack")
        return None
    return path


def _still(pack: Path, path: Path, label: str, problems: list[str]) -> Picture | None:
    """A still picture, placed by its own render metadata."""
    meta_path = path.parent / "meta" / f"{path.stem}.json"
    if not meta_path.is_file():
        problems.append(f"{label}: {path.relative_to(pack).as_posix()} has no render metadata")
        return None
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    bounds = meta["frame_bounds_world"]
    image = Image.open(path).convert("RGBA")
    if _file_name(str(meta["output_png"])) != path.name or image.size != (
        bounds["right"] - bounds["left"],
        bounds["bottom"] - bounds["top"],
    ):
        problems.append(f"{label}: {path.relative_to(pack).as_posix()} is not the picture its metadata renders")
        return None
    bx, by = meta["world_anchors"]["brow"]
    return (label, image, (bx - bounds["left"], by - bounds["top"]))


def _check_pose(path: Path, state: str, problems: list[str]) -> None:
    """A manifest sprite must show its own pose: the action and key frame the exporter
    renders for it, as the picture's render metadata records. Checked for each entry,
    so two entries can share a picture only if it shows both poses."""
    meta_path = path.parent / "meta" / f"{path.stem}.json"
    if not meta_path.is_file():
        return  # _still reports the missing metadata
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    pose = POSES.get(state, {})
    if (meta.get("action"), meta.get("frame")) != (pose.get("action"), pose.get("key_frame")):
        problems.append(f"{state} sprite: {path.name} shows {meta.get('action')} frame {meta.get('frame')}, not the {state} pose")


def _sheet_frames(pack: Path, path: Path, label: str, problems: list[str]) -> list[Picture]:
    """Each frame of the sheet an animation file names, as the runtime crops it, placed by
    that frame's render metadata. The runtime plays the frames in the order listed, so they
    must be the rendered frames in order, each crop exactly the frame the metadata renders."""
    data = json.loads(path.read_text(encoding="utf-8"))
    state = str(data["state"])
    sheet_path = _pack_file(pack, str(data.get("sheet", "")), f"{label} sheet", problems)
    if sheet_path is None:
        return []
    sheet = Image.open(sheet_path).convert("RGBA")
    if list(sheet.size) != list(data["sheet_size"]):
        problems.append(f"{label}: its sheet {sheet_path.name} is {list(sheet.size)}, not the {data['sheet_size']} it declares")
    frames_dir = path.parent / state / "frames"
    indices = [frame.get("index") for frame in data["frames"]]
    rendered_count = len(list(frames_dir.glob("*.png")))
    if indices != list(range(rendered_count)) or data.get("frame_count") != len(indices):
        problems.append(
            f"{label}: plays frames {indices} (frame_count {data.get('frame_count')}), "
            f"not its {rendered_count} rendered frames in order"
        )
    pictures: list[Picture] = []
    for frame in data["frames"]:
        index = int(frame["index"])
        name = f"{label} frame {index}"
        x, y, w, h = (int(v) for v in frame["rect"])
        crop = sheet.crop((x, y, x + w, y + h))
        rendered_png = frames_dir / f"{index:03d}.png"
        rendered_json = frames_dir / f"{index:03d}.json"
        if not rendered_png.is_file() or not rendered_json.is_file():
            problems.append(f"{name}: no rendered frame at {rendered_png.relative_to(pack).as_posix()}")
            continue
        rendered = Image.open(rendered_png).convert("RGBA")
        inside = x >= 0 and y >= 0 and x + w <= sheet.width and y + h <= sheet.height
        if not inside or rendered.size != crop.size or rendered.tobytes() != crop.tobytes():
            problems.append(f"{name}: the sheet's frame is not the frame its metadata renders")
        meta = json.loads(rendered_json.read_text(encoding="utf-8"))
        bounds = meta["frame_bounds_world"]
        left, top = bounds["left"], bounds["top"]
        pivot_world = frame["pivot_world"]
        if list(frame["pivot_px"]) != [pivot_world[0] - left, pivot_world[1] - top] or (w, h) != (
            bounds["right"] - left,
            bounds["bottom"] - top,
        ):
            problems.append(f"{name}: its pivot or size differs from its render metadata")
        # The eyes are found from the render metadata alone, so a wrong pivot can't move the window.
        bx, by = meta["world_anchors"]["brow"]
        pictures.append((name, crop, (bx - left, by - top)))
    return pictures


def front_pictures(pack: Path, fallback_script: Path = FALLBACK_SCRIPT) -> tuple[list[Picture], list[str]]:
    """Every picture of the buddy's front in the pack, and anything that can't be checked.

    First what the runtime shows: the manifest's still sprites, the sheets its animation
    files name, and the portable fallback's picture. These are checked even if they show
    a back view, since they stand for front-facing poses, and each manifest entry must
    show its own pose. Then every other still and animation in the character folder,
    leaving out the back views.
    """
    problems: list[str] = []
    visual = json.loads((pack / "manifest.json").read_text(encoding="utf-8"))["visual"]
    stills: dict[Path, tuple[str, bool]] = {}
    animations: dict[Path, tuple[str, bool]] = {}
    for state, ref in visual["sprites"].items():
        if state not in BACK_VIEWS:
            found = _pack_file(pack, str(ref), f"manifest sprite {state}", problems)
            if found is not None:
                _check_pose(found, state, problems)
                stills.setdefault(found, (f"{state} sprite", True))
    fallback = re.search(r'FALLBACK_TEXTURE_PATH\s*:?=\s*"([^"]*)"', fallback_script.read_text(encoding="utf-8"))
    if fallback is None:
        problems.append(f"{fallback_script.name}: no FALLBACK_TEXTURE_PATH")
    else:
        found = _pack_file(pack, fallback.group(1), "portable fallback", problems)
        if found is not None:
            stills.setdefault(found, ("portable fallback", True))
    for state, ref in visual["animations"].items():
        if state not in BACK_VIEWS:
            found = _pack_file(pack, str(ref), f"manifest animation {state}", problems)
            if found is not None:
                plays = json.loads(found.read_text(encoding="utf-8")).get("state")
                if plays != state:
                    problems.append(f"{state} animation: {found.name} is the {plays} animation")
                animations.setdefault(found, (f"{state} animation", True))
    character = pack / "character"
    for png in sorted(character.glob("*.png")):
        stills.setdefault(png, (png.name, False))
    for anim in sorted((character / "animations").glob("*.json")):
        animations.setdefault(anim, (anim.name, False))

    pictures: list[Picture] = []
    for path, (label, shown) in stills.items():
        if shown or path.stem not in BACK_VIEWS:
            still = _still(pack, path, label, problems)
            if still is not None:
                pictures.append(still)
    for path, (label, shown) in animations.items():
        state = str(json.loads(path.read_text(encoding="utf-8")).get("state", ""))
        if shown or state not in BACK_VIEWS:
            pictures.extend(_sheet_frames(pack, path, label, problems))
    return pictures, problems


def _faceless(pictures: list[Picture]) -> list[str]:
    return [f"{name} ({eye_pixels(image, brow)} eye pixels)" for name, image, brow in pictures if eye_pixels(image, brow) < MIN_EYE_PIXELS]


class CorePackFacesTest(unittest.TestCase):
    def test_every_front_picture_has_its_eyes(self) -> None:
        pictures, problems = front_pictures(PACK)
        self.assertEqual(problems, [], "these pictures can't be checked")
        names = {name for name, _, _ in pictures}
        for state in ("idle", "wander", "sit", "sleep", "happy"):
            self.assertIn(f"{state} sprite", names, "the land view's fallback card pictures must be checked")
            self.assertIn(f"{state} animation frame 0", names, "the desktop's animations must be checked")
        self.assertGreaterEqual(len(pictures), 41)
        self.assertEqual(
            _faceless(pictures),
            [],
            "these pictures have no eyes under the brow; re-export them with the face baked in "
            "(tools/importers/export_runtime_character_sprites.py does by default)",
        )

    def test_a_blank_face_is_caught(self) -> None:
        pictures, _ = front_pictures(PACK)
        name, image, brow = next(p for p in pictures if p[0] == "idle sprite")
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


class PackReferencesTest(unittest.TestCase):
    """The checks follow what the runtime loads, so a swapped reference can't hide a picture."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.pack = Path(self._tmp.name) / "core_pack"
        shutil.copytree(PACK / "character", self.pack / "character")
        shutil.copy2(PACK / "manifest.json", self.pack / "manifest.json")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _edit_json(self, relative: str, edit: Callable[[dict[str, Any]], None]) -> None:
        path = self.pack / relative
        data = json.loads(path.read_text(encoding="utf-8"))
        edit(data)
        path.write_text(json.dumps(data), encoding="utf-8")

    def test_the_copy_passes(self) -> None:
        pictures, problems = front_pictures(self.pack)
        self.assertEqual(problems, [])
        self.assertEqual(_faceless(pictures), [])

    def test_an_animation_naming_another_sheet_is_caught(self) -> None:
        idle = json.loads((self.pack / "character/animations/idle.json").read_text(encoding="utf-8"))

        def swap(data: dict[str, Any]) -> None:
            data["sheet"] = idle["sheet"]

        self._edit_json("character/animations/sit.json", swap)
        _, problems = front_pictures(self.pack)
        sit = json.loads((self.pack / "character/animations/sit.json").read_text(encoding="utf-8"))
        self.assertIn(
            f"sit animation: its sheet idle_sheet.png is {idle['sheet_size']}, not the {sit['sheet_size']} it declares",
            problems,
        )

        def also_its_size(data: dict[str, Any]) -> None:
            data["sheet_size"] = idle["sheet_size"]

        self._edit_json("character/animations/sit.json", also_its_size)
        _, problems = front_pictures(self.pack)
        self.assertIn("sit animation frame 0: the sheet's frame is not the frame its metadata renders", problems)

    def test_a_sprite_with_no_render_metadata_is_caught(self) -> None:
        shutil.copy2(self.pack / "character/sit.png", self.pack / "character/sit_copy.png")

        def point_at_copy(data: dict[str, Any]) -> None:
            data["visual"]["sprites"]["sit"] = "character/sit_copy.png"

        self._edit_json("manifest.json", point_at_copy)
        _, problems = front_pictures(self.pack)
        self.assertIn("sit sprite: character/sit_copy.png has no render metadata", problems)

        # With metadata copied from another picture, it's still not that picture's.
        shutil.copy2(self.pack / "character/meta/sit.json", self.pack / "character/meta/sit_copy.json")
        _, problems = front_pictures(self.pack)
        self.assertIn("sit sprite: character/sit_copy.png is not the picture its metadata renders", problems)

    def test_a_picture_swapped_under_its_metadata_is_caught(self) -> None:
        shutil.copy2(self.pack / "character/idle.png", self.pack / "character/sit.png")
        _, problems = front_pictures(self.pack)
        self.assertIn("sit sprite: character/sit.png is not the picture its metadata renders", problems)

    def test_the_portable_fallback_picture_is_checked(self) -> None:
        script = self.pack / "portable_buddy_fallback.gd"
        script.write_text('const FALLBACK_TEXTURE_PATH := "res://content/core_pack/character/climb.png"\n', encoding="utf-8")
        pictures, problems = front_pictures(self.pack, script)
        self.assertEqual(problems, [])
        self.assertIn("portable fallback", " ".join(_faceless(pictures)))
        script.write_text("const SOMETHING_ELSE := 1\n", encoding="utf-8")
        _, problems = front_pictures(self.pack, script)
        self.assertIn("portable_buddy_fallback.gd: no FALLBACK_TEXTURE_PATH", problems)

    def test_a_picture_outside_the_pack_is_caught(self) -> None:
        def point_outside(data: dict[str, Any]) -> None:
            data["visual"]["sprites"]["sit"] = "res://content/other_pack/character/sit.png"
            data["visual"]["animations"]["wander"] = "../core_pack/character/animations/wander.json"

        self._edit_json("manifest.json", point_outside)
        _, problems = front_pictures(self.pack)
        self.assertTrue(any(p.startswith("manifest sprite sit") for p in problems), problems)
        self.assertTrue(any(p.startswith("manifest animation wander") for p in problems), problems)

    def test_a_back_view_standing_in_for_a_front_pose_is_caught(self) -> None:
        def show_the_back(data: dict[str, Any]) -> None:
            data["visual"]["sprites"]["idle"] = "character/climb.png"

        self._edit_json("manifest.json", show_the_back)
        pictures, problems = front_pictures(self.pack)
        self.assertEqual(problems, ["idle sprite: climb.png shows ladder frame 0, not the idle pose"])
        self.assertIn("idle sprite", " ".join(_faceless(pictures)))

    def test_swapped_poses_are_caught(self) -> None:
        # Every face is fine here; only the poses are wrong.
        def swap(data: dict[str, Any]) -> None:
            for kind in ("sprites", "animations"):
                refs = data["visual"][kind]
                refs["sit"], refs["sleep"] = refs["sleep"], refs["sit"]
            # The same walk, but the visitor's picture is its second frame.
            data["visual"]["sprites"]["visitor"] = "character/wander.png"

        self._edit_json("manifest.json", swap)
        pictures, problems = front_pictures(self.pack)
        self.assertEqual(
            sorted(problems),
            [
                "sit animation: sleep.json is the sleep animation",
                "sit sprite: sleep.png shows prone frame 0, not the sit pose",
                "sleep animation: sit.json is the sit animation",
                "sleep sprite: sit.png shows sit frame 0, not the sleep pose",
                "visitor sprite: wander.png shows walk1 frame 0, not the visitor pose",
            ],
        )
        self.assertEqual(_faceless(pictures), [])

    def test_frames_played_out_of_order_are_caught(self) -> None:
        frames = json.loads((self.pack / "character/animations/idle.json").read_text(encoding="utf-8"))["frames"]
        for wrong in (
            [frames[0], frames[0], frames[2]],  # one frame twice, another never
            frames[::-1],  # backwards
            frames + [frames[0]],  # one frame too many
            frames[:2],  # one frame missing
        ):

            def play(data: dict[str, Any], wrong: list[Any] = wrong) -> None:
                data["frames"] = wrong
                data["frame_count"] = len(wrong)

            self._edit_json("character/animations/idle.json", play)
            _, problems = front_pictures(self.pack)
            indices = [frame["index"] for frame in wrong]
            self.assertIn(
                f"idle animation: plays frames {indices} (frame_count {len(wrong)}), not its 3 rendered frames in order",
                problems,
            )

        # The runtime ignores the count, but it must still match.
        def miscount(data: dict[str, Any]) -> None:
            data["frames"] = frames
            data["frame_count"] = 2

        self._edit_json("character/animations/idle.json", miscount)
        _, problems = front_pictures(self.pack)
        self.assertEqual(problems, ["idle animation: plays frames [0, 1, 2] (frame_count 2), not its 3 rendered frames in order"])

    def test_a_wrong_pivot_cannot_move_the_eye_window(self) -> None:
        # The old faceless flying frames passed with each pivot moved 3 px across:
        # the window then counted the axe's dark outline as eyes.
        before = {name: brow for name, _, brow in front_pictures(self.pack)[0] if name.startswith("fly.json")}

        def shift(data: dict[str, Any]) -> None:
            for frame in data["frames"]:
                frame["pivot_px"][0] += 3

        self._edit_json("character/animations/fly.json", shift)
        pictures, problems = front_pictures(self.pack)
        self.assertEqual(problems, [f"fly.json frame {i}: its pivot or size differs from its render metadata" for i in (0, 1)])
        self.assertEqual({name: brow for name, _, brow in pictures if name.startswith("fly.json")}, before)

    def test_a_frame_its_metadata_does_not_fit_is_caught(self) -> None:
        def widen(meta: dict[str, Any]) -> None:
            meta["frame_bounds_world"]["right"] += 1

        self._edit_json("character/animations/fly/frames/000.json", widen)
        _, problems = front_pictures(self.pack)
        self.assertEqual(problems, ["fly.json frame 0: its pivot or size differs from its render metadata"])


class ExportDefaultsTest(unittest.TestCase):
    def test_the_face_is_baked_in_by_default(self) -> None:
        parser = export_runtime_character_sprites._build_parser()
        self.assertTrue(parser.parse_args([]).bake_face)
        self.assertTrue(parser.parse_args(["--bake-face"]).bake_face)
        self.assertFalse(parser.parse_args(["--no-bake-face"]).bake_face)


if __name__ == "__main__":
    unittest.main()
