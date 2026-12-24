"""The shipped character art has its face (land view row 1a).

The runtime draws only faces embedded in the art; it has no face overlay. The
core pack's pictures were once exported without the face layer, which left an
orange smudge where the eyes belong, in the land view's card and on the
desktop alike. These tests follow the pack the way the runtime does (the
manifest's sprites, the sheets its animation files name, the portable
fallback's picture), add every other picture in the character folder, and look
under the brow anchor of each picture that shows the buddy's front for its
pose's reviewed face. Each picture must also be the one its render metadata
describes: a manifest entry shows its own pose and expression, an animation
plays its pose's rendered frames in order, each a different picture, and each
frame stands on the floor line where the render put it. Run with:

    python -m unittest discover -s tools/importers/tests -v
"""

from __future__ import annotations

import contextlib
import io
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path, PurePosixPath
from typing import Any, Callable
from unittest import mock

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import export_runtime_character_sprites  # noqa: E402

RUNTIME = Path(__file__).resolve().parents[3] / "apps" / "runtime-godot"
PACK = RUNTIME / "content" / "core_pack"
FALLBACK_SCRIPT = RUNTIME / "scripts" / "visual" / "portable_buddy_fallback.gd"
PACK_RES = "res://content/core_pack/"
# The action, key frame and face expression the exporter renders for each pose.
POSES = export_runtime_character_sprites.STATE_CONFIGS

# Poses that show the buddy's back, so no face.
BACK_VIEWS = {"climb"}
# The face window, a box around the brow anchor, big enough for the largest expression (the
# heart eyes): 27 px across, rows 1 to 22 under the brow.
FACE_WINDOW = (-13, 1, 14, 23)

Face = tuple[str, ...]


def _parse_faces(drawings: str) -> dict[str, Face]:
    """Each face window in `drawings`, by the pose named above it."""
    faces: dict[str, Face] = {}
    for block in drawings.strip().split("\n\n"):
        poses, *rows = [line.split() for line in block.splitlines()]
        faces.update(zip(poses, zip(*rows)))
    return faces


# The reviewed faces (pack 1.0.2): the face window as each pose's pictures show it, drawn as
# face_shown draws it. A * is a pixel that differs between those pictures, where the axe, an
# arm or the collar passes, so it isn't checked. The poses not drawn here show the standing
# pose's face. Flying does too, with the axe across it. Kept here rather than read from the
# pictures under test, so a face that changes or slips in every picture alike is still
# caught. If a face changes on purpose, copy its new window here once the new art is signed
# off (the failing test prints it).
REVIEWED_FACES = _parse_faces("""
idle                         fly                          sleep
rrw.......................r  rrw...........#w....###....  rrw.......................r
rr........................r  rr............#w...#..#..w.  rr........................r
#..........................  #..............#w..#..#....  #..........................
...........................  ...............#w..#...#...  ...........................
#..........................  #...............#.#....#..#  #..........................
.##...................####.  .##..............##...##..#  .##...................####.
..####.............######..  ..####.............####..#.  ..####.............#####...
##.####..........######..#.  ##.####..........######..#.  ##..###..........####......
##.#w####.....######rr#..#.  ##.#w####.....######rr#..#.  ww##..###.....####.........
##w#r#r##......###w#r.#ww#.  ##w#r#r##......###w#r#...#.  ..ww#...................#..
.#w#r..#.........#rr..#ww#.  .#w#r..#.........#rr.#..##.  ....w#...............###...
.##w###ww......#ww####ww#..  .##w###ww......#ww####..#..  ......###.......#####......
.#.#wwww#.......#wwwwww#...  .#.#wwww#.......#wwww####..  ......#....................
..#.####.........######....  ..#.####.........#####.#...  .######...............#####
#.#........................  #.#.................##.#...  #.#..................#.....
?##........................  ?##.................##.#...  ###.................#......
**#........................  ??#.................##.#...  .##................#.......
***#......................#  ???#...............##.#...#  ...#################.......
****#......##...........##*  ????#......##......##.#.##?  ...........#.......#.......
*****##...*********...##***  ?????##............#####???  w..........#########.......
*******##**..******###*****  ???????##.........#...##???  ...#################.......
*********#*****************  ?????????#########......#??  .##....###########..#......

happy                        gift                         visitor
rrw.......................r  rrw.##.............###....r  rrw.......................r
rr........................r  rr........................r  rr........................r
#..........................  #..........................  #..........................
...........................  ...........................  ...........................
###...................####.  #..#####..........######...  #..........................
..####.............#####...  ..#wwww.#........#wwwww.#..  ......................####.
....###..........####......  .#wwwwww.#......#wwwwwww.#.  .##................######..
#.....###.....####.........  ##wrrwrr.#.....#wwrrwrrrw.#  #.####...........######..#.
#...##..............####...  #wwrrrrrw.#....#wwrrrrrrw.#  #...###.......######rr#..#.
#..#..#...........##....#..  #wwrrrrrw.#....#wwrrrrrrw.#  #..######......###w#r.#ww#.
.#.#...#.........#.......#.  #wwwrrr...#....#wwwrrrrww.#  .##...##.........#rr..#ww#.
.#......#.......#..........  .#wwwr.w.#.....#wwwwrrwww.#  .########......#ww####ww#..
.#.........................  .#wwwwww.#......#wwwwwww.#.  .#.....##.......#wwwwww#...
..#........................  ..#wwww.#........#wwwww.#..  ..#..............######....
#*#...##############.......  #*######..........######...  #.#........................
*****..#wwwwwww....#.......  *****....#######...........  ?##........................
******.####rrrrrrrr#.......  ******...#rrrrrr#..........  ??#..........#.............
*******.###rrrrrrr#.......#  *******..#rrrrrr#.........#  **?#.....#####............#
********.##rrrrr##......##?  ********.#rrrrrr#.......##?  ***?#...................##?
*******.*..#####......##???  *******.*#rrrrrr#.....##???  ****?##...............##???
********#.........######???  ********#.#rrrr#..######???  *******##.........####?????
....*****#########.ww..*#??  ....*****#########.ww..*#??  *********#########ww.*#****
""")

