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
from unittest import mock

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import land_view_goldens as goldens_tool  # noqa: E402

REPORTED = "4.6.3.stable.official.test"
MACHINE = {"engine": "4.6.3-stable (official)", "renderer": "opengl3/gl_compatibility", "gpu": "Test GPU (Test)", "driver": "Test driver 1.0"}
SHOTS = ("noon", "night")
GOLDENS = "tools/land_view/goldens"


class FakeGodot:
    """Answers --version, --import, the capture and git. The capture draws a card on
    grass at x, one pixel further right under --fault=card1px. `changed` maps a
    path to True for a real change or False for line endings only."""

    def __init__(self, *, gpu: str = "Test GPU (Test)", version: str = REPORTED, x: int = 30, **options: Any) -> None:
        self.gpu, self.version, self.x = gpu, version, x
        self.noise, self.raining, self.ignore_fault = (bool(options.get(key)) for key in ("noise", "raining", "ignore_fault"))
        self.changed: dict[str, bool] = options.get("changed", {})
        self.untracked: list[str] = options.get("untracked", [])
        self.heads: list[str] = list(options.get("heads", ["abc123"]))
        self.names: tuple[str, ...] = options.get("names", SHOTS)
        self.calls: list[tuple[list[str], dict[str, str] | None]] = []
        self.renders = 0

    def __call__(self, command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        self.calls.append((list(command), kwargs.get("env")))
        if command[0] == "git":
            return self.git(command, command[3:])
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
            image = Image.new("RGB", (64, 40), (90, 140, 80))
            ImageDraw.Draw(image).rectangle([x, 12, x + 3, 27], fill=(200, 120, 60))
            if self.noise:
                image.putpixel((self.renders, 0), (255, 255, 255))
            image.save(out / f"{name}.png")
        self.renders += 1
        shots = {name: {"file": f"{name}.png", "card_feet": [31.0, 27.0], "raining": self.raining} for name in self.names}
        result = {**MACHINE, "gpu": self.gpu, "fault": fault, "shots": shots}
        return subprocess.CompletedProcess(command, 0, goldens_tool.RESULT_PREFIX + json.dumps(result) + "\n", "")

    def git(self, command: list[str], args: list[str]) -> subprocess.CompletedProcess[str]:
        excluded = [spec[len(":(exclude)") :] for spec in args if spec.startswith(":(exclude)")]

        def listed(paths: list[str]) -> str:
            return "".join(f"{path}\n" for path in paths if not any(path.startswith(prefix + "/") for prefix in excluded))

        if args[0] == "rev-parse":
            return subprocess.CompletedProcess(command, 0, (self.heads.pop(0) if len(self.heads) > 1 else self.heads[0]) + "\n", "")
        if args[0] == "ls-files":
            return subprocess.CompletedProcess(command, 0, listed(self.untracked), "")
        if "--quiet" in args:
            return subprocess.CompletedProcess(command, 1 if self.changed.get(args[-1]) else 0, "", "")
        return subprocess.CompletedProcess(command, 0, listed(list(self.changed)), "")

    def captures(self) -> list[list[str]]:
        return [command for command, _env in self.calls if "-s" in command]


class LandViewGoldensTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.project = self.root / "project"
        self.project.mkdir()
        toolchain = {"godot_version": "4.6.3", "godot_release": "4.6.3-stable", "reported_version": REPORTED}
        (self.project / "toolchain.json").write_text(json.dumps(toolchain), encoding="utf-8")
        self.goldens = self.project / GOLDENS
        self.sheet = self.root / "sheet.png"
        self.lock = self.root / "lock" / "godot.lock"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_tool(self, fake: FakeGodot, *args: str, goldens: Path | None = None) -> tuple[int, str, str]:
        folders = ["--project", str(self.project), "--goldens", str(goldens or self.goldens), "--sheet", str(self.sheet)]
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = goldens_tool.main([*args, "--godot", "godot", *folders], runner=fake, lock_path=self.lock)
        return code, stdout.getvalue(), stderr.getvalue()

    def bless(self, fake: FakeGodot, *extra: str, goldens: Path | None = None) -> tuple[int, str, str]:
        return self.run_tool(fake, "bless", "--reason", "first goldens", *extra, goldens=goldens)

    def manifest(self) -> dict[str, Any]:
        return dict(json.loads((self.goldens / "goldens.json").read_text(encoding="utf-8")))

    def test_bless_records_the_machine_and_a_check_passes(self) -> None:
        fake = FakeGodot()
        code, _out, err = self.bless(fake)
        self.assertEqual(code, 0, err)
        manifest = self.manifest()
        self.assertEqual((manifest["commit"], manifest["reason"]), ("abc123", "first goldens"))
        self.assertEqual(manifest["tolerance"], {"channel": 0, "pixels": 0})
        self.assertEqual({key: manifest[key] for key in goldens_tool.MACHINE_KEYS}, MACHINE)
        self.assertTrue(all(count > 0 for count in manifest["drift_caught"].values()))
        self.assertTrue((self.goldens / ".gdignore").is_file())
        self.assertTrue(self.sheet.is_file())
        self.assertTrue(any("--import" in command for command, _env in fake.calls), "a bless imports the project first")
        code, out, err = self.run_tool(FakeGodot(), "check")
        self.assertEqual(code, 0, err)
        self.assertIn("PASS (2 shots", out)

    def test_a_check_fails_when_the_card_moves(self) -> None:
        self.assertEqual(self.bless(FakeGodot())[0], 0)
        code, _out, err = self.run_tool(FakeGodot(x=31), "check")
        self.assertEqual(code, goldens_tool.FAIL_EXIT)
        self.assertIn("pixels differ", err)
        self.assertTrue(self.sheet.is_file())

    def test_a_check_fails_when_its_tolerance_misses_the_drift(self) -> None:
        self.assertEqual(self.bless(FakeGodot())[0], 0)
        manifest = self.manifest()
        manifest["tolerance"]["pixels"] = 1000
        (self.goldens / "goldens.json").write_text(json.dumps(manifest), encoding="utf-8")
        code, _out, err = self.run_tool(FakeGodot(), "check")
        self.assertEqual(code, goldens_tool.FAIL_EXIT)
        self.assertIn("misses the card moved 1 px", err)

    def test_a_check_fails_when_the_rain_changes(self) -> None:
        self.assertEqual(self.bless(FakeGodot())[0], 0)
        code, _out, err = self.run_tool(FakeGodot(raining=True), "check")
        self.assertEqual(code, goldens_tool.FAIL_EXIT)
        self.assertIn("raining", err)

    def test_another_machine_is_not_comparable(self) -> None:
        self.assertEqual(self.bless(FakeGodot())[0], 0)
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

    def test_bless_refuses_renders_that_do_not_reproduce(self) -> None:
        code, _out, err = self.bless(FakeGodot(noise=True))
        self.assertEqual(code, goldens_tool.FAIL_EXIT)
        self.assertIn("would not reproduce", err)
        self.assertFalse(self.goldens.exists())

    def test_bless_refuses_a_tolerance_that_misses_the_drift(self) -> None:
        code, _out, err = self.bless(FakeGodot(), "--pixels", "1000")
        self.assertEqual(code, goldens_tool.FAIL_EXIT)
        self.assertIn("tighten it", err)
        self.assertFalse(self.goldens.exists())

    def test_a_capture_that_ignores_the_fault_is_no_verdict(self) -> None:
        code, _out, err = self.bless(FakeGodot(ignore_fault=True))
        self.assertEqual(code, goldens_tool.NO_VERDICT_EXIT)
        self.assertIn("ran with fault", err)

    def test_bless_refuses_uncommitted_code(self) -> None:
        for fake in (FakeGodot(changed={"scripts/land_view.gd": True}), FakeGodot(untracked=["scripts/new.gd"])):
            code, _out, err = self.bless(fake)
            self.assertEqual(code, goldens_tool.NO_VERDICT_EXIT)
            self.assertIn("commit the project first", err)
            self.assertEqual(fake.captures(), [])

    def test_bless_ignores_line_endings_and_its_own_folder(self) -> None:
        fake = FakeGodot(changed={"content/x.bif.import": False}, untracked=[f"{GOLDENS}/noon.png"])
        code, _out, err = self.bless(fake)
        self.assertEqual(code, 0, err)

    def test_bless_deletes_only_its_own_old_goldens(self) -> None:
        stray = self.root / "pictures"
        stray.mkdir()
        (stray / "holiday.png").write_bytes(b"not a golden")
        code, _out, err = self.bless(FakeGodot(), goldens=stray)
        self.assertEqual(code, goldens_tool.NO_VERDICT_EXIT)
        self.assertIn("not a goldens folder", err)
        self.assertTrue((stray / "holiday.png").is_file())
        self.assertEqual(self.bless(FakeGodot())[0], 0)
        manifest = self.manifest()
        manifest["shots"]["dusk"] = {"sha256": "0"}
        (self.goldens / "goldens.json").write_text(json.dumps(manifest), encoding="utf-8")
        (self.goldens / "dusk.png").write_bytes(b"an old golden")
        (self.goldens / "holiday.png").write_bytes(b"not a golden")
        self.assertEqual(self.bless(FakeGodot())[0], 0)
        self.assertFalse((self.goldens / "dusk.png").exists())
        self.assertTrue((self.goldens / "holiday.png").is_file())

    def test_the_goldens_follow_the_project(self) -> None:
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            argv = ["bless", "--reason", "r", "--godot", "godot", "--project", str(self.project), "--sheet", str(self.sheet)]
            code = goldens_tool.main(argv, runner=FakeGodot(), lock_path=self.lock)
        self.assertEqual(code, 0, stderr.getvalue())
        self.assertTrue((self.project / GOLDENS / "goldens.json").is_file())

    def test_bless_refuses_a_folder_holding_the_project(self) -> None:
        code, _out, err = self.bless(FakeGodot(), goldens=self.root)
        self.assertEqual(code, goldens_tool.NO_VERDICT_EXIT)
        self.assertIn("holding the project", err)

    def test_the_bless_sheet_shows_the_old_goldens_and_the_change(self) -> None:
        self.assertEqual(self.bless(FakeGodot())[0], 0)
        self.assertEqual(self.bless(FakeGodot(x=31))[0], 0)
        with Image.open(self.sheet) as sheet:
            old, marked = sheet.convert("RGB").crop((0, 44, 64, 84)), sheet.convert("RGB").crop((128, 44, 192, 84))
        self.assertNotEqual(old.getextrema(), ((255, 255), (255, 255), (255, 255)), "the old golden is on the sheet")
        self.assertIn((255, 0, 0), list(marked.getdata()), "the moved card is marked in red")

    def test_every_godot_run_has_no_save_and_a_scratch_user_folder(self) -> None:
        fake = FakeGodot()
        self.assertEqual(self.bless(fake)[0], 0)
        self.assertEqual(len(fake.captures()), 3)
        for command, env in fake.calls:
            if command[0] == "git":
                continue
            self.assertEqual(command[command.index("--") + 1], "--no-save", command)
            assert env is not None
            scratch = env["APPDATA"]
            for key in ("APPDATA", "LOCALAPPDATA", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
                self.assertEqual(env[key], scratch, key)
                self.assertNotEqual(env[key], os.environ.get(key), key)
            self.assertFalse(Path(scratch).exists(), "the scratch folder is removed after the run")

    def test_bless_refuses_a_checkout_that_changed_meanwhile(self) -> None:
        code, _out, err = self.bless(FakeGodot(heads=["abc123", "def456"]))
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

    def test_another_engine_is_refused(self) -> None:
        self.assertEqual(self.bless(FakeGodot())[0], 0)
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
