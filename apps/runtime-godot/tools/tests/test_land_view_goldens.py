#!/usr/bin/env python3
"""Unit tests for land_view_goldens.py, with a fake Godot (no Godot needed) and a
real git repository."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any, Callable
from unittest import mock

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import land_view_goldens as goldens_tool  # noqa: E402

REPORTED = "4.6.3.stable.official.test"
MACHINE = {"engine": "4.6.3-stable (official)", "renderer": "opengl3/gl_compatibility", "gpu": "Test GPU (Test)", "driver": "Test driver 1.0"}
SHOTS = ("noon", "night")
GOLDENS = "tools/land_view/goldens"
# The card is 4 px wide and 16 tall, so moving it 1 px changes 32 pixels.
DRIFT = 32


class FakeGodot:
    """Answers --version, --import and the capture, and passes git to the real one.
    The capture draws a card on grass at x, one pixel further right under
    --fault=card1px, and reports where its feet are."""

    def __init__(self, *, gpu: str = "Test GPU (Test)", version: str = REPORTED, x: int = 30, names: tuple[str, ...] = SHOTS, **options: Any) -> None:
        self.gpu, self.version, self.x, self.names = gpu, version, x, names
        self.noise, self.raining, self.ignore_fault, self.stuck_feet, self.speck, self.fault_size = (
            bool(options.get(key)) for key in ("noise", "raining", "ignore_fault", "stuck_feet", "speck", "fault_size")
        )
        self.fault_gpu: str | None = options.get("fault_gpu")
        self.second_gpu: str | None = options.get("second_gpu")
        self.second_shot: dict[str, Any] = options.get("second_shot", {})
        self.fault_shot: dict[str, Any] = options.get("fault_shot", {})
        self.diagnostic: str = options.get("diagnostic", "")
        self.patch: dict[str, Any] = options.get("patch", {})
        self.on_capture: Callable[[int], None] = options.get("on_capture", lambda _index: None)
        self.calls: list[tuple[list[str], dict[str, str] | None]] = []
        self.marked: list[bool] = []
        self.renders = 0

    def __call__(self, command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        self.calls.append((list(command), kwargs.get("env")))
        if command[0] == "git":
            return subprocess.run(command, **kwargs)
        self.marked.append((Path(kwargs["env"]["APPDATA"]) / goldens_tool.SCRATCH_MARKER).is_file())
        if "--version" in command:
            return subprocess.CompletedProcess(command, 0, self.version + "\n", "")
        if "--import" in command:
            return subprocess.CompletedProcess(command, 0, "", "")
        user = command[command.index("--") + 1 :]
        out = Path(next(arg for arg in user if arg.startswith("--out="))[len("--out=") :])
        out.mkdir(parents=True, exist_ok=True)
        fault = "card1px" if "--fault=card1px" in user and not self.ignore_fault else ""
        x = self.x + (1 if fault else 0)
        for name in self.names:
            image = Image.new("RGB", (64, 41 if fault and self.fault_size else 40), (90, 140, 80))
            ImageDraw.Draw(image).rectangle([x, 12, x + 3, 27], fill=(200, 120, 60))
            if self.noise:
                image.putpixel((self.renders, 0), (255, 255, 255))
            if self.speck:
                image.putpixel((0, 39), (255, 255, 255))
            image.save(out / f"{name}.png")
        self.on_capture(self.renders)
        gpu = self.fault_gpu if fault and self.fault_gpu else self.second_gpu if self.renders == 1 and self.second_gpu else self.gpu
        extra = self.fault_shot if fault else self.second_shot if self.renders == 1 else {}
        self.renders += 1
        feet = [float(self.x if self.stuck_feet else x) + 1.0, 27.0]
        shots = {name: {"file": f"{name}.png", "card_feet": feet, "raining": self.raining, **extra} for name in self.names}
        result = {**MACHINE, "gpu": gpu, "fault": fault, "shots": shots, **self.patch}
        return subprocess.CompletedProcess(command, 0, goldens_tool.RESULT_PREFIX + json.dumps(result) + "\n", self.diagnostic)

    def captures(self) -> list[list[str]]:
        return [command for command, _env in self.calls if "-s" in command]


class LandViewGoldensTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.repo = self.root / "repo"
        self.project = self.repo / "app"
        (self.project / "scripts").mkdir(parents=True)
        (self.project / "content").mkdir()
        toolchain = {"godot_version": "4.6.3", "godot_release": "4.6.3-stable", "reported_version": REPORTED}
        (self.project / "toolchain.json").write_text(json.dumps(toolchain), encoding="utf-8")
        (self.project / "scripts" / "land_view.gd").write_bytes(b"extends Node\nvar x := 1\n")
        (self.project / "content" / "x.bif.import").write_bytes(b"[remap]\nimporter=\"bif\"\n")
        (self.project / "content" / "caf\u00e9.png").write_bytes(b"art")
        self.git("init", "-q")
        for key, value in (("user.name", "test"), ("user.email", "test@example.invalid"), ("core.autocrlf", "false"), ("commit.gpgsign", "false"), ("core.symlinks", "true")):
            self.git("config", key, value)
        self.commit("start")
        self.goldens = self.project / GOLDENS
        self.sheet = self.root / "sheet.png"
        self.lock = self.root / "lock" / "godot.lock"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def git(self, *args: str) -> str:
        done = subprocess.run(["git", "-C", str(self.repo), *args], capture_output=True, text=True, encoding="utf-8", check=True)
        return done.stdout.strip()

    def commit(self, message: str) -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "--no-verify", "-m", message)

    def undo_changes(self) -> None:
        self.git("checkout", "-q", "--", ".")
        self.git("clean", "-fdq")

    def run_tool(self, fake: FakeGodot, *args: str, goldens: Path | None = None, sheet: Path | None = None) -> tuple[int, str, str]:
        folders = ["--project", str(self.project), "--goldens", str(goldens or self.goldens), "--sheet", str(sheet or self.sheet)]
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = goldens_tool.main([*args, "--godot", "godot", *folders], runner=fake, lock_path=self.lock)
        return code, stdout.getvalue(), stderr.getvalue()

    def bless(self, fake: FakeGodot, *extra: str, goldens: Path | None = None) -> tuple[int, str, str]:
        return self.run_tool(fake, "bless", "--reason", "first goldens", *extra, goldens=goldens)

    def signed_off(self, fake: FakeGodot, *extra: str) -> None:
        """A bless the owner signed off on: its goldens committed, as check wants."""
        code, _out, err = self.bless(fake, *extra)
        self.assertEqual(code, 0, err)
        self.commit("goldens, signed off")

    def manifest(self) -> dict[str, Any]:
        return dict(json.loads((self.goldens / "goldens.json").read_text(encoding="utf-8")))

    def write_manifest(self, manifest: dict[str, Any]) -> None:
        (self.goldens / "goldens.json").write_text(json.dumps(manifest), encoding="utf-8")

    def test_bless_records_the_machine_and_a_check_passes(self) -> None:
        fake = FakeGodot()
        code, _out, err = self.bless(fake)
        self.assertEqual(code, 0, err)
        manifest = self.manifest()
        self.assertEqual((manifest["commit"], manifest["reason"]), (self.git("rev-parse", "HEAD"), "first goldens"))
        self.assertEqual(manifest["tolerance"], {"channel": 0, "pixels": 0})
        self.assertEqual({key: manifest[key] for key in goldens_tool.MACHINE_KEYS}, MACHINE)
        self.assertEqual(manifest["drift_caught"], {name: DRIFT for name in SHOTS})
        self.assertTrue((self.goldens / ".gdignore").is_file())
        self.assertTrue(self.sheet.is_file())
        self.assertTrue(any("--import" in command for command, _env in fake.calls), "a bless imports the project first")
        self.commit("goldens, signed off")
        code, out, err = self.run_tool(FakeGodot(), "check")
        self.assertEqual(code, 0, err)
        self.assertIn("PASS (2 shots", out)

    def test_a_check_fails_when_the_card_moves(self) -> None:
        self.signed_off(FakeGodot())
        code, _out, err = self.run_tool(FakeGodot(x=31), "check")
        self.assertEqual(code, goldens_tool.FAIL_EXIT)
        self.assertIn("pixels differ", err)
        self.assertTrue(self.sheet.is_file())

    def test_a_check_fails_when_its_tolerance_misses_the_drift(self) -> None:
        self.assertEqual(self.bless(FakeGodot())[0], 0)
        manifest = self.manifest()
        manifest["tolerance"]["pixels"] = 1000
        self.write_manifest(manifest)
        self.commit("a looser tolerance, signed off")
        code, _out, err = self.run_tool(FakeGodot(), "check")
        self.assertEqual(code, goldens_tool.FAIL_EXIT)
        self.assertIn("misses the card moved 1 px", err)

    def test_the_drift_is_measured_against_this_run_not_the_golden(self) -> None:
        # One pixel differs from the golden anyway. Against the golden the drift
        # would count it too and look caught (33 - 1 > 31); against this run's clean
        # render it shows only 31 pixels above it, too few for a tolerance of 31.
        self.assertEqual(self.bless(FakeGodot())[0], 0)
        manifest = self.manifest()
        manifest["tolerance"]["pixels"] = DRIFT - 1
        self.write_manifest(manifest)
        self.commit("a looser tolerance, signed off")
        code, _out, err = self.run_tool(FakeGodot(speck=True), "check")
        self.assertEqual(code, goldens_tool.FAIL_EXIT)
        self.assertIn("misses the card moved 1 px", err)

    def test_noise_cannot_pass_for_the_drift(self) -> None:
        # Two clean renders differ in 2 noise pixels, and the fault changes the 32
        # card pixels plus noise: a 32-pixel tolerance would miss the card alone.
        code, _out, err = self.bless(FakeGodot(noise=True), "--pixels", str(DRIFT))
        self.assertEqual(code, goldens_tool.FAIL_EXIT)
        self.assertIn("tighten it", err)
        self.assertFalse(self.goldens.exists())

    def test_an_error_line_fails_the_capture(self) -> None:
        code, _out, err = self.bless(FakeGodot(diagnostic="SCRIPT ERROR: Invalid call. Nonexistent function 'x'.\n"))
        self.assertEqual(code, goldens_tool.NO_VERDICT_EXIT)
        self.assertIn("the capture failed", err)
        self.assertFalse(self.goldens.exists())

    def test_a_check_sees_the_drift_only_above_the_noise(self) -> None:
        # Noisy renders, a 2-pixel noise in each pair: the card alone (32) is not
        # above a 32-pixel tolerance, however much the noise adds to the drift.
        self.assertEqual(self.bless(FakeGodot(noise=True), "--pixels", "2")[0], 0)
        manifest = self.manifest()
        manifest["tolerance"]["pixels"] = DRIFT
        self.write_manifest(manifest)
        self.commit("a looser tolerance, signed off")
        fake = FakeGodot(noise=True)
        fake.renders = 5
        code, _out, err = self.run_tool(fake, "check")
        self.assertEqual(code, goldens_tool.FAIL_EXIT)
        self.assertIn("misses the card moved 1 px", err)

    def test_the_fault_must_move_the_card_one_pixel(self) -> None:
        code, _out, err = self.bless(FakeGodot(stuck_feet=True))
        self.assertEqual(code, goldens_tool.NO_VERDICT_EXIT)
        self.assertIn("not 1 px right", err)
        self.assertFalse(self.goldens.exists())

    def test_the_captures_of_one_run_must_agree(self) -> None:
        fakes = (
            FakeGodot(fault_gpu="Other GPU (Other)"),
            FakeGodot(second_gpu="Other GPU (Other)"),
            FakeGodot(fault_size=True),
            FakeGodot(second_shot={"raining": True}),
            FakeGodot(second_shot={"card_feet": [40.0, 27.0]}),
            FakeGodot(fault_shot={"raining": True}),
        )
        for fake in fakes:
            code, _out, err = self.bless(fake)
            self.assertEqual(code, goldens_tool.NO_VERDICT_EXIT, err)
            self.assertRegex(err, "disagree|another size")
            self.assertFalse(self.goldens.exists())

    def test_a_check_fails_when_the_rain_changes(self) -> None:
        self.signed_off(FakeGodot())
        code, _out, err = self.run_tool(FakeGodot(raining=True), "check")
        self.assertEqual(code, goldens_tool.FAIL_EXIT)
        self.assertIn("raining", err)

    def test_another_machine_is_not_comparable(self) -> None:
        self.signed_off(FakeGodot())
        code, _out, err = self.run_tool(FakeGodot(gpu="Other GPU (Other)"), "check")
        self.assertEqual(code, goldens_tool.NOT_COMPARABLE_EXIT)
        self.assertIn("not comparable", err)

    def test_a_golden_changed_without_a_bless_fails(self) -> None:
        self.assertEqual(self.bless(FakeGodot())[0], 0)
        Image.new("RGB", (64, 40), (0, 0, 0)).save(self.goldens / "noon.png")
        fake = FakeGodot()
        code, _out, err = self.run_tool(fake, "check")
        self.assertEqual(code, goldens_tool.FAIL_EXIT)
        self.assertIn("noon.png is not the golden", err)
        self.assertEqual(fake.captures(), [])

    def test_no_goldens_is_no_verdict(self) -> None:
        code, _out, err = self.run_tool(FakeGodot(), "check")
        self.assertEqual(code, goldens_tool.NO_VERDICT_EXIT)
        self.assertIn("bless them first", err)

    def test_a_bad_manifest_is_no_verdict(self) -> None:
        self.assertEqual(self.bless(FakeGodot())[0], 0)
        text = (self.goldens / "goldens.json").read_text(encoding="utf-8")
        rain_as_number, no_file, bad_digest = (json.loads(text) for _ in range(3))
        rain_as_number["shots"]["noon"]["raining"] = 0
        del no_file["shots"]["noon"]["file"]
        bad_digest["shots"]["noon"]["sha256"] = "abc"
        broken_ones = (text.replace('"pixels": 0', '"pixels": 1e999'), json.dumps({**self.manifest(), "commit": ""}), *map(json.dumps, (rain_as_number, no_file, bad_digest)))
        for broken in broken_ones:
            (self.goldens / "goldens.json").write_text(broken, encoding="utf-8")
            fake = FakeGodot()
            code, _out, err = self.run_tool(fake, "check")
            self.assertEqual(code, goldens_tool.NO_VERDICT_EXIT, err)
            self.assertIn("cannot read goldens.json", err)
            self.assertEqual(fake.captures(), [])

    def test_a_malformed_capture_result_is_no_verdict(self) -> None:
        code, _out, err = self.bless(FakeGodot(patch={"driver": ""}))
        self.assertEqual(code, goldens_tool.NO_VERDICT_EXIT)
        self.assertIn("bad ['driver']", err)
        self.assertFalse(self.goldens.exists())
        self.signed_off(FakeGodot())
        code, _out, err = self.run_tool(FakeGodot(patch={"shots": {name: f"{name}.png" for name in SHOTS}}), "check")
        self.assertEqual(code, goldens_tool.NO_VERDICT_EXIT)
        self.assertIn("not one it could give", err)

    def test_bless_refuses_renders_that_do_not_reproduce(self) -> None:
        code, _out, err = self.bless(FakeGodot(noise=True))
        self.assertEqual(code, goldens_tool.FAIL_EXIT)
        self.assertIn("would not reproduce", err)
        self.assertFalse(self.goldens.exists())

    def test_bless_refuses_a_tolerance_that_misses_the_drift(self) -> None:
        code, _out, err = self.bless(FakeGodot(), "--pixels", str(DRIFT))
        self.assertEqual(code, goldens_tool.FAIL_EXIT)
        self.assertIn("tighten it", err)
        self.assertFalse(self.goldens.exists())

    def test_a_capture_that_ignores_the_fault_is_no_verdict(self) -> None:
        code, _out, err = self.bless(FakeGodot(ignore_fault=True))
        self.assertEqual(code, goldens_tool.NO_VERDICT_EXIT)
        self.assertIn("ran with fault", err)

    def test_bless_refuses_uncommitted_code(self) -> None:
        land_view = self.project / "scripts" / "land_view.gd"
        changes: list[tuple[str, Callable[[], object]]] = [
            ("a changed script", lambda: land_view.write_bytes(b"extends Node\nvar x := 2\n")),
            ("a new file", lambda: (self.project / "scripts" / "new.gd").write_bytes(b"extends Node\n")),
            ("line endings in a script", lambda: land_view.write_bytes(b"extends Node\r\nvar x := 1\r\n")),
            ("a new import file", lambda: (self.project / "content" / "new.png.import").write_bytes(b"[remap]\n")),
            ("a file with an accented name", lambda: (self.project / "content" / "caf\u00e9.png").write_bytes(b"new art")),
        ]
        for label, change in changes:
            with self.subTest(label):
                change()
                fake = FakeGodot()
                code, _out, err = self.bless(fake)
                self.assertEqual(code, goldens_tool.NO_VERDICT_EXIT, label)
                self.assertIn("commit the project first", err)
                self.assertEqual(fake.captures(), [])
                self.undo_changes()

    def test_bless_allows_import_files_with_new_line_endings(self) -> None:
        (self.project / "content" / "x.bif.import").write_bytes(b"[remap]\r\nimporter=\"bif\"\r\n")
        code, _out, err = self.bless(FakeGodot())
        self.assertEqual(code, 0, err)

    def test_bless_refuses_goldens_nobody_signed_off(self) -> None:
        self.assertEqual(self.bless(FakeGodot())[0], 0)
        fake = FakeGodot(x=31)
        code, _out, err = self.bless(fake)
        self.assertEqual(code, goldens_tool.NO_VERDICT_EXIT)
        self.assertIn("goldens not committed", err)
        self.assertEqual(fake.captures(), [])
        self.commit("goldens, signed off")
        self.assertEqual(self.bless(FakeGodot(x=31))[0], 0)

    def test_bless_deletes_only_its_own_old_goldens(self) -> None:
        stray = self.project / "pictures"
        stray.mkdir()
        (stray / "holiday.png").write_bytes(b"not a golden")
        self.commit("someone's pictures")
        code, _out, err = self.bless(FakeGodot(), goldens=stray)
        self.assertEqual(code, goldens_tool.NO_VERDICT_EXIT)
        self.assertIn("not a goldens folder", err)
        self.assertTrue((stray / "holiday.png").is_file())
        self.assertEqual(self.bless(FakeGodot())[0], 0)
        Image.new("RGB", (64, 40), (1, 2, 3)).save(self.goldens / "dusk.png")
        manifest = self.manifest()
        manifest["shots"]["dusk"] = {**manifest["shots"]["noon"], "file": "dusk.png", "sha256": goldens_tool._sha256(self.goldens / "dusk.png")}
        self.write_manifest(manifest)
        (self.goldens / "holiday.png").write_bytes(b"not a golden")
        self.commit("goldens with dusk, signed off")
        self.assertEqual(self.bless(FakeGodot())[0], 0)
        self.assertFalse((self.goldens / "dusk.png").exists())
        self.assertTrue((self.goldens / "holiday.png").is_file())
        with Image.open(self.sheet) as sheet:
            self.assertEqual(sheet.size, (64 * 3, 22 + 3 * (40 + 22)), "dusk is on the sheet, as removed")

    def test_bless_refuses_old_goldens_that_are_not_what_they_say(self) -> None:
        self.assertEqual(self.bless(FakeGodot())[0], 0)
        manifest = self.manifest()
        manifest["shots"]["dusk"] = {**manifest["shots"]["noon"], "file": "dusk.png", "sha256": "0" * 64}
        self.write_manifest(manifest)
        (self.goldens / "dusk.png").write_bytes(b"someone's picture")
        self.commit("a manifest that claims dusk.png")
        code, _out, err = self.bless(FakeGodot())
        self.assertEqual(code, goldens_tool.NO_VERDICT_EXIT)
        self.assertIn("dusk.png is not the golden goldens.json blessed", err)
        self.assertTrue((self.goldens / "dusk.png").is_file())

    def test_bless_refuses_to_overwrite_a_file_no_golden_owns(self) -> None:
        self.assertEqual(self.bless(FakeGodot(names=("noon",)))[0], 0)
        (self.goldens / "night.png").write_bytes(b"someone's picture")
        self.commit("goldens, and a picture")
        code, _out, err = self.bless(FakeGodot())
        self.assertEqual(code, goldens_tool.NO_VERDICT_EXIT)
        self.assertIn("which no golden owns", err)
        self.assertEqual((self.goldens / "night.png").read_bytes(), b"someone's picture")

    def _link(self, link: Path, target: Path) -> None:
        try:
            os.symlink(target, link)
        except OSError as exc:
            self.skipTest(f"cannot make links here: {exc}")

    def test_bless_never_writes_through_links(self) -> None:
        self.assertEqual(self.bless(FakeGodot(names=("noon",)))[0], 0)
        outside = self.root / "outside.png"
        self._link(self.goldens / "night.png", outside)
        self.commit("goldens, and a link where night would go")
        code, _out, err = self.bless(FakeGodot())
        self.assertEqual(code, goldens_tool.NO_VERDICT_EXIT)
        self.assertIn("which no golden owns", err)
        self.assertFalse(outside.exists())
        # A golden that is a link to the right bytes is replaced; what it points at is not.
        (self.goldens / "night.png").unlink()
        outside.write_bytes((self.goldens / "noon.png").read_bytes())
        (self.goldens / "noon.png").unlink()
        self._link(self.goldens / "noon.png", outside)
        self.commit("noon is a link now")
        before = outside.read_bytes()
        self.assertEqual(self.bless(FakeGodot(x=31, names=("noon",)))[0], 0)
        self.assertEqual(outside.read_bytes(), before)
        self.assertFalse((self.goldens / "noon.png").is_symlink())

    def test_the_sheet_never_writes_through_a_link(self) -> None:
        outside = self.root / "outside.png"
        outside.write_bytes(b"someone's picture")
        link = self.root / "link.png"
        self._link(link, outside)
        code, _out, err = self.run_tool(FakeGodot(), "bless", "--reason", "first goldens", sheet=link)
        self.assertEqual(code, 0, err)
        self.assertEqual(outside.read_bytes(), b"someone's picture")
        self.assertFalse(link.is_symlink())
        self.assertTrue(link.is_file())

    def test_bless_refuses_goldens_git_ignores(self) -> None:
        (self.project / ".gitignore").write_text("hidden/\n", encoding="utf-8")
        self.commit("a folder git ignores")
        code, _out, err = self.bless(FakeGodot(), goldens=self.project / "hidden" / "goldens")
        self.assertEqual(code, goldens_tool.NO_VERDICT_EXIT)
        self.assertIn("git ignores", err)
        self.assertFalse((self.project / "hidden").exists())
        # Goldens git hides one by one are not committed either.
        (self.project / ".gitignore").write_text(f"hidden/\n{Path(GOLDENS).as_posix()}/*.png\n", encoding="utf-8")
        self.commit("goldens git would hide")
        self.signed_off(FakeGodot())
        code, _out, err = self.bless(FakeGodot(x=31))
        self.assertEqual(code, goldens_tool.NO_VERDICT_EXIT)
        self.assertIn("goldens not committed", err)

    def test_a_check_compares_only_against_committed_goldens(self) -> None:
        self.assertEqual(self.bless(FakeGodot())[0], 0)
        fake = FakeGodot()
        code, _out, err = self.run_tool(fake, "check")
        self.assertEqual(code, goldens_tool.NO_VERDICT_EXIT)
        self.assertIn("is not the committed goldens", err)
        self.assertEqual(fake.captures(), [])
        self.commit("goldens, signed off")
        self.assertEqual(self.run_tool(FakeGodot(), "check")[0], 0)
        # A looser tolerance is a change to the goldens like any other.
        manifest = self.manifest()
        manifest["tolerance"]["pixels"] = 5
        self.write_manifest(manifest)
        code, _out, err = self.run_tool(FakeGodot(), "check")
        self.assertEqual(code, goldens_tool.NO_VERDICT_EXIT)
        self.assertIn("is not the committed goldens", err)
        code, _out, err = self.run_tool(FakeGodot(), "check", goldens=self.root / "elsewhere")
        self.assertEqual(code, goldens_tool.NO_VERDICT_EXIT)
        self.assertIn("committed in the project", err)

    def test_the_sheet_is_written_through_a_new_file(self) -> None:
        old_partial = self.root / ".sheet.partial.png"
        old_partial.write_bytes(b"someone's file")
        self.assertEqual(self.bless(FakeGodot())[0], 0)
        self.assertEqual(old_partial.read_bytes(), b"someone's file")
        self.assertEqual(sorted(path.name for path in self.root.glob(".sheet*")), [".sheet.partial.png"], "no temporary file is left")
        with Image.open(self.sheet) as sheet:
            self.assertEqual(sheet.format, "PNG")

    def test_bless_writes_goldens_only_inside_the_project(self) -> None:
        code, _out, err = self.bless(FakeGodot(), goldens=self.root / "elsewhere")
        self.assertEqual(code, goldens_tool.NO_VERDICT_EXIT)
        self.assertIn("only inside the project", err)
        self.assertFalse((self.root / "elsewhere").exists())

    def test_the_goldens_follow_the_project(self) -> None:
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            argv = ["bless", "--reason", "r", "--godot", "godot", "--project", str(self.project), "--sheet", str(self.sheet)]
            code = goldens_tool.main(argv, runner=FakeGodot(), lock_path=self.lock)
        self.assertEqual(code, 0, stderr.getvalue())
        self.assertTrue((self.project / GOLDENS / "goldens.json").is_file())

    def test_bless_refuses_a_folder_holding_the_project(self) -> None:
        code, _out, err = self.bless(FakeGodot(), goldens=self.repo)
        self.assertEqual(code, goldens_tool.NO_VERDICT_EXIT)
        self.assertIn("holding the project", err)

    def test_the_sheet_never_lands_on_the_project_and_survives_no_verdict(self) -> None:
        for sheet in (self.project / "scripts" / "land_view.gd", self.project / "sheet.png", self.root / "sheet.txt"):
            with self.subTest(str(sheet)):
                fake = FakeGodot()
                code, _out, err = self.run_tool(fake, "check", sheet=sheet)
                self.assertEqual(code, goldens_tool.NO_VERDICT_EXIT)
                self.assertIn("--sheet must be", err)
                self.assertEqual(fake.calls, [])
        self.assertEqual((self.project / "scripts" / "land_view.gd").read_bytes(), b"extends Node\nvar x := 1\n")
        self.sheet.write_bytes(b"an earlier sheet")
        self.assertEqual(self.run_tool(FakeGodot(), "check")[0], goldens_tool.NO_VERDICT_EXIT)
        self.assertEqual(self.sheet.read_bytes(), b"an earlier sheet")

    def test_the_bless_sheet_shows_the_old_goldens_and_the_change(self) -> None:
        self.assertEqual(self.bless(FakeGodot())[0], 0)
        self.commit("goldens, signed off")
        self.assertEqual(self.bless(FakeGodot(x=31))[0], 0)
        with Image.open(self.sheet) as sheet:
            old, marked = sheet.convert("RGB").crop((0, 44, 64, 84)), sheet.convert("RGB").crop((128, 44, 192, 84))
        self.assertNotEqual(old.getextrema(), ((255, 255), (255, 255), (255, 255)), "the old golden is on the sheet")
        self.assertIn((255, 0, 0), list(marked.getdata()), "the moved card is marked in red")

    def test_every_godot_run_has_no_save_and_a_marked_scratch_user_folder(self) -> None:
        fake = FakeGodot()
        self.assertEqual(self.bless(fake)[0], 0)
        self.assertEqual(len(fake.captures()), 3)
        runs = [(command, env) for command, env in fake.calls if command[0] != "git"]
        self.assertEqual(fake.marked, [True] * len(runs))
        for command, env in runs:
            user = command[command.index("--") + 1 :]
            self.assertEqual(user[0], "--no-save", command)
            assert env is not None
            scratch = env["APPDATA"]
            self.assertEqual(user[1], f"--scratch={scratch}", command)
            if "-s" in command:
                # A capture draws into a new folder in it; the tool copies the shots out.
                self.assertEqual(user[2], f"--out={Path(scratch) / 'shots'}", command)
            for key in ("APPDATA", "LOCALAPPDATA", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
                self.assertEqual(env[key], scratch, key)
                self.assertNotEqual(env[key], os.environ.get(key), key)
            self.assertFalse(Path(scratch).exists(), "the scratch folder is removed after the run")

    def test_bless_refuses_a_checkout_that_changed_meanwhile(self) -> None:
        def commit_during(index: int) -> None:
            if index == 1:
                (self.project / "scripts" / "other.gd").write_bytes(b"extends Node\n")
                self.commit("meanwhile")

        code, _out, err = self.bless(FakeGodot(on_capture=commit_during))
        self.assertEqual(code, goldens_tool.NO_VERDICT_EXIT)
        self.assertIn("changed while blessing", err)
        self.assertFalse(self.goldens.exists())

    def test_shot_names_cannot_leave_the_folder(self) -> None:
        code, _out, err = self.bless(FakeGodot(names=("noon", "../evil")))
        self.assertEqual(code, goldens_tool.NO_VERDICT_EXIT)
        self.assertIn("bad shot names", err)
        self.assertFalse((self.project / "tools" / "land_view" / "evil.png").exists())

    def test_macos_is_refused(self) -> None:
        fake = FakeGodot()
        with mock.patch.object(goldens_tool.sys, "platform", "darwin"):
            code, _out, err = self.bless(fake)
        self.assertEqual(code, goldens_tool.NO_VERDICT_EXIT)
        self.assertIn("Windows and Linux only", err)
        self.assertEqual(fake.captures(), [])

    def test_a_held_lock_blocks_before_godot_runs(self) -> None:
        fake = FakeGodot()
        with goldens_tool.headless_suite.machine_lock(self.lock) as held:
            self.assertTrue(held)
            code, _out, err = self.run_tool(fake, "check")
        self.assertEqual(code, goldens_tool.headless_suite.LOCK_BLOCKED_EXIT)
        self.assertIn("blocked", err)
        self.assertEqual(fake.calls, [])

    def test_a_lock_that_cannot_be_made_is_no_verdict(self) -> None:
        (self.root / "a-file").write_bytes(b"")
        self.lock = self.root / "a-file" / "godot.lock"
        code, _out, _err = self.run_tool(FakeGodot(), "check")
        self.assertEqual(code, goldens_tool.NO_VERDICT_EXIT)

    def test_another_engine_is_refused(self) -> None:
        self.signed_off(FakeGodot())
        fake = FakeGodot(version="4.2.2.stable.official.15073afe3")
        code, _out, err = self.run_tool(fake, "check")
        self.assertEqual(code, goldens_tool.NO_VERDICT_EXIT)
        self.assertIn("version mismatch", err)
        self.assertEqual(fake.captures(), [])

    def test_bless_needs_a_reason(self) -> None:
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            goldens_tool.main(["bless", "--godot", "godot"], runner=FakeGodot(), lock_path=self.lock)

    def test_the_tolerance_is_per_channel_and_sizes_must_match(self) -> None:
        Image.new("RGB", (4, 4), (100, 100, 100)).save(self.root / "a.png")
        Image.new("RGB", (4, 4), (100, 102, 100)).save(self.root / "b.png")
        Image.new("RGB", (2, 2), (100, 100, 100)).save(self.root / "small.png")
        self.assertEqual(goldens_tool.differing_pixels(self.root / "a.png", self.root / "b.png", 2)[0], 0)
        self.assertEqual(goldens_tool.differing_pixels(self.root / "a.png", self.root / "b.png", 1)[0], 16)
        self.assertEqual(goldens_tool.differing_pixels(self.root / "a.png", self.root / "small.png", 255)[0], 16)


if __name__ == "__main__":
    unittest.main()
