#!/usr/bin/env python3
"""Unit tests for land_view_goldens.py, with a fake Godot and git (no Godot needed)."""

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
from typing import Any

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import land_view_goldens as goldens_tool  # noqa: E402

REPORTED = "4.6.3.stable.official.test"
MACHINE = {
    "engine": "4.6.3-stable (official)",
    "renderer": "opengl3/gl_compatibility",
    "gpu": "Test GPU (Test)",
    "driver": "Test driver 1.0",
    "size": [64, 40],
}
SHOTS = ("noon", "night")


class FakeGodot:
    """Answers --version, --import, the capture and git. The capture draws a card on
    grass, one pixel to the right under --fault=card1px."""

    def __init__(self, *, version: str = REPORTED, gpu: str = "Test GPU (Test)", noise: bool = False, dirty: str = "") -> None:
        self.version, self.gpu, self.noise, self.dirty = version, gpu, noise, dirty
        self.calls: list[tuple[list[str], dict[str, str] | None]] = []
        self.renders = 0

    def __call__(self, command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        self.calls.append((list(command), kwargs.get("env")))
        if command[0] == "git":
            answer = {"rev-parse": "abc123\n", "diff": self.dirty}.get(command[3], "")
            return subprocess.CompletedProcess(command, 0, answer, "")
        if "--version" in command:
            return subprocess.CompletedProcess(command, 0, self.version + "\n", "")
        if "--import" in command:
            return subprocess.CompletedProcess(command, 0, "", "")
        user = command[command.index("--") + 1 :]
        out = Path(next(arg for arg in user if arg.startswith("--out="))[len("--out=") :])
        out.mkdir(parents=True, exist_ok=True)
        x = 30 + (1 if "--fault=card1px" in user else 0)
        for name in SHOTS:
            image = Image.new("RGB", (64, 40), (90, 140, 80))
            ImageDraw.Draw(image).rectangle([x, 12, x + 3, 27], fill=(200, 120, 60))
            if self.noise:
                image.putpixel((self.renders, 0), (255, 255, 255))
            image.save(out / f"{name}.png")
        self.renders += 1
        shots = {name: {"file": f"{name}.png", "card_feet": [31.0, 27.0], "raining": False} for name in SHOTS}
        result = {**MACHINE, "gpu": self.gpu, "fault": "", "shots": shots}
        return subprocess.CompletedProcess(command, 0, goldens_tool.RESULT_PREFIX + json.dumps(result) + "\n", "")

    def captures(self) -> list[list[str]]:
        return [command for command, _env in self.calls if "-s" in command]


class LandViewGoldensTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.project = root / "project"
        (self.project / ".godot").mkdir(parents=True)
        toolchain = {"godot_version": "4.6.3", "godot_release": "4.6.3-stable", "reported_version": REPORTED}
        (self.project / "toolchain.json").write_text(json.dumps(toolchain), encoding="utf-8")
        self.goldens = root / "goldens"
        self.sheet = root / "sheet.png"
        self.lock = root / "lock" / "godot.lock"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_tool(self, fake: FakeGodot, *args: str) -> tuple[int, str, str]:
        paths = ["--godot", "godot", "--project", str(self.project), "--goldens", str(self.goldens), "--sheet", str(self.sheet)]
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = goldens_tool.main([*args, *paths], runner=fake, lock_path=self.lock)
        return code, stdout.getvalue(), stderr.getvalue()

    def bless(self, fake: FakeGodot, *extra: str) -> tuple[int, str, str]:
        return self.run_tool(fake, "bless", "--approved-by", "owner", "--reason", "first goldens", *extra)

    def test_bless_records_the_machine_and_a_check_passes(self) -> None:
        code, _out, err = self.bless(FakeGodot())
        self.assertEqual(code, 0, err)
        manifest = json.loads((self.goldens / "goldens.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["commit"], "abc123")
        self.assertEqual(manifest["approved_by"], "owner")
        self.assertEqual(manifest["tolerance"], {"channel": 0, "pixels": 0})
        self.assertEqual({key: manifest[key] for key in goldens_tool.MACHINE_KEYS}, MACHINE)
        self.assertTrue(all(count > 0 for count in manifest["drift_caught"].values()))
        self.assertTrue((self.goldens / ".gdignore").is_file())
        self.assertTrue(self.sheet.is_file())
        code, out, err = self.run_tool(FakeGodot(), "check")
        self.assertEqual(code, 0, err)
        self.assertIn("PASS (2 shots)", out)

    def test_a_check_fails_on_a_one_pixel_drift(self) -> None:
        self.assertEqual(self.bless(FakeGodot())[0], 0)
        self.sheet.unlink()
        code, _out, err = self.run_tool(FakeGodot(), "check", "--fault", "card1px")
        self.assertEqual(code, 1)
        self.assertIn("FAIL", err)
        self.assertTrue(self.sheet.is_file())

    def test_another_machine_is_not_comparable(self) -> None:
        self.assertEqual(self.bless(FakeGodot())[0], 0)
        code, _out, err = self.run_tool(FakeGodot(gpu="Other GPU (Other)"), "check")
        self.assertEqual(code, goldens_tool.NOT_COMPARABLE_EXIT)
        self.assertIn("not comparable", err)

    def test_a_golden_changed_without_a_bless_is_refused(self) -> None:
        self.assertEqual(self.bless(FakeGodot())[0], 0)
        Image.new("RGB", (64, 40), (0, 0, 0)).save(self.goldens / "noon.png")
        fake = FakeGodot()
        code, _out, err = self.run_tool(fake, "check")
        self.assertEqual(code, 1)
        self.assertIn("noon.png is not the golden", err)
        self.assertEqual(fake.captures(), [])

    def test_bless_refuses_renders_that_do_not_reproduce(self) -> None:
        code, _out, err = self.bless(FakeGodot(noise=True))
        self.assertEqual(code, 1)
        self.assertIn("would not reproduce", err)
        self.assertFalse((self.goldens / "goldens.json").exists())

    def test_bless_refuses_a_tolerance_that_lets_drift_pass(self) -> None:
        code, _out, err = self.bless(FakeGodot(), "--pixels", "1000")
        self.assertEqual(code, 1)
        self.assertIn("tighten it", err)
        self.assertFalse((self.goldens / "goldens.json").exists())

    def test_bless_refuses_uncommitted_code(self) -> None:
        fake = FakeGodot(dirty="apps/runtime-godot/scripts/land_view.gd\n")
        code, _out, err = self.bless(fake)
        self.assertEqual(code, 1)
        self.assertIn("commit the code first", err)
        self.assertEqual(fake.captures(), [])

    def test_every_godot_run_has_no_save_and_a_scratch_appdata(self) -> None:
        fake = FakeGodot()
        self.assertEqual(self.bless(fake)[0], 0)
        godot_runs = [(command, env) for command, env in fake.calls if command[0] != "git"]
        self.assertEqual(len(fake.captures()), 3)
        for command, env in godot_runs:
            self.assertEqual(command[command.index("--") + 1], "--no-save", command)
            assert env is not None
            self.assertNotEqual(env["APPDATA"], os.environ.get("APPDATA"))
            self.assertEqual(env["APPDATA"], env["XDG_DATA_HOME"])
            self.assertFalse(Path(env["APPDATA"]).exists(), "the scratch folder is removed after the run")

    def test_a_held_lock_blocks_before_godot_runs(self) -> None:
        fake = FakeGodot()
        with goldens_tool.headless_suite.machine_lock(self.lock) as held:
            self.assertTrue(held)
            code, _out, err = self.run_tool(fake, "check")
        self.assertEqual(code, goldens_tool.headless_suite.LOCK_BLOCKED_EXIT)
        self.assertIn("blocked", err)
        self.assertEqual(fake.calls, [])

    def test_another_engine_is_refused(self) -> None:
        self.assertEqual(self.bless(FakeGodot())[0], 0)
        fake = FakeGodot(version="4.2.2.stable.official.15073afe3")
        code, _out, err = self.run_tool(fake, "check")
        self.assertEqual(code, 1)
        self.assertIn("version mismatch", err)
        self.assertEqual(fake.captures(), [])

    def test_bless_needs_who_signed_off(self) -> None:
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.run_tool(FakeGodot(), "bless", "--reason", "no approver")

    def test_the_channel_tolerance_is_per_channel(self) -> None:
        root = Path(self._tmp.name)
        Image.new("RGB", (4, 4), (100, 100, 100)).save(root / "a.png")
        Image.new("RGB", (4, 4), (100, 102, 100)).save(root / "b.png")
        self.assertEqual(goldens_tool.differing_pixels(root / "a.png", root / "b.png", 2)[0], 0)
        self.assertEqual(goldens_tool.differing_pixels(root / "a.png", root / "b.png", 1)[0], 16)


if __name__ == "__main__":
    unittest.main()
