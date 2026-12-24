#!/usr/bin/env python3
"""Golden-image regression tests for render_character_frame.py.

Run with:
    python3 -m unittest tools/importers/tests/test_render_character_frame_golden.py -v

The fixture tree under tests/fixtures/synthetic_base_wz/ is hand-built
synthetic data that mimics the extracted Base.wz XML+PNG layout closely
enough for the *real* renderer to run its full composition path end to
end (asset XML indexing, action/frame selection, anchor chaining
navel -> neck -> brow, zmap layer ordering, alpha compositing). It is
NOT real MapleStory v83 content - the real extracted asset trees exist
only on the maintainer's machine, same constraint as every importer
tooling task in this repo (see build_asset_inventory.py --synthetic for
the same pattern).

So these tests answer exactly one question: "did a code change alter the
composed pixel output for a known input?" They say nothing about whether
a real character composed from real assets looks correct - that remains
a human-with-real-assets judgement.

The checked-in golden reference (tests/fixtures/golden/stand1_frame0.png)
was produced by running the renderer CLI against this fixture. Comparison
against the golden is pixel-level (decoded RGBA bytes), not PNG-file-byte
level, so the test stays strict on rendered content while tolerating PNG
encoder differences across Pillow/zlib versions. Determinism note: the
render path has no randomness or timestamp dependence (PIL does not emit
a tIME chunk by default); repeat renders in one environment are
byte-identical, which test_repeat_renders_are_byte_identical pins down.

If a deliberate rendering change alters the output, regenerate the golden:
    python3 tools/importers/render_character_frame.py \
        --base-wz tools/importers/tests/fixtures/synthetic_base_wz \
        --action stand1 --frame 0 \
        --base-id 2000 --head-id 12000 --face-id 20000 --hair-id 30000 \
        --coat-id 1040002 \
        --output-png tools/importers/tests/fixtures/golden/stand1_frame0.png
and call out the intentional pixel change in the PR.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock
from xml.etree import ElementTree as ET

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import render_character_frame as rcf  # noqa: E402

TESTS_DIR = Path(__file__).resolve().parent
FIXTURE_BASE_WZ = TESTS_DIR / "fixtures" / "synthetic_base_wz"
GOLDEN_PNG = TESTS_DIR / "fixtures" / "golden" / "stand1_frame0.png"
RENDER_SCRIPT = TESTS_DIR.parent / "render_character_frame.py"

# The one known combo the golden covers: body + head + face + hair + coat,
# stand1 frame 0. IDs mirror the real starter-male defaults so the fixture
# XML filenames follow the real 8-digit id_to_xml() convention.
COMBO = {
    "action": "stand1",
    "frame": 0,
    "base_id": 2000,
    "head_id": 12000,
    "face_id": 20000,
    "hair_id": 30000,
    "coat_id": 1040002,
}


def render_fixture(output_png: Path, output_json: Path | None = None, **options: Any) -> dict:
    """Invoke the real render() against the synthetic fixture tree."""
    return rcf.render(
        base_wz=FIXTURE_BASE_WZ,
        output_png=output_png,
        action=COMBO["action"],
        frame=COMBO["frame"],
        base_id=COMBO["base_id"],
        head_id=COMBO["head_id"],
        face_id=COMBO["face_id"],
        hair_id=COMBO["hair_id"],
        accessory_id=None,
        cap_id=None,
        coat_id=COMBO["coat_id"],
        longcoat_id=None,
        pants_id=None,
        shoes_id=None,
        glove_id=None,
        cape_id=None,
        shield_id=None,
        weapon_id=None,
        output_json=output_json,
        **options,
    )


def render_fixture_from_cli(output_png: Path, *options: str) -> subprocess.CompletedProcess[str]:
    """The same render through the actual command-line entry point."""
    return subprocess.run(
        [
            sys.executable,
            str(RENDER_SCRIPT),
            "--base-wz",
            str(FIXTURE_BASE_WZ),
            "--action",
            str(COMBO["action"]),
            "--frame",
            str(COMBO["frame"]),
            "--base-id",
            str(COMBO["base_id"]),
            "--head-id",
            str(COMBO["head_id"]),
            "--face-id",
            str(COMBO["face_id"]),
            "--hair-id",
            str(COMBO["hair_id"]),
            "--coat-id",
            str(COMBO["coat_id"]),
            "--output-png",
            str(output_png),
            *options,
        ],
        capture_output=True,
        text=True,
    )


def pixel_diff_report(a: Image.Image, b: Image.Image) -> str:
    """Human-readable summary of how two same-size RGBA images differ."""
    pa, pb = a.load(), b.load()
    diffs = [
        (x, y)
        for y in range(a.height)
        for x in range(a.width)
        if pa[x, y] != pb[x, y]
    ]
    if not diffs:
        return "no differing pixels"
    xs = [d[0] for d in diffs]
    ys = [d[1] for d in diffs]
    first = diffs[0]
    return (
        f"{len(diffs)} differing pixel(s); bbox x=[{min(xs)},{max(xs)}] "
        f"y=[{min(ys)},{max(ys)}]; first diff at {first}: "
        f"rendered={pa[first]} golden={pb[first]}"
    )


class GoldenImageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.out_dir = Path(self.tmpdir.name)

    def test_render_matches_checked_in_golden_pixels(self) -> None:
        out_png = self.out_dir / "rendered.png"
        render_fixture(out_png)

        rendered = Image.open(out_png).convert("RGBA")
        golden = Image.open(GOLDEN_PNG).convert("RGBA")

        self.assertEqual(
            rendered.size,
            golden.size,
            f"canvas size changed: rendered={rendered.size} golden={golden.size}",
        )
        if rendered.tobytes() != golden.tobytes():
            self.fail(
                "rendered output differs from golden reference: "
                + pixel_diff_report(rendered, golden)
            )

    def test_repeat_renders_are_byte_identical(self) -> None:
        # Determinism gate for the golden approach itself: two renders in
        # the same environment must produce identical PNG files, byte for
        # byte. (Cross-environment byte equality is NOT assumed - the
        # golden comparison above is pixel-level for that reason.)
        out_a = self.out_dir / "a.png"
        out_b = self.out_dir / "b.png"
        render_fixture(out_a)
        render_fixture(out_b)
        self.assertEqual(out_a.read_bytes(), out_b.read_bytes())

    def test_composition_metadata_is_stable(self) -> None:
        # Pins the non-pixel half of the composition contract: anchor
        # chaining and z ordering. Failures here localise a golden-pixel
        # mismatch to placement logic vs. compositing.
        out_png = self.out_dir / "rendered.png"
        metadata = render_fixture(out_png)

        self.assertEqual(metadata["drawn_layers"], 6)
        self.assertEqual(metadata["unresolved"], [])
        self.assertEqual(metadata["canvas_size"], [40, 65])
        self.assertEqual(
            metadata["world_anchors"],
            {"brow": [0, -27], "navel": [0, 0], "neck": [0, -14]},
        )
        # Back-to-front draw order under the fixture zmap (front-last mode).
        self.assertEqual(
            [(d["asset_kind"], d["z"]) for d in metadata["draw_order"]],
            [
                ("body", "body"),
                ("body", "arm"),
                ("coat", "mail"),
                ("head", "head"),
                ("face", "face"),
                ("hair", "hair"),
            ],
        )
        # Face and hair intentionally exercise the static-node fallback
        # (real Face imgs have no stand1 node either); body/head/coat must
        # resolve the exact action+frame.
        modes = {
            row["asset_kind"]: row["selection_mode"]
            for row in metadata["action_resolution"]
        }
        self.assertEqual(modes["body"], "exact_action_exact_frame")
        self.assertEqual(modes["head"], "exact_action_exact_frame")
        self.assertEqual(modes["coat"], "exact_action_exact_frame")
        self.assertEqual(modes["face"], "fallback_static_node")
        self.assertEqual(modes["hair"], "fallback_static_node")

    def test_cli_end_to_end_matches_golden(self) -> None:
        # Through the command line too, so the argparse wiring stays covered.
        out_png = self.out_dir / "cli.png"
        proc = render_fixture_from_cli(out_png)
        self.assertEqual(proc.returncode, 0, proc.stderr)

        rendered = Image.open(out_png).convert("RGBA")
        golden = Image.open(GOLDEN_PNG).convert("RGBA")
        self.assertEqual(rendered.size, golden.size)
        if rendered.tobytes() != golden.tobytes():
            self.fail(
                "CLI output differs from golden reference: "
                + pixel_diff_report(rendered, golden)
            )


class FaceExpressionTests(unittest.TestCase):
    """The fixture's face has a two-frame smile besides its default expression."""

    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.out_dir = Path(self.tmpdir.name)

    def test_an_expression_changes_only_the_face(self) -> None:
        default = render_fixture(self.out_dir / "default.png")
        smile = render_fixture(self.out_dir / "smile.png", face_expression="smile", face_frame=1)

        def layers(metadata: dict, face: bool) -> list[dict]:
            return [d for d in metadata["draw_order"] if (d["asset_kind"] == "face") is face]

        def asked(metadata: dict) -> list[dict]:
            return [row for row in metadata["action_resolution"] if row["asset_kind"] != "face"]

        self.assertEqual(layers(smile, face=False), layers(default, face=False))
        self.assertEqual(asked(smile), asked(default))
        self.assertEqual(
            [(d["node_path"], d["top_left"]) for d in layers(smile, face=True)],
            [("00020000.img/smile/1/face", [-7, -27])],  # where its own brow anchor puts it
        )
        # In the picture, every changed pixel shows frame 1 of the smile.
        before = Image.open(self.out_dir / "default.png").convert("RGBA")
        after = Image.open(self.out_dir / "smile.png").convert("RGBA")
        face = Image.open(layers(smile, face=True)[0]["png"]).convert("RGBA")
        self.assertEqual(before.size, after.size)
        pixels = [(x, y) for y in range(after.height) for x in range(after.width)]
        changed = [after.getpixel(p) for p in pixels if after.getpixel(p) != before.getpixel(p)]
        self.assertGreater(len(changed), 50)
        self.assertLessEqual(set(changed), {colour for _, colour in face.getcolors()})

    def test_default_by_name_is_the_default_face(self) -> None:
        unnamed = render_fixture(self.out_dir / "unnamed.png")
        named = render_fixture(self.out_dir / "named.png", face_expression="default")
        self.assertEqual((self.out_dir / "unnamed.png").read_bytes(), (self.out_dir / "named.png").read_bytes())
        # The metadata too, so naming it changes nothing in an export.
        self.assertEqual({**named, "output_png": ""}, {**unnamed, "output_png": ""})

    def test_a_missing_expression_is_an_error(self) -> None:
        # The renderer's usual fallbacks would draw the nearest frame or the default face.
        for expression, frame in (("smile", 2), ("smile3", 0), ("frown", 0), ("", 0)):
            with self.subTest(expression=expression, frame=frame):
                with self.assertRaisesRegex(ValueError, f"no expression {expression!r} frame {frame}"):
                    render_fixture(self.out_dir / "wrong.png", face_expression=expression, face_frame=frame)
                self.assertFalse((self.out_dir / "wrong.png").exists())

    def test_a_missing_default_expression_is_an_error(self) -> None:
        # Codex took the default expression out of the face, and the smile was drawn for it.
        base_wz = self.out_dir / "no_default"
        shutil.copytree(FIXTURE_BASE_WZ, base_wz)
        face_xml = base_wz / "Character" / "Character.wz" / "Face" / "00020000.img.xml"
        tree = ET.parse(face_xml)
        default = tree.find("./imgdir[@name='default']")
        assert default is not None
        tree.getroot().remove(default)
        tree.write(face_xml, encoding="utf-8")
        with mock.patch.object(sys.modules[__name__], "FIXTURE_BASE_WZ", base_wz):
            with self.assertRaisesRegex(ValueError, "no expression 'default' frame 0"):
                render_fixture(self.out_dir / "wrong.png", face_expression="default")
            self.assertFalse((self.out_dir / "wrong.png").exists())
            render_fixture(self.out_dir / "unnamed.png")  # with none named, it still draws what it finds

    def test_an_expression_with_nothing_to_draw_is_an_error(self) -> None:
        for expression, frame, node in (("smile", 1, "smile/1"), ("default", 0, "default")):
            for broken in ("no picture", "empty node", "no face file"):
                with self.subTest(expression=expression, broken=broken):
                    base_wz = self.out_dir / f"{expression}, {broken}"
                    shutil.copytree(FIXTURE_BASE_WZ, base_wz)
                    faces = base_wz / "Character" / "Character.wz" / "Face"
                    face_xml = faces / "00020000.img.xml"
                    if broken == "no picture":
                        (faces / "00020000.img" / node / "face.png").unlink()
                    elif broken == "no face file":
                        face_xml.unlink()
                    else:
                        tree = ET.parse(face_xml)
                        found = tree.find("./" + "/".join(f"imgdir[@name='{name}']" for name in node.split("/")))
                        assert found is not None
                        for child in list(found):
                            found.remove(child)
                        tree.write(face_xml, encoding="utf-8")
                    with mock.patch.object(sys.modules[__name__], "FIXTURE_BASE_WZ", base_wz):
                        with self.assertRaisesRegex(ValueError, f"nothing to draw for expression '{expression}' frame {frame}"):
                            render_fixture(self.out_dir / "wrong.png", face_expression=expression, face_frame=frame)
                        self.assertFalse((self.out_dir / "wrong.png").exists())
                        if expression == "default":
                            # With none named, as the desktop buddy is drawn, it's only listed.
                            listed = render_fixture(base_wz / "listed.png")["unresolved"]
                            self.assertEqual([row.get("kind") or row.get("asset_kind") for row in listed], ["face"])
                            self.assertTrue((base_wz / "listed.png").exists())

    def test_only_the_face_is_required(self) -> None:
        # An outfit with another part missing is still drawn, with that part listed.
        with mock.patch.dict(COMBO, coat_id=1049999):
            listed = render_fixture(self.out_dir / "no_coat.png", face_expression="smile")["unresolved"]
        self.assertEqual([row["kind"] for row in listed], ["coat"])
        self.assertTrue((self.out_dir / "no_coat.png").exists())

    def test_the_command_line_says_when_the_face_refuses(self) -> None:
        # The app draws the default look on this exit code, and on no other.
        for options in (["--face-expression", "frown"], ["--face-id", "29999", "--face-expression", "smile"]):
            with self.subTest(options=options):
                proc = render_fixture_from_cli(self.out_dir / "wrong.png", *options)
                self.assertEqual(proc.returncode, rcf.FACE_REFUSED_EXIT, proc.stderr)
                self.assertIn("face", proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)

    def test_the_command_line_picks_the_expression(self) -> None:
        render_fixture(self.out_dir / "smile.png", face_expression="smile", face_frame=1)
        proc = render_fixture_from_cli(self.out_dir / "cli.png", "--face-expression", "smile", "--face-frame", "1")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual((self.out_dir / "cli.png").read_bytes(), (self.out_dir / "smile.png").read_bytes())


if __name__ == "__main__":
    unittest.main()