# A picture's name in the messages, its pose, the picture and the brow's pixel in it.
Picture = tuple[str, str, Image.Image, tuple[int, int]]


def reviewed_face(pose: str) -> Face:
    return REVIEWED_FACES.get(pose, REVIEWED_FACES["idle"])


def face_box(brow: tuple[int, int]) -> tuple[int, int, int, int]:
    """The face window's box in a picture whose brow is at pixel `brow`."""
    (bx, by), (left, top, right, bottom) = brow, FACE_WINDOW
    return (bx + left, by + top, bx + right, by + bottom)


def face_shown(image: Image.Image, brow: tuple[int, int]) -> Face:
    """The face window under the brow at pixel `brow`, a character per pixel: # dark (darker
    than any skin tone), r red, w white, . any other colour, and ? for a pixel that isn't
    fully drawn or isn't in the picture."""
    window = image.crop(face_box(brow))

    def drawn(x: int, y: int) -> str:
        r, g, b, a = window.getpixel((x, y))
        if a < 255:
            return "?"
        if max(r, g, b) < 80:
            return "#"
        if r > 2 * max(g, b):
            return "r"
        return "w" if min(r, g, b) >= 235 else "."

    return tuple("".join(drawn(x, y) for x in range(window.width)) for y in range(window.height))


def is_face(shown: Face, reviewed: Face) -> bool:
    """Whether a picture shows a reviewed face, pixel for pixel but for the ones marked *."""
    return all(want in ("*", got) for got, want in zip("".join(shown), "".join(reviewed), strict=True))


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


def _described(action: Any, frame: Any, face: tuple[Any, Any]) -> str:
    expression, face_frame = face
    return f"{action} frame {frame} ({expression} face{'' if face_frame is None else f' {face_frame}'})"


def _shown(meta: dict[str, Any]) -> str:
    """The pose and expression a picture shows, by its render metadata."""
    face = next(row for row in meta["action_resolution"] if row["asset_kind"] == "face")
    return _described(meta["action"], meta["frame"], (face["selected_action"], face["selected_frame"]))


def _expected(state: str, frame: Any) -> str:
    """What a frame of a pose must show, by what the exporter renders for it."""
    pose = POSES.get(state, {})
    return _described(pose.get("action"), frame, pose.get("face", ("default", None)))


