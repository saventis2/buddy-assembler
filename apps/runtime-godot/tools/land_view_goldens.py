#!/usr/bin/env python3
"""The land view's golden images: check them, or bless new ones.

tools/land_view/capture.gd renders the shipped land view from a made-up buddy,
with a real renderer, a fixed clock, fixed cameras and the shipped card art.
This compares those images with the goldens in tools/land_view/goldens/, or
blesses new ones. See apps/runtime-godot/README.md ("Land view goldens").

    python apps/runtime-godot/tools/land_view_goldens.py check --godot <exe> [--fault card1px]
    python apps/runtime-godot/tools/land_view_goldens.py bless --godot <exe> \\
        --approved-by <owner> --reason "<why the view changed>"

goldens.json records the commit, engine, renderer, GPU and driver that made the
goldens, and the tolerance. Another machine renders other pixels, so a check
there stops as "not comparable" (exit 3) instead of giving a verdict.

Blessing renders three times. Two renders must match within the tolerance (the
goldens reproduce), and one with the card moved a pixel must not (the compare
catches drift). Only then does it write the goldens, and a sheet of old against
new for the owner's sign-off. `check --fault card1px` shows a check failing on
that drift.

Every run holds the machine lock (one Godot suite or capture at a time; a
blocked run exits 75), and starts Godot with --no-save and a fresh scratch
APPDATA, so the save files and the real user folder are never touched.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable, Sequence

from PIL import Image, ImageChops, ImageDraw

PROJECT_DEFAULT = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "packages" / "content-validator"))
import headless_suite  # noqa: E402

CAPTURE_SCRIPT = "res://tools/land_view/capture.gd"
GOLDENS_DEFAULT = PROJECT_DEFAULT / "tools" / "land_view" / "goldens"
MANIFEST = "goldens.json"
RESULT_PREFIX = "land_view_capture: RESULT "
NO_SAVE_ARG = "--no-save"
FAULT = "card1px"
# A verdict only means something where these match the goldens'.
MACHINE_KEYS = ("engine", "renderer", "gpu", "driver", "size")
TIMEOUT_SECONDS = 300
NOT_COMPARABLE_EXIT = 3

Runner = Callable[..., subprocess.CompletedProcess[str]]


class GoldenError(Exception):
    """A run that cannot give a verdict; the message says why."""

    def __init__(self, message: str, code: int = 1) -> None:
        super().__init__(message)
        self.code = code


def run_godot(runner: Runner, godot: str, args: list[str], user_args: list[str]) -> subprocess.CompletedProcess[str]:
    """Every Godot launch: --no-save first, and a scratch APPDATA of its own."""
    with tempfile.TemporaryDirectory(prefix="land_view_appdata_", ignore_cleanup_errors=True) as scratch:
        env = dict(os.environ, APPDATA=scratch, XDG_DATA_HOME=scratch)
        try:
            return runner(
                [godot, *args, "--", NO_SAVE_ARG, *user_args],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
                timeout=TIMEOUT_SECONDS,
                env=env,
            )
        except subprocess.TimeoutExpired as exc:
            raise GoldenError(f"Godot timed out after {TIMEOUT_SECONDS} s: {args}") from exc
        except OSError as exc:
            raise GoldenError(f"cannot run Godot ({godot}): {exc}") from exc


def prepare(runner: Runner, godot: str, project: Path) -> None:
    """The exact engine CI pins, and an imported project."""
    try:
        expected = headless_suite.load_toolchain(project / "toolchain.json")["reported_version"]
    except (OSError, ValueError, KeyError) as exc:
        raise GoldenError(f"cannot read toolchain.json: {exc}") from exc
    result = run_godot(runner, godot, ["--version"], [])
    reported = (result.stdout + result.stderr).strip()
    if result.returncode != 0 or reported != expected:
        raise GoldenError(f"Godot version mismatch: want exactly {expected!r}, got {reported!r}")
    if not (project / ".godot").exists():
        print("land_view_goldens: first run, importing the project")
        # Like the headless suite: an import can exit 1 and still work.
        run_godot(runner, godot, ["--headless", "--path", str(project), "--import"], [])


def capture(runner: Runner, godot: str, project: Path, out: Path, fault: str = "") -> dict[str, Any]:
    user_args = [f"--out={out}"] + ([f"--fault={fault}"] if fault else [])
    args = ["--path", str(project), "--rendering-driver", "opengl3", "-s", CAPTURE_SCRIPT]
    result = run_godot(runner, godot, args, user_args)
    lines = [line for line in result.stdout.splitlines() if line.startswith(RESULT_PREFIX)]
    if result.returncode != 0 or len(lines) != 1:
        tail = (result.stdout + result.stderr).strip()[-1500:]
        raise GoldenError(f"the capture failed (exit {result.returncode}):\n{tail}")
    try:
        data = json.loads(lines[0][len(RESULT_PREFIX) :])
    except ValueError as exc:
        raise GoldenError(f"the capture's result is not JSON: {exc}") from exc
    shots = data.get("shots") if isinstance(data, dict) else None
    if not isinstance(shots, dict) or not shots or not all((out / f"{name}.png").is_file() for name in shots):
        raise GoldenError("the capture reported no images, or images it did not write")
    return data


def differing_pixels(golden: Path, new: Path, channel: int) -> tuple[int, Image.Image]:
    """How many pixels differ by more than `channel` in R, G or B, and a mask of where."""
    with Image.open(golden) as golden_file, Image.open(new) as new_file:
        old, fresh = golden_file.convert("RGB"), new_file.convert("RGB")
    if old.size != fresh.size:
        return fresh.size[0] * fresh.size[1], Image.new("L", fresh.size, 255)
    red, green, blue = ImageChops.difference(old, fresh).split()
    worst = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    mask = worst.point([0 if value <= channel else 255 for value in range(256)])
    return mask.histogram()[255], mask


def write_sheet(path: Path, title: str, rows: Sequence[tuple[str, Path | None, Path]], channel: int) -> None:
    """One row per shot: the golden, the new render, and the new one faded with every
    differing pixel in red."""
    with Image.open(rows[0][2]) as first:
        width, height = first.size
    caption = 22
    sheet = Image.new("RGB", (width * 3, caption + len(rows) * (height + caption)), "white")
    draw = ImageDraw.Draw(sheet)
    draw.text((6, 4), title, fill="black")
    for index, (name, golden, new) in enumerate(rows):
        top = caption + index * (height + caption)
        with Image.open(new) as new_file:
            fresh = new_file.convert("RGB")
        if golden is not None and golden.is_file():
            count, mask = differing_pixels(golden, new, channel)
            with Image.open(golden) as golden_file:
                sheet.paste(golden_file.convert("RGB"), (0, top + caption))
            label = f"{name}: golden | new | {count} pixels differ"
        else:
            mask = Image.new("L", fresh.size, 0)
            label = f"{name}: no golden before | new"
        sheet.paste(fresh, (width, top + caption))
        faded = Image.blend(fresh, Image.new("RGB", fresh.size, "white"), 0.6)
        sheet.paste(Image.composite(Image.new("RGB", fresh.size, (255, 0, 0)), faded, mask), (width * 2, top + caption))
        draw.text((6, top + 4), label, fill="black")
    path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(path)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_manifest(goldens: Path) -> dict[str, Any]:
    """goldens.json, after checking each golden is the file it blessed."""
    try:
        manifest: dict[str, Any] = json.loads((goldens / MANIFEST).read_text(encoding="utf-8"))
        shots = {str(name): str(shot["sha256"]) for name, shot in manifest["shots"].items()}
        int(manifest["tolerance"]["channel"]), int(manifest["tolerance"]["pixels"])
    except FileNotFoundError as exc:
        raise GoldenError(f"no goldens in {goldens}: bless them first") from exc
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise GoldenError(f"cannot read {MANIFEST}: {exc!r}") from exc
    for name, digest in shots.items():
        path = goldens / f"{name}.png"
        if not path.is_file() or _sha256(path) != digest:
            raise GoldenError(f"{name}.png is not the golden {MANIFEST} blessed: bless again, with the owner's sign-off")
    return manifest


def machine_differences(manifest: dict[str, Any], result: dict[str, Any]) -> list[str]:
    return [f"{key}: goldens {manifest.get(key)!r}, here {result.get(key)!r}" for key in MACHINE_KEYS if manifest.get(key) != result.get(key)]


def clean_commit(runner: Runner, repo: Path, goldens: Path) -> str:
    """HEAD, refusing a checkout with changes outside the goldens: goldens.json must
    name the commit that rendered them. Line-ending churn from an import is no change."""
    try:
        keep_out = [f":(exclude){goldens.resolve().relative_to(repo.resolve()).as_posix()}"]
    except ValueError:
        keep_out = []

    def git(*args: str) -> subprocess.CompletedProcess[str]:
        try:
            return runner(["git", "-C", str(repo), *args], capture_output=True, text=True, check=False, timeout=60)
        except OSError as exc:
            raise GoldenError(f"cannot run git: {exc}") from exc

    head = git("rev-parse", "HEAD")
    changed = git("diff", "--name-only", "--ignore-cr-at-eol", "HEAD", "--", ".", *keep_out)
    new = git("ls-files", "--others", "--exclude-standard", "--", ".", *keep_out)
    if head.returncode != 0 or changed.returncode != 0 or new.returncode != 0:
        raise GoldenError("cannot read the git checkout")
    dirty = (changed.stdout + new.stdout).splitlines()
    if dirty:
        raise GoldenError("commit the code first, so goldens.json names what rendered them; changed: " + ", ".join(dirty[:8]))
    return head.stdout.strip()


def check(*, runner: Runner, godot: str, project: Path, goldens: Path, sheet: Path, fault: str) -> int:
    manifest = load_manifest(goldens)
    channel, allowed = int(manifest["tolerance"]["channel"]), int(manifest["tolerance"]["pixels"])
    prepare(runner, godot, project)
    with tempfile.TemporaryDirectory(prefix="land_view_check_", ignore_cleanup_errors=True) as tmp:
        out = Path(tmp)
        result = capture(runner, godot, project, out, fault)
        mismatch = machine_differences(manifest, result)
        if mismatch:
            raise GoldenError("not comparable on this machine:\n  " + "\n  ".join(mismatch), NOT_COMPARABLE_EXIT)
        failures: list[str] = []
        rows: list[tuple[str, Path | None, Path]] = []
        for name in sorted(set(manifest["shots"]) | set(result["shots"])):
            if name not in result["shots"] or name not in manifest["shots"]:
                failures.append(f"{name}: in the {'goldens' if name in manifest['shots'] else 'capture'} only")
                continue
            count, _mask = differing_pixels(goldens / f"{name}.png", out / f"{name}.png", channel)
            print(f"land_view_goldens[{name}]: {count} pixels differ (allowed {allowed})")
            if count > allowed:
                failures.append(f"{name}: {count} pixels differ")
                rows.append((name, goldens / f"{name}.png", out / f"{name}.png"))
        if rows:
            write_sheet(sheet, f"check{' --fault ' + fault if fault else ''}: golden | new | differing pixels in red", rows, channel)
    if failures:
        print("land_view_goldens: FAIL\n  " + "\n  ".join(failures), file=sys.stderr)
        if rows:
            print(f"land_view_goldens: diff sheet {sheet}", file=sys.stderr)
        return 1
    print(f"land_view_goldens: PASS ({len(manifest['shots'])} shots)")
    return 0


def bless(
    *,
    runner: Runner,
    godot: str,
    project: Path,
    goldens: Path,
    sheet: Path,
    approved_by: str,
    reason: str,
    channel: int,
    pixels: int,
) -> int:
    commit = clean_commit(runner, REPO_ROOT, goldens)
    prepare(runner, godot, project)
    with tempfile.TemporaryDirectory(prefix="land_view_bless_", ignore_cleanup_errors=True) as tmp:
        first, second, drifted = (Path(tmp) / name for name in ("first", "second", "drifted"))
        result = capture(runner, godot, project, first)
        capture(runner, godot, project, second)
        capture(runner, godot, project, drifted, FAULT)
        names = sorted(result["shots"])
        unstable = [name for name in names if differing_pixels(first / f"{name}.png", second / f"{name}.png", channel)[0] > pixels]
        if unstable:
            raise GoldenError(f"two renders differ beyond the tolerance in {unstable}: these goldens would not reproduce")
        caught = {name: differing_pixels(first / f"{name}.png", drifted / f"{name}.png", channel)[0] for name in names}
        missed = [name for name in names if caught[name] <= pixels]
        if missed:
            raise GoldenError(f"the tolerance lets a 1 px drift of the card pass in {missed}: tighten it")
        rows = [(name, goldens / f"{name}.png", first / f"{name}.png") for name in names]
        write_sheet(sheet, f"bless: old golden | new golden | differing pixels in red ({reason})", rows, channel)
        goldens.mkdir(parents=True, exist_ok=True)
        (goldens / ".gdignore").touch()
        for stale in goldens.glob("*.png"):
            if stale.stem not in result["shots"]:
                stale.unlink()
        for name in names:
            shutil.copyfile(first / f"{name}.png", goldens / f"{name}.png")
    manifest = {
        "approved_by": approved_by,
        "reason": reason,
        "blessed_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "commit": commit,
        **{key: result[key] for key in MACHINE_KEYS},
        "tolerance": {"channel": channel, "pixels": pixels},
        # Pixels a 1 px drift of the card changed, per shot: the compare's catch.
        "drift_caught": caught,
        "shots": {name: {**result["shots"][name], "sha256": _sha256(goldens / f"{name}.png")} for name in names},
    }
    (goldens / MANIFEST).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"land_view_goldens: blessed {len(names)} goldens at {commit[:12]}; drift caught {caught}")
    print(f"land_view_goldens: sheet for the owner's sign-off: {sheet}")
    return 0


def _text(value: str) -> str:
    if not value.strip():
        raise argparse.ArgumentTypeError("must not be empty")
    return value.strip()


def _count(value: str) -> int:
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("must be 0 or more")
    return number


def main(argv: list[str] | None = None, runner: Runner = subprocess.run, lock_path: Path | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "bless"):
        command = commands.add_parser(name)
        command.add_argument("--godot", required=True)
        command.add_argument("--project", type=Path, default=PROJECT_DEFAULT)
        command.add_argument("--goldens", type=Path, default=GOLDENS_DEFAULT)
        command.add_argument("--sheet", type=Path, default=Path(tempfile.gettempdir()) / f"land_view_{name}_sheet.png")
    commands.choices["check"].add_argument("--fault", choices=[FAULT], default="", help="move the card a pixel: the check must fail")
    blessing = commands.choices["bless"]
    blessing.add_argument("--approved-by", type=_text, required=True, help="who signed off on the sheet (the owner)")
    blessing.add_argument("--reason", type=_text, required=True, help="why the view's pixels changed")
    blessing.add_argument("--channel", type=_count, default=0, help="how far R, G or B may differ and still match")
    blessing.add_argument("--pixels", type=_count, default=0, help="how many pixels a shot may have that differ")
    args = parser.parse_args(argv)
    lock = lock_path if lock_path is not None else headless_suite.default_machine_lock_path()
    with headless_suite.machine_lock(lock) as held:
        if not held:
            print(f"land_view_goldens: blocked: another Godot suite or capture holds the machine lock ({lock}); run one at a time", file=sys.stderr)
            return headless_suite.LOCK_BLOCKED_EXIT
        project, goldens = args.project.resolve(), args.goldens.resolve()
        try:
            if args.command == "check":
                return check(runner=runner, godot=args.godot, project=project, goldens=goldens, sheet=args.sheet, fault=args.fault)
            return bless(
                runner=runner,
                godot=args.godot,
                project=project,
                goldens=goldens,
                sheet=args.sheet,
                approved_by=args.approved_by,
                reason=args.reason,
                channel=args.channel,
                pixels=args.pixels,
            )
        except GoldenError as exc:
            print(f"land_view_goldens: {exc}", file=sys.stderr)
            return exc.code


if __name__ == "__main__":
    raise SystemExit(main())
