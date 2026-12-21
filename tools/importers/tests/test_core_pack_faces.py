"""The shipped character art has its face (land view row 1a).

The runtime draws only faces embedded in the art; it has no face overlay. The
core pack's pictures were once exported without the face layer, which left an
orange smudge where the eyes belong, in the land view's card and on the
desktop alike. These tests follow the pack the way the runtime does (the
manifest's sprites, the sheets its animation files name, the portable
fallback's picture), add every other picture in the character folder, and look
under the brow anchor of each picture that shows the buddy's front for the
reviewed eyes, pixel for pixel. Each picture must also be the one its render
metadata describes: a manifest entry shows its own pose, an animation plays its
pose's rendered frames in order, each a different picture, and each frame
stands on the floor line where the render put it. Run with:

    python -m unittest discover -s tools/importers/tests -v
"""

from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
import unittest
from collections import Counter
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
# The eye window: 21 px across, centred on the brow anchor, and the 10 rows under it,
# which hold the top of both eyes.
EYE_HALF_WIDTH = 10
EYE_ROWS = 10
# An eye's outline: drawn (alpha at least half) and darker than any skin tone.
DARK = 80
# The reviewed eyes (pack 1.0.1): the eye window as the idle picture shows it, a line per
# row under the brow and a character per pixel from 10 left of the brow to 10 right, with
# # for an eye's outline. Kept here rather than read from the pictures under test, so a
# face that slips in every picture alike is still caught. If the face changes on purpose,
# copy the new idle picture's window here once the new art is signed off.
_EYE_WINDOW = """
.....................
.....................
.....................
.....................
.....................
.....................
...................##
###.............#####
####..........######.
#.####.....######..#.
"""
REVIEWED_EYES = frozenset(
    (x - EYE_HALF_WIDTH, y) for y, row in enumerate(_EYE_WINDOW.split()) for x, cell in enumerate(row) if cell == "#"
)
# A front picture must show, under its brow, at least this many of the 32 reviewed eye
# pixels. Every shipped picture shows all 32 but the flying pose (31: the axe crosses
# one). Pictures without the face show at most 10, even moved up to 4 px off their
# metadata, so dark pixels that aren't the eyes, like the axe's outline, don't count.
MIN_EYE_PIXELS = 28

Picture = tuple[str, Image.Image, tuple[int, int]]


def eye_pattern(image: Image.Image, brow: tuple[int, int]) -> set[tuple[int, int]]:
    """Where the eye window under the brow at pixel `brow` is dark and drawn, relative to the brow."""
    bx, by = brow
    found: set[tuple[int, int]] = set()
    for dy in range(EYE_ROWS):
        for dx in range(-EYE_HALF_WIDTH, EYE_HALF_WIDTH + 1):
            x, y = bx + dx, by + dy
            if 0 <= x < image.width and 0 <= y < image.height:
                r, g, b, a = image.getpixel((x, y))
                if a >= 128 and max(r, g, b) < DARK:
                    found.add((dx, dy))
    return found