def _still(pack: Path, path: Path, label: str, pose: str, problems: list[str]) -> Picture | None:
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
    return (label, pose, image, (bx - bounds["left"], by - bounds["top"]))


def _check_pose(path: Path, state: str, problems: list[str]) -> None:
    """A manifest sprite must show its own pose: the action, key frame and expression the
    exporter renders for it, as the picture's render metadata records. Checked for each
    entry, so two entries can share a picture only if it shows both poses."""
    meta_path = path.parent / "meta" / f"{path.stem}.json"
    if not meta_path.is_file():
        return  # _still reports the missing metadata
    shown = _shown(json.loads(meta_path.read_text(encoding="utf-8")))
    expected = _expected(state, POSES.get(state, {}).get("key_frame"))
    if shown != expected:
        problems.append(f"{state} sprite: {path.name} shows {shown}, not {expected}")


def _sheet_frames(pack: Path, path: Path, label: str, problems: list[str]) -> list[Picture]:
    """Each frame of the sheet an animation file names, as the runtime crops it, placed by
    that frame's render metadata. The runtime plays the frames in the order listed, so they
    must be the pose's rendered frames in order, each a different picture, each crop exactly
    the frame the metadata renders, and each pivot (where the runtime stands the frame) on
    the floor line."""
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
        if _shown(meta) != _expected(state, index):
            problems.append(f"{name}: shows {_shown(meta)}, not {_expected(state, index)}")
        bounds = meta["frame_bounds_world"]
        left, top = bounds["left"], bounds["top"]
        # The exporter puts every pivot at x = 0 on the animation's floor line.
        if list(frame["pivot_px"]) != [-left, data["floor_world_ref"] - top] or (w, h) != (
            bounds["right"] - left,
            bounds["bottom"] - top,
        ):
            problems.append(f"{name}: its pivot or size differs from its render metadata")
        # The face is found from the render metadata alone, so a wrong pivot can't move the window.
        bx, by = meta["world_anchors"]["brow"]
        pictures.append((name, state, crop, (bx - left, by - top)))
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
    stills: dict[Path, tuple[str, str, bool]] = {}
    animations: dict[Path, tuple[str, bool]] = {}
    for state, ref in visual["sprites"].items():
        if state not in BACK_VIEWS:
            found = _pack_file(pack, str(ref), f"manifest sprite {state}", problems)
            if found is not None:
                _check_pose(found, state, problems)
                stills.setdefault(found, (f"{state} sprite", state, True))
    fallback = re.search(r'FALLBACK_TEXTURE_PATH\s*:?=\s*"([^"]*)"', fallback_script.read_text(encoding="utf-8"))
    if fallback is None:
        problems.append(f"{fallback_script.name}: no FALLBACK_TEXTURE_PATH")
    else:
        found = _pack_file(pack, fallback.group(1), "portable fallback", problems)
        if found is not None:
            stills.setdefault(found, ("portable fallback", found.stem, True))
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
        stills.setdefault(png, (png.name, png.stem, False))
    for anim in sorted((character / "animations").glob("*.json")):
        animations.setdefault(anim, (anim.name, False))

    pictures: list[Picture] = []
    for path, (label, pose, shown) in stills.items():
        if shown or path.stem not in BACK_VIEWS:
            still = _still(pack, path, label, pose, problems)
            if still is not None:
                pictures.append(still)
    for path, (label, shown) in animations.items():
        state = str(json.loads(path.read_text(encoding="utf-8")).get("state", ""))
        if shown or state not in BACK_VIEWS:
            pictures.extend(_sheet_frames(pack, path, label, problems))
    return pictures, problems


def _wrong_faces(pictures: list[Picture]) -> dict[str, str]:
    """The pictures that don't show their pose's reviewed face, with what they show."""
    shown = {name: (pose, face_shown(image, brow)) for name, pose, image, brow in pictures}
    return {name: "\n".join(face) for name, (pose, face) in shown.items() if not is_face(face, reviewed_face(pose))}


def _paint_skin(image: Image.Image, brow: tuple[int, int], from_row: int = 0) -> Image.Image:
    """The picture with its face window, from a row of it down, painted in the window's
    commonest light colour, as a picture exported without its face looks there."""
    left, top, right, bottom = face_box(brow)
    colours = image.crop((left, top, right, bottom)).getcolors(maxcolors=image.width * image.height) or []
    painted = image.copy()
    painted.paste(max((count, colour) for count, colour in colours if max(colour[:3]) >= 80)[1], (left, top + from_row, right, bottom))
    return painted


class CorePackFacesTest(unittest.TestCase):
    def test_every_front_picture_shows_its_poses_face(self) -> None:
        pictures, problems = front_pictures(PACK)
        self.assertEqual(problems, [], "these pictures can't be checked")
        names = {name for name, *_ in pictures}
        for state in ("idle", "wander", "sit", "sleep", "happy"):
            self.assertIn(f"{state} sprite", names, "the land view's fallback card pictures must be checked")
            self.assertIn(f"{state} animation frame 0", names, "the desktop's animations must be checked")
        self.assertGreaterEqual(len(pictures), 41)
        wrong = _wrong_faces(pictures)
        self.assertFalse(
            wrong,
            "these pictures don't show their pose's reviewed face; re-export them with "
            "tools/importers/export_runtime_character_sprites.py, which draws each pose's expression:\n"
            + "\n".join(f"{name}:\n{face}" for name, face in wrong.items()),
        )

    def test_a_blank_face_is_caught(self) -> None:
        for name, pose, image, brow in front_pictures(PACK)[0]:
            self.assertFalse(is_face(face_shown(_paint_skin(image, brow), brow), reviewed_face(pose)), name)

    def test_a_face_without_its_lower_half_is_caught(self) -> None:
        # Codex blanked the mouths and the hearts' rims, below the eyes, and nothing noticed.
        for name, pose, image, brow in front_pictures(PACK)[0]:
            self.assertFalse(is_face(face_shown(_paint_skin(image, brow, 14), brow), reviewed_face(pose)), name)

    def test_a_face_in_the_wrong_colours_is_caught(self) -> None:
        # Red eyes, a red mouth, red hearts, turned blue: nothing else changes in the drawing.
        for name, pose, image, brow in front_pictures(PACK)[0]:
            if pose != "sleep":  # its eyes are closed: nothing red to lose
                left, top, right, bottom = face_box(brow)
                r, g, b, a = image.crop((left, top + 3, right, bottom)).split()  # under the hair, red too
                blue = image.copy()
                blue.paste(Image.merge("RGBA", (b, g, r, a)), (left, top + 3))
                self.assertFalse(is_face(face_shown(blue, brow), reviewed_face(pose)), name)

    def test_a_hole_in_the_face_is_caught(self) -> None:
        _, _, idle, brow = next(p for p in front_pictures(PACK)[0] if p[0] == "idle sprite")
        left, top, _, _ = face_box(brow)
        for row, reviewed in ((4, "."), (5, "#")):  # through the skin, then through an eyebrow
            self.assertEqual(reviewed_face("idle")[row][1], reviewed)
            holed = idle.copy()
            holed.putpixel((left + 1, top + row), (0, 0, 0, 0))
            self.assertFalse(is_face(face_shown(holed, brow), reviewed_face("idle")))

    def test_no_picture_passes_with_another_poses_face(self) -> None:
        self.assertEqual(set(REVIEWED_FACES), {"idle", "fly", "sleep", "happy", "gift", "visitor"})
        for name, pose, image, brow in front_pictures(PACK)[0]:
            shown = face_shown(image, brow)
            passes = [other for other, face in REVIEWED_FACES.items() if is_face(shown, face)]
            self.assertEqual(passes, [pose if pose in REVIEWED_FACES else "idle"], name)

    def test_a_face_off_its_place_is_caught(self) -> None:
        # Drawn even 1 px off, the face is no longer where the brow puts it.
        sprites = {name: picture for name, *picture in front_pictures(PACK)[0]}
        for name in ("idle sprite", "fly.png", "sleep sprite", "happy sprite", "gift sprite", "visitor sprite"):
            pose, image, brow = sprites[name]
            for sx in range(-4, 5):
                for sy in range(-4, 5):
                    if (sx, sy) != (0, 0):
                        moved = Image.new("RGBA", image.size)
                        moved.paste(image, (sx, sy))
                        self.assertFalse(is_face(face_shown(moved, brow), reviewed_face(pose)), (name, sx, sy))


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
        self.assertEqual(_wrong_faces(pictures), {})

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
        self.assertEqual(list(_wrong_faces(pictures)), ["portable fallback"])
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
        self.assertEqual(
            problems, ["idle sprite: climb.png shows ladder frame 0 (default face), not stand1 frame 0 (default face)"]
        )
        self.assertEqual(list(_wrong_faces(pictures)), ["idle sprite"])

    def test_swapped_poses_are_caught(self) -> None:
        # Every picture is a good one here, in the wrong place.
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
                "sit sprite: sleep.png shows prone frame 0 (blink face 1), not sit frame 0 (default face)",
                "sleep animation: sit.json is the sit animation",
                "sleep sprite: sit.png shows sit frame 0 (default face), not prone frame 0 (blink face 1)",
                "visitor sprite: wander.png shows walk1 frame 0 (default face), not walk1 frame 1 (wink face 0)",
            ],
        )
        # The wander entry comes first, so its picture is checked as wander's.
        self.assertEqual(list(_wrong_faces(pictures)), ["sit sprite", "sleep sprite"])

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

    def test_a_wrong_pivot_cannot_move_the_face_window(self) -> None:
        # The old faceless flying frames passed with each pivot moved 3 px across:
        # the window then counted the axe's dark outline as eyes.
        before = {name: brow for name, _, _, brow in front_pictures(self.pack)[0] if name.startswith("fly.json")}

        def shift(data: dict[str, Any]) -> None:
            for frame in data["frames"]:
                frame["pivot_px"][0] += 3

        self._edit_json("character/animations/fly.json", shift)
        pictures, problems = front_pictures(self.pack)
        self.assertEqual(problems, [f"fly.json frame {i}: its pivot or size differs from its render metadata" for i in (0, 1)])
        self.assertEqual({name: brow for name, _, _, brow in pictures if name.startswith("fly.json")}, before)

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
        self.assertEqual(problems, ["sit animation frame 0: shows prone frame 0 (blink face 1), not sit frame 0 (default face)"])

    def test_a_frame_rendered_out_of_turn_is_caught(self) -> None:
        def renumber(meta: dict[str, Any]) -> None:
            meta["frame"] = 0

        self._edit_json("character/animations/idle/frames/001.json", renumber)
        _, problems = front_pictures(self.pack)
        self.assertEqual(
            problems, ["idle animation frame 1: shows stand1 frame 0 (default face), not stand1 frame 1 (default face)"]
        )

    def test_the_standing_face_on_another_pose_is_caught(self) -> None:
        # The first pictures made for 1.0.1 had the standing pose's stare in every pose.
        pictures = {name: picture for name, *picture in front_pictures(self.pack)[0]}
        _, idle, idle_brow = pictures["idle sprite"]
        _, happy, happy_brow = pictures["happy sprite"]
        happy.paste(idle.crop(face_box(idle_brow)), face_box(happy_brow))
        happy.save(self.pack / "character/happy.png")
        found, problems = front_pictures(self.pack)
        self.assertEqual(problems, [])
        self.assertEqual(_wrong_faces(found), {"happy sprite": "\n".join(face_shown(idle, idle_brow))})

    def test_metadata_naming_another_expression_is_caught(self) -> None:
        def name_the_default_face(meta: dict[str, Any]) -> None:
            face = next(row for row in meta["action_resolution"] if row["asset_kind"] == "face")
            face.update(selected_action="default", selected_frame=None)

        self._edit_json("character/meta/sleep.json", name_the_default_face)
        self._edit_json("character/animations/gift/frames/002.json", name_the_default_face)
        _, problems = front_pictures(self.pack)
        self.assertEqual(
            problems,
            [
                "sleep sprite: sleep.png shows prone frame 0 (default face), not prone frame 0 (blink face 1)",
                "gift animation frame 2: shows alert frame 2 (default face), not alert frame 2 (love face 1)",
            ],
        )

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