def eyes_shown(image: Image.Image, brow: tuple[int, int]) -> int:
    """How many of the reviewed eye pixels are dark under the brow at pixel `brow`."""
    return len(REVIEWED_EYES & eye_pattern(image, brow))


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
    must be the pose's rendered frames in order, each a different picture, each crop exactly
    the frame the metadata renders, and each pivot (where the runtime stands the frame) on
    the floor line."""
    data = json.loads(path.read_text(encoding="utf-8"))
    state = str(data["state"])
    action = POSES.get(state, {}).get("action")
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
    first_index_of: dict[tuple[tuple[int, int], bytes], int] = {}
    for frame in data["frames"]:
        index = int(frame["index"])
        name = f"{label} frame {index}"
        x, y, w, h = (int(v) for v in frame["rect"])
        crop = sheet.crop((x, y, x + w, y + h))
        # Every rendered frame of a pose differs, so a repeat means the animation stalls.
        same_as = first_index_of.setdefault((crop.size, crop.tobytes()), index)
        if same_as != index:
            problems.append(f"{name}: is the same picture as frame {same_as}")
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
        if (meta.get("action"), meta.get("frame")) != (action, index):
            problems.append(f"{name}: shows {meta.get('action')} frame {meta.get('frame')}, not {action} frame {index}")
        bounds = meta["frame_bounds_world"]
        left, top = bounds["left"], bounds["top"]
        # The exporter puts every pivot at x = 0 on the animation's floor line.
        if list(frame["pivot_px"]) != [-left, data["floor_world_ref"] - top] or (w, h) != (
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
    shown = [(name, eyes_shown(image, brow)) for name, image, brow in pictures]
    return [f"{name} ({count} of the {len(REVIEWED_EYES)} reviewed eye pixels)" for name, count in shown if count < MIN_EYE_PIXELS]


def _blank_face(image: Image.Image, brow: tuple[int, int]) -> Image.Image:
    """The picture with its eye window painted over in its skin, the window's commonest light
    colour, as a picture exported without its face looks there."""
    blank = image.copy()
    drawn = [
        (x, y)
        for y in range(max(brow[1], 0), min(brow[1] + EYE_ROWS, image.height))
        for x in range(max(brow[0] - EYE_HALF_WIDTH, 0), min(brow[0] + EYE_HALF_WIDTH + 1, image.width))
        if image.getpixel((x, y))[3] >= 128
    ]
    skin = Counter(image.getpixel(p) for p in drawn if max(image.getpixel(p)[:3]) >= DARK).most_common(1)[0][0]
    for p in drawn:
        blank.putpixel(p, skin)
    return blank


def _slip_face(image: Image.Image, brow: tuple[int, int], dx: int, dy: int) -> Image.Image:
    """The picture with what its eye window shows moved (dx, dy) px, as a face layer drawn
    off its place looks."""
    left, top = brow[0] - EYE_HALF_WIDTH, brow[1]
    window = image.crop((left, top, left + 2 * EYE_HALF_WIDTH + 1, top + EYE_ROWS))
    slipped = _blank_face(image, brow)
    slipped.alpha_composite(window, (left + dx, top + dy))
    return slipped


def _slip_file(png: Path, meta_path: Path, dx: int, dy: int) -> Image.Image:
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    bounds = meta["frame_bounds_world"]
    bx, by = meta["world_anchors"]["brow"]
    slipped = _slip_face(Image.open(png).convert("RGBA"), (bx - bounds["left"], by - bounds["top"]), dx, dy)
    slipped.save(png)
    return slipped


def _slip_every_face(pack: Path, dx: int, dy: int) -> None:
    """Moves the face (dx, dy) px in every picture in the pack: the stills, the rendered
    frames and the sheets alike, as an exporter that misplaced the face layer would."""
    character = pack / "character"
    for png in character.glob("*.png"):
        _slip_file(png, character / "meta" / f"{png.stem}.json", dx, dy)
    for anim in (character / "animations").glob("*.json"):
        data = json.loads(anim.read_text(encoding="utf-8"))
        sheet_path = _pack_file(pack, str(data["sheet"]), anim.name, [])
        assert sheet_path is not None
        sheet = Image.open(sheet_path).convert("RGBA")
        for frame in data["frames"]:
            png = anim.parent / str(data["state"]) / "frames" / f"{int(frame['index']):03d}.png"
            sheet.paste(_slip_file(png, png.with_suffix(".json"), dx, dy), (int(frame["rect"][0]), int(frame["rect"][1])))
        sheet.save(sheet_path)


class CorePackFacesTest(unittest.TestCase):
    def test_every_front_picture_has_its_eyes(self) -> None:
        pictures, problems = front_pictures(PACK)
        self.assertEqual(problems, [], "these pictures can't be checked")
        names = {name for name, _, _ in pictures}
        for state in ("idle", "wander", "sit", "sleep", "happy"):
            self.assertIn(f"{state} sprite", names, "the land view's fallback card pictures must be checked")
            self.assertIn(f"{state} animation frame 0", names, "the desktop's animations must be checked")
        self.assertGreaterEqual(len(pictures), 41)
        _, idle, idle_brow = next(p for p in pictures if p[0] == "idle sprite")
        self.assertEqual(eye_pattern(idle, idle_brow), REVIEWED_EYES, "the idle picture's eyes are not the reviewed ones")
        self.assertEqual(
            _faceless(pictures),
            [],
            "these pictures have no eyes under the brow; re-export them with the face baked in "
            "(tools/importers/export_runtime_character_sprites.py does by default)",
        )

    def test_a_blank_face_is_caught(self) -> None:
        pictures, _ = front_pictures(PACK)
        name, image, brow = next(p for p in pictures if p[0] == "idle sprite")
        self.assertGreaterEqual(eyes_shown(image, brow), MIN_EYE_PIXELS, name)
        self.assertLess(eyes_shown(_blank_face(image, brow), brow), MIN_EYE_PIXELS)

    def test_dark_pixels_that_are_not_eyes_do_not_count(self) -> None:
        # Faceless art once passed when something dark crossed the face: moved 3 px, the
        # flying pose's axe gave the window the 28 dark pixels a count asked for. Here a
        # dark stroke crosses a blank face: as many dark pixels as eyes, none of them eyes.
        pictures, _ = front_pictures(PACK)
        _, image, brow = next(p for p in pictures if p[0] == "idle sprite")
        crossed = _blank_face(image, brow)
        for dx in range(-EYE_HALF_WIDTH, EYE_HALF_WIDTH + 1):  # 2 px thick, corner to corner
            dy = (dx + EYE_HALF_WIDTH) * (EYE_ROWS - 2) // (2 * EYE_HALF_WIDTH)
            for thick in (0, 1):
                crossed.putpixel((brow[0] + dx, brow[1] + dy + thick), (20, 20, 20, 255))
        self.assertGreaterEqual(len(eye_pattern(crossed, brow)), MIN_EYE_PIXELS, "the stroke must be as dark as eyes")
        self.assertLess(eyes_shown(crossed, brow), MIN_EYE_PIXELS)

    def test_a_face_drawn_off_its_metadata_is_caught(self) -> None:
        # Moved under its render metadata, a picture's eyes are no longer under its brow.
        pictures, _ = front_pictures(PACK)
        _, image, brow = next(p for p in pictures if p[0] == "wander sprite")
        for sx in range(-4, 5):
            for sy in range(-4, 5):
                if (sx, sy) != (0, 0):
                    moved = Image.new("RGBA", image.size)
                    moved.paste(image, (sx, sy))
                    self.assertLess(eyes_shown(moved, brow), MIN_EYE_PIXELS, (sx, sy))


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

    def test_a_pivot_moved_with_its_world_point_is_caught(self) -> None:
        # Moved together, the two pivot fields still agree, but the frame jumps: frame 1
        # sideways, frame 2 off the floor line.
        def move(data: dict[str, Any]) -> None:
            for index, axis, step in ((1, 0, 20), (2, 1, 4)):
                frame = data["frames"][index]
                frame["pivot_world"][axis] += step
                frame["pivot_px"][axis] += step

        self._edit_json("character/animations/wander.json", move)
        _, problems = front_pictures(self.pack)
        self.assertEqual(problems, [f"wander animation frame {i}: its pivot or size differs from its render metadata" for i in (1, 2)])

    def test_another_poses_animation_under_its_name_is_caught(self) -> None:
        # The whole sleep animation copied in as sit's: file, sheet and rendered frames.
        animations = self.pack / "character" / "animations"
        shutil.rmtree(animations / "sit")
        shutil.copytree(animations / "sleep", animations / "sit")
        shutil.copy2(animations / "sleep_sheet.png", animations / "sit_sheet.png")
        sleep = json.loads((animations / "sleep.json").read_text(encoding="utf-8"))
        sleep.update(state="sit", sheet="character/animations/sit_sheet.png")
        (animations / "sit.json").write_text(json.dumps(sleep), encoding="utf-8")
        _, problems = front_pictures(self.pack)
        self.assertEqual(problems, ["sit animation frame 0: shows prone frame 0, not sit frame 0"])

    def test_a_frame_rendered_out_of_turn_is_caught(self) -> None:
        def renumber(meta: dict[str, Any]) -> None:
            meta["frame"] = 0

        self._edit_json("character/animations/idle/frames/001.json", renumber)
        _, problems = front_pictures(self.pack)
        self.assertEqual(problems, ["idle animation frame 1: shows stand1 frame 0, not stand1 frame 1"])

    def test_a_face_slipped_in_every_picture_is_caught(self) -> None:
        # Codex moved the face 2 px in all 52 pictures, the idle picture included. While the
        # eyes to look for came from the idle picture, they moved with it and all passed.
        for dx, dy in ((2, 0), (-1, 0), (0, 1)):
            with self.subTest(slip=(dx, dy)):
                pack = Path(self._tmp.name) / f"slipped_{dx}_{dy}"
                shutil.copytree(self.pack, pack)
                _slip_every_face(pack, dx, dy)
                pictures, problems = front_pictures(pack)
                self.assertEqual(problems, [])
                self.assertEqual(len(_faceless(pictures)), len(pictures))

    def test_a_frozen_animation_is_caught(self) -> None:
        # Codex froze the happy animation: frames 1 and 2 replaced by frame 0, in the sheet
        # and the rendered frames alike, with their metadata kept.
        anim = self.pack / "character/animations/happy.json"
        data = json.loads(anim.read_text(encoding="utf-8"))
        sheet_path = _pack_file(self.pack, str(data["sheet"]), "happy sheet", [])
        assert sheet_path is not None
        sheet = Image.open(sheet_path).convert("RGBA")
        frames_dir = anim.parent / "happy" / "frames"
        first = Image.open(frames_dir / "000.png").convert("RGBA")
        for frame in data["frames"][1:3]:
            x, y, w, h = (int(v) for v in frame["rect"])
            self.assertEqual((w, h), first.size, "this test needs frames of one size")
            first.save(frames_dir / f"{int(frame['index']):03d}.png")
            sheet.paste(first, (x, y))
        sheet.save(sheet_path)
        _, problems = front_pictures(self.pack)
        self.assertEqual(
            problems,
            ["happy animation frame 1: is the same picture as frame 0", "happy animation frame 2: is the same picture as frame 0"],
        )


class ExportDefaultsTest(unittest.TestCase):
    def test_the_face_is_baked_in_by_default(self) -> None:
        parser = export_runtime_character_sprites._build_parser()
        self.assertTrue(parser.parse_args([]).bake_face)
        self.assertTrue(parser.parse_args(["--bake-face"]).bake_face)
        self.assertFalse(parser.parse_args(["--no-bake-face"]).bake_face)


if __name__ == "__main__":
    unittest.main()