class ExporterTest(unittest.TestCase):
    def test_the_face_is_baked_in_by_default(self) -> None:
        parser = export_runtime_character_sprites._build_parser()
        self.assertTrue(parser.parse_args([]).bake_face)
        self.assertTrue(parser.parse_args(["--bake-face"]).bake_face)
        self.assertFalse(parser.parse_args(["--no-bake-face"]).bake_face)

    def test_each_pose_has_the_expression_the_pack_maps_to_it(self) -> None:
        # The manifest maps each state to an emote, and the emotes' manifest each emote to an expression.
        emotes = json.loads((PACK / "manifest.json").read_text(encoding="utf-8"))["visual"]["emotes"]
        expressions = json.loads((PACK / emotes["manifest"]).read_text(encoding="utf-8"))
        mapped = {state: expressions[emotes["state_map"].get(state, "default")] for state in POSES}
        self.assertEqual({state: pose.get("face", ("default", None))[0] for state, pose in POSES.items()}, mapped)

    def _export(self, happy_face: tuple[str, int], *options: str, face_id: int = 20000) -> tuple[int, str, dict[str, str]]:
        """Export two poses of the synthetic character, whose face has a two-frame smile: the
        exit code, what it printed and what each picture shows."""
        fixture = Path(__file__).resolve().parent / "fixtures" / "synthetic_base_wz"
        ids = {"base_id": 2000, "head_id": 12000, "face_id": face_id, "hair_id": 30000, "coat_id": 1040002}
        poses = {
            "idle": {"action": "stand1", "key_frame": 0},
            "happy": {"action": "stand1", "key_frame": 0, "face": happy_face},
        }
        printed = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "character"
            combo = Path(tmp) / "combo.json"
            combo.write_text(json.dumps({"base_wz": str(fixture), "ids": ids}), encoding="utf-8")
            argv = ["export", "--combo-json", str(combo), "--output-dir", str(out)]
            argv += ["--metadata-dir", str(out / "meta"), "--anim-dir", str(out / "animations"), *options]
            with (
                mock.patch.dict(POSES, poses, clear=True),
                mock.patch.object(sys, "argv", argv),
                contextlib.redirect_stdout(printed),
            ):
                code = export_runtime_character_sprites.main()
            shown = {
                path.relative_to(out).as_posix(): _shown(json.loads(path.read_text(encoding="utf-8")))
                for path in [*out.glob("meta/*.json"), *out.glob("animations/*/frames/*.json")]
            }
        return code, printed.getvalue(), shown

    def test_an_export_draws_each_poses_expression(self) -> None:
        code, _, shown = self._export(("smile", 1))
        self.assertEqual(code, 0)
        self.assertEqual(
            shown,
            {
                "meta/idle.json": "stand1 frame 0 (default face)",
                "animations/idle/frames/000.json": "stand1 frame 0 (default face)",
                "meta/happy.json": "stand1 frame 0 (smile face 1)",
                "animations/happy/frames/000.json": "stand1 frame 0 (smile face 1)",
            },
        )

    def test_an_export_missing_an_expression_fails(self) -> None:
        for options in ((), ("--no-export-animations",)):
            with self.subTest(options=options):
                code, printed, shown = self._export(("frown", 0), *options)
                self.assertEqual(code, 1)
                self.assertIn("happy: static render failed (face 20000 has no expression 'frown' frame 0)", printed)
                self.assertNotIn("animations/happy/frames/000.json", shown)

    def test_an_export_without_the_face_fails(self) -> None:
        # No such face in the game data: no pose may be drawn without one, the standing pose included.
        code, printed, shown = self._export(("smile", 1), face_id=29999)
        self.assertEqual(code, 1)
        self.assertIn("idle: static render failed (face 29999 has nothing to draw for expression 'default' frame 0)", printed)
        self.assertEqual(shown, {})

    def test_an_export_with_a_failed_animation_frame_fails(self) -> None:
        # Only the animations' frames fail here; every still is drawn.
        real = export_runtime_character_sprites.render

        def render(**kwargs: Any) -> dict[str, Any]:
            if "frames" in Path(kwargs["output_png"]).parts:
                raise RuntimeError("no frame today")
            return real(**kwargs)

        with mock.patch.object(export_runtime_character_sprites, "render", render):
            code, printed, _ = self._export(("smile", 1))
        self.assertEqual(code, 1)
        self.assertNotIn("static render failed", printed)


if __name__ == "__main__":
    unittest.main()
