#!/usr/bin/env python3
"""The land view's golden images: check them, or bless new ones.

tools/land_view/capture.gd renders the shipped land view from a made-up buddy,
with a real renderer, a fixed clock and fixed cameras. `check` compares those
shots with the goldens in tools/land_view/goldens/, and on every run proves it
still sees the card moved by one pixel. `bless` writes new goldens, and a sheet
of old against new for the owner's sign-off. See apps/runtime-godot/README.md
("Land view goldens").

    python apps/runtime-godot/tools/land_view_goldens.py check --godot <exe>
    python apps/runtime-godot/tools/land_view_goldens.py bless --godot <exe> --reason "<why>"

Exit codes: 0 pass, 1 the images fail, 2 usage, 3 not comparable on this
machine, 4 no verdict (the tool could not run), 75 another Godot run holds the
machine lock.
"""

from __future__ import annotations

import argparse
import datetime
import functools
import hashlib
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from PIL import Image, ImageChops, ImageDraw

PROJECT_DEFAULT = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "packages" / "content-validator"))
import headless_suite  # noqa: E402

CAPTURE_SCRIPT = "res://tools/land_view/capture.gd"
# Inside the project being rendered, unless --goldens says otherwise.
GOLDENS_IN_PROJECT = Path("tools") / "land_view" / "goldens"
MANIFEST = "goldens.json"
RESULT_PREFIX = "land_view_capture: RESULT "
NO_SAVE_ARG = "--no-save"
# capture.gd runs only with its user folder inside a scratch folder holding this.
SCRATCH_MARKER = "land_view_scratch"
FAULT = "card1px"
# A verdict only means something where these match the goldens'.
MACHINE_KEYS = ("engine", "renderer", "gpu", "driver")
# Godot's user, cache and config folders all go to each run's scratch folder.
SCRATCH_ENV = ("APPDATA", "LOCALAPPDATA", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME")
SHOT_NAME = re.compile(r"[a-z][a-z0-9_]*")
SHA256 = re.compile(r"[0-9a-f]{64}")
TIMEOUT_SECONDS = 300
FAIL_EXIT = 1
NOT_COMPARABLE_EXIT = 3
NO_VERDICT_EXIT = 4

Runner = Callable[..., subprocess.CompletedProcess[str]]


class GoldenError(Exception):
    """A run that ends early; the message says why, the code what it means."""

    def __init__(self, message: str, code: int = NO_VERDICT_EXIT) -> None:
        super().__init__(message)
        self.code = code


def _output(*streams: object) -> str:
    return "".join(s.decode("utf-8", "replace") if isinstance(s, bytes) else s if isinstance(s, str) else "" for s in streams)


def run_godot(runner: Runner, godot: str, args: list[str], user_args: list[str], shots: Path | None = None) -> subprocess.CompletedProcess[str]:
    """Every Godot launch: --no-save first, and a scratch user folder of its own,
    marked so the capture can tell it from a real one. A capture draws into a new
    folder inside it, copied to `shots` before the scratch folder goes."""
    with tempfile.TemporaryDirectory(prefix="land_view_appdata_", ignore_cleanup_errors=True) as scratch:
        (Path(scratch) / SCRATCH_MARKER).touch()
        drawn = Path(scratch) / "shots"
        out = [f"--out={drawn}"] if shots is not None else []
        env = dict(os.environ, **{key: scratch for key in SCRATCH_ENV})
        try:
            result = runner(
                [godot, *args, "--", NO_SAVE_ARG, f"--scratch={scratch}", *out, *user_args],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
                timeout=TIMEOUT_SECONDS,
                env=env,
            )
        except subprocess.TimeoutExpired as exc:
            raise GoldenError(f"Godot timed out after {TIMEOUT_SECONDS} s: {args}\n{_output(exc.stdout, exc.stderr)[-1500:]}") from exc
        except OSError as exc:
            raise GoldenError(f"cannot run Godot ({godot}): {exc}") from exc
        if shots is not None and drawn.is_dir():
            shutil.copytree(drawn, shots)
        return result


def prepare(runner: Runner, godot: str, project: Path) -> None:
    """The engine CI pins, and a fresh import. The capture itself checks that the
    art it draws is the committed files, so a failed import cannot pass."""
    if sys.platform not in ("win32", "linux"):
        raise GoldenError(f"Windows and Linux only: on {sys.platform} Godot's user folder cannot be moved to a scratch folder")
    try:
        expected = headless_suite.load_toolchain(project / "toolchain.json")["reported_version"]
    except (OSError, ValueError, KeyError) as exc:
        raise GoldenError(f"cannot read toolchain.json: {exc}") from exc
    result = run_godot(runner, godot, ["--version"], [])
    reported = (result.stdout + result.stderr).strip()
    if result.returncode != 0 or reported != expected:
        raise GoldenError(f"Godot version mismatch: want exactly {expected!r}, got {reported!r}")
    # Like the headless suite: an import can exit 1 and still work.
    run_godot(runner, godot, ["--headless", "--path", str(project), "--import"], [])


def shot_names(names: Iterable[Any]) -> list[str]:
    """Shot names become file names, so they may not reach outside their folder."""
    checked = sorted(str(name) for name in names)
    bad = [name for name in checked if not SHOT_NAME.fullmatch(name)]
    if bad or not checked:
        raise GoldenError(f"bad shot names: {bad or 'none'}")
    return checked


def capture(runner: Runner, godot: str, project: Path, out: Path, fault: str = "") -> dict[str, Any]:
    user_args = [f"--fault={fault}"] if fault else []
    args = ["--path", str(project), "--rendering-driver", "opengl3", "-s", CAPTURE_SCRIPT]
    result = run_godot(runner, godot, args, user_args, shots=out)
    lines = [line for line in result.stdout.splitlines() if line.startswith(RESULT_PREFIX)]
    # As in the headless suite, an error line fails it whatever the exit code.
    errors = [line for line in _output(result.stdout, result.stderr).splitlines() if headless_suite.STARTUP_ERROR_PATTERN.search(line)]
    if result.returncode != 0 or len(lines) != 1 or errors:
        raise GoldenError(f"the capture failed (exit {result.returncode}):\n{_output(result.stdout, result.stderr).strip()[-1500:]}")
    try:
        data = json.loads(lines[0][len(RESULT_PREFIX) :])
        names = shot_names(data["shots"])
        wrong = [key for key in MACHINE_KEYS if not isinstance(data[key], str) or not data[key].strip()]
        wrong += [name for name in names if not _shot_ok(data["shots"][name], name)]
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise GoldenError(f"the capture's result is not one it could give: {exc!r}") from exc
    if wrong:
        raise GoldenError(f"the capture's result is not one it could give: bad {wrong}")
    if not all((out / f"{name}.png").is_file() for name in names):
        raise GoldenError("the capture reported images it did not write")
    if data.get("fault") != fault:
        raise GoldenError(f"the capture ran with fault {data.get('fault')!r}, not {fault!r}")
    return dict(data)


def _shot_ok(shot: Any, name: str) -> bool:
    feet = shot.get("card_feet") if isinstance(shot, dict) else None
    return (
        shot.get("file") == f"{name}.png"
        and isinstance(shot.get("raining"), bool)
        and isinstance(feet, list)
        and len(feet) == 2
        and all(isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) for value in feet)
    )


def _size(path: Path) -> tuple[int, int]:
    with Image.open(path) as image:
        return image.size


def measured_drift(clean: dict[str, Any], clean_dir: Path, drifted: dict[str, Any], drifted_dir: Path, channel: int) -> dict[str, int]:
    """Per shot, the pixels the 1 px fault changes, against the clean render of the
    same run, not a golden, so no other difference can count as catching it. The
    two captures must agree on everything but the card, which must have moved
    1 px right."""
    if {key: clean[key] for key in MACHINE_KEYS} != {key: drifted[key] for key in MACHINE_KEYS} or set(clean["shots"]) != set(drifted["shots"]):
        raise GoldenError("the clean and the drifted capture disagree on the machine or the shots")
    caught = {}
    for name in sorted(clean["shots"]):
        (x, y), (moved_x, moved_y) = clean["shots"][name]["card_feet"], drifted["shots"][name]["card_feet"]
        if abs(moved_x - x - 1.0) > 0.05 or abs(moved_y - y) > 0.05:
            raise GoldenError(f"{name}: the fault moved the card from {[x, y]} to {[moved_x, moved_y]}, not 1 px right")
        if clean["shots"][name]["raining"] != drifted["shots"][name]["raining"]:
            raise GoldenError(f"{name}: the clean and the drifted capture disagree on the rain")
        if _size(clean_dir / f"{name}.png") != _size(drifted_dir / f"{name}.png"):
            raise GoldenError(f"{name}: the drifted render is another size")
        caught[name] = differing_pixels(clean_dir / f"{name}.png", drifted_dir / f"{name}.png", channel)[0]
    return caught


def differing_pixels(golden: Path, new: Path, channel: int) -> tuple[int, Image.Image]:
    """How many pixels differ by more than `channel` in R, G, B or A, and a mask of
    where. Images of different sizes differ everywhere."""
    with Image.open(golden) as golden_file, Image.open(new) as new_file:
        old, fresh = golden_file.convert("RGBA"), new_file.convert("RGBA")
    if old.size != fresh.size:
        return max(old.width * old.height, fresh.width * fresh.height), Image.new("L", fresh.size, 255)
    worst = functools.reduce(ImageChops.lighter, ImageChops.difference(old, fresh).split())
    mask = worst.point([0 if value <= channel else 255 for value in range(256)])
    return mask.histogram()[255], mask


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _publish(path: Path, data: bytes) -> None:
    """Write `path` whole through a new file of its own beside it, then put it in
    place, so nothing already at `path` or near it, file or link, is written
    through."""
    handle = tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", suffix=".partial", delete=False)
    try:
        with handle:
            handle.write(data)
        os.replace(handle.name, path)
    except BaseException:
        Path(handle.name).unlink(missing_ok=True)
        raise


def write_sheet(path: Path, title: str, rows: Sequence[tuple[str, Path | None, Path | None]], channel: int) -> None:
    """One row per shot: the golden, the new image, and the new one faded with every
    differing pixel in red. A shot with no golden before, or none now, says so.
    Labels give the start of each sha256. Written whole, then put in place."""
    width, height = _size(next(image for row in rows for image in row[1:] if image is not None))
    caption = 22
    sheet = Image.new("RGB", (width * 3, caption + len(rows) * (height + caption)), "white")
    draw = ImageDraw.Draw(sheet)
    draw.text((6, 4), title, fill="black")
    for index, (name, golden, new) in enumerate(rows):
        top = caption + index * (height + caption)
        if golden is not None:
            with Image.open(golden) as golden_file:
                sheet.paste(golden_file.convert("RGB"), (0, top + caption))
        if new is None:
            assert golden is not None
            draw.text((6, top + 4), f"{name}: golden {_sha256(golden)[:12]} | REMOVED: this bless drops it", fill="black")
            continue
        with Image.open(new) as new_file:
            fresh = new_file.convert("RGB")
        mask = Image.new("L", fresh.size, 0)
        label = f"{name}: no golden before | new {_sha256(new)[:12]}"
        if golden is not None:
            count, mask = differing_pixels(golden, new, channel)
            label = f"{name}: golden {_sha256(golden)[:12]} | new {_sha256(new)[:12]} | {count} pixels differ"
        sheet.paste(fresh, (width, top + caption))
        faded = Image.blend(fresh, Image.new("RGB", fresh.size, "white"), 0.6)
        sheet.paste(Image.composite(Image.new("RGB", fresh.size, (255, 0, 0)), faded, mask), (width * 2, top + caption))
        draw.text((6, top + 4), label, fill="black")
    path.parent.mkdir(parents=True, exist_ok=True)
    buffer = io.BytesIO()
    sheet.save(buffer, format="PNG")
    _publish(path, buffer.getvalue())


def _count_ok(value: Any, most: float = math.inf) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= most


def load_manifest(goldens: Path, mismatch: str, code: int) -> dict[str, Any]:
    """goldens.json, whole and well formed, after checking each golden is the file
    it blessed. A mismatch raises `mismatch` with exit `code`."""
    try:
        manifest: dict[str, Any] = json.loads((goldens / MANIFEST).read_text(encoding="utf-8"))
        digests = {name: manifest["shots"][name]["sha256"] for name in shot_names(manifest["shots"])}
        tolerance = manifest["tolerance"]
        wrong = [key for key in (*MACHINE_KEYS, "commit") if not isinstance(manifest[key], str) or not manifest[key].strip()]
        wrong += [] if _count_ok(tolerance["channel"], 255) and _count_ok(tolerance["pixels"]) else ["tolerance"]
        wrong += [
            name
            for name, digest in digests.items()
            if not (isinstance(digest, str) and SHA256.fullmatch(digest) and _shot_ok(manifest["shots"][name], name))
        ]
    except FileNotFoundError as exc:
        raise GoldenError(f"no goldens in {goldens}: bless them first") from exc
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise GoldenError(f"cannot read {MANIFEST}: {exc!r}") from exc
    if wrong:
        raise GoldenError(f"cannot read {MANIFEST}: bad {wrong}")
    for name, digest in digests.items():
        path = goldens / f"{name}.png"
        if not path.is_file() or _sha256(path) != digest:
            raise GoldenError(f"{name}.png is not the golden {MANIFEST} blessed: {mismatch}", code)
    return manifest


def old_shots(goldens: Path) -> list[str]:
    """The shots of the goldens a bless replaces, each checked against the old
    goldens.json. Bless deletes only those files, so it refuses a folder that holds
    anything else and no goldens.json."""
    if not goldens.exists():
        return []
    if not (goldens / MANIFEST).is_file():
        if any(entry.name != ".gdignore" for entry in goldens.iterdir()):
            raise GoldenError(f"{goldens} holds files but no {MANIFEST}: not a goldens folder")
        return []
    return shot_names(load_manifest(goldens, "fix the goldens folder before blessing", NO_VERDICT_EXIT)["shots"])


def _git(runner: Runner, project: Path, *args: str) -> subprocess.CompletedProcess[str]:
    try:
        return runner(
            ["git", "-C", str(project), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="surrogateescape",
            check=False,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise GoldenError(f"cannot run git: {exc}") from exc


def committed_head(runner: Runner, project: Path, goldens: Path) -> str:
    """HEAD of the project's checkout, refusing any change in it, the goldens folder
    included, so goldens.json names the commit that rendered them and the sheet's
    old goldens are the committed ones. A new file is a change whatever its name,
    and so is a file git ignores in the goldens folder; only a tracked .import file
    (Godot's import rewrites some) may differ in its line endings alone. A goldens
    folder git ignores is refused: nothing in it would show as changed."""

    def git(*args: str) -> subprocess.CompletedProcess[str]:
        return _git(runner, project, *args)

    inside = goldens.relative_to(project).as_posix()
    # --no-index: ignored even where a file was added by force.
    if git("check-ignore", "-q", "--no-index", "--", f"{inside}/{MANIFEST}").returncode == 0:
        raise GoldenError(f"git ignores {goldens}: bless writes goldens only where git tracks them")
    head = git("rev-parse", "HEAD")
    # -z: names as they are, not quoted.
    changed = git("diff", "--name-only", "-z", "--relative", "HEAD", "--", ".")
    new = git("ls-files", "--others", "--exclude-standard", "-z", "--", ".")
    hidden = git("ls-files", "--others", "--ignored", "--exclude-standard", "-z", "--", f":(literal){inside}")
    if any(done.returncode != 0 for done in (head, changed, new, hidden)):
        raise GoldenError(f"cannot read the git checkout at {project}")

    def line_endings_only(path: str) -> bool:
        return path.endswith(".import") and git("diff", "--quiet", "--ignore-cr-at-eol", "HEAD", "--", f":(literal){path}").returncode == 0

    dirty = [path for done in (new, hidden) for path in done.stdout.split("\0") if path]
    dirty += [path for path in changed.stdout.split("\0") if path and not line_endings_only(path)]
    if any(path.startswith(inside + "/") for path in dirty):
        raise GoldenError(f"{goldens} holds goldens not committed: commit them with the owner's sign-off, or discard them, then bless")
    if dirty:
        raise GoldenError("commit the project first, so goldens.json names what rendered them; changed: " + ", ".join(dirty[:8]))
    return head.stdout.strip()


def committed_goldens(runner: Runner, project: Path, goldens: Path, names: Iterable[str]) -> None:
    """check compares only against goldens as committed: ones blessed or edited
    since have no sign-off yet."""
    files = [f":(literal){(goldens / name).relative_to(project).as_posix()}" for name in (MANIFEST, *(f"{shot}.png" for shot in names))]
    tracked = _git(runner, project, "ls-files", "--error-unmatch", "--", *files)
    same = _git(runner, project, "diff", "--quiet", "HEAD", "--", *files)
    if tracked.returncode != 0 or same.returncode != 0:
        raise GoldenError(f"{goldens} is not the committed goldens: check compares only against goldens committed with the owner's sign-off")


def check(*, runner: Runner, godot: str, project: Path, goldens: Path, sheet: Path) -> int:
    if not goldens.is_relative_to(project):
        raise GoldenError(f"check compares only against goldens committed in the project: {goldens}")
    manifest = load_manifest(goldens, "bless again, with the owner's sign-off", FAIL_EXIT)
    committed_goldens(runner, project, goldens, manifest["shots"])
    channel, allowed = manifest["tolerance"]["channel"], manifest["tolerance"]["pixels"]
    prepare(runner, godot, project)
    with tempfile.TemporaryDirectory(prefix="land_view_check_", ignore_cleanup_errors=True) as tmp:
        clean, drifted = Path(tmp) / "clean", Path(tmp) / "drifted"
        result = capture(runner, godot, project, clean)
        mismatch = [f"{key}: goldens {manifest[key]!r}, here {result[key]!r}" for key in MACHINE_KEYS if manifest[key] != result[key]]
        if mismatch:
            raise GoldenError("not comparable on this machine:\n  " + "\n  ".join(mismatch), NOT_COMPARABLE_EXIT)
        drifts = measured_drift(result, clean, capture(runner, godot, project, drifted, FAULT), drifted, channel)
        failures: list[str] = []
        rows: list[tuple[str, Path | None, Path | None]] = []
        for name in sorted(set(manifest["shots"]) | set(result["shots"])):
            if name not in result["shots"] or name not in manifest["shots"]:
                failures.append(f"{name}: in the {'goldens' if name in manifest['shots'] else 'capture'} only")
                continue
            count, drift = differing_pixels(goldens / f"{name}.png", clean / f"{name}.png", channel)[0], drifts[name]
            print(f"land_view_goldens[{name}]: {count} pixels differ (allowed {allowed}); the 1 px drift changes {drift}")
            if count > allowed:
                failures.append(f"{name}: {count} pixels differ")
                rows.append((name, goldens / f"{name}.png", clean / f"{name}.png"))
            # The drift must show above what differs anyway, which may be noise.
            elif drift - count <= allowed:
                failures.append(f"{name}: the compare misses the card moved 1 px ({drift} pixels change, {count} differ anyway, {allowed} allowed)")
            shot, golden = result["shots"][name], manifest["shots"][name]
            for key in ("raining", "card_feet"):
                if shot.get(key) != golden.get(key):
                    failures.append(f"{name}: {key} is {shot.get(key)!r}, the golden's {golden.get(key)!r}")
        if rows:
            write_sheet(sheet, "check: golden | new | differing pixels in red", rows, channel)
    if failures:
        print("land_view_goldens: FAIL\n  " + "\n  ".join(failures), file=sys.stderr)
        if rows:
            print(f"land_view_goldens: diff sheet {sheet}", file=sys.stderr)
        return FAIL_EXIT
    print(f"land_view_goldens: PASS ({len(manifest['shots'])} shots, and the 1 px drift caught in each)")
    return 0


def bless(*, runner: Runner, godot: str, project: Path, goldens: Path, sheet: Path, reason: str, channel: int, pixels: int) -> int:
    if project.is_relative_to(goldens):
        raise GoldenError(f"--goldens must be a folder of its own, not one holding the project: {goldens}")
    if not goldens.is_relative_to(project):
        raise GoldenError(f"bless writes goldens only inside the project, where git shows they were signed off: {goldens}")
    commit = committed_head(runner, project, goldens)
    replaced = old_shots(goldens)
    prepare(runner, godot, project)
    with tempfile.TemporaryDirectory(prefix="land_view_bless_", ignore_cleanup_errors=True) as tmp:
        first, second, drifted = (Path(tmp) / name for name in ("first", "second", "drifted"))
        result = capture(runner, godot, project, first)
        again = capture(runner, godot, project, second)
        caught = measured_drift(result, first, capture(runner, godot, project, drifted, FAULT), drifted, channel)
        names = shot_names(result["shots"])
        if (
            {key: again[key] for key in MACHINE_KEYS} != {key: result[key] for key in MACHINE_KEYS}
            or set(again["shots"]) != set(names)
            or any(again["shots"][name][key] != result["shots"][name][key] for name in names for key in ("raining", "card_feet"))
        ):
            raise GoldenError("two captures disagree on the machine, the shots, the rain or the card")
        noise = {name: differing_pixels(first / f"{name}.png", second / f"{name}.png", channel)[0] for name in names}
        unstable = [name for name in names if noise[name] > pixels]
        if unstable:
            raise GoldenError(f"two renders differ beyond the tolerance in {unstable}: these goldens would not reproduce", FAIL_EXIT)
        # The drift must show above the noise between the two clean renders.
        missed = [name for name in names if caught[name] - noise[name] <= pixels]
        if missed:
            raise GoldenError(f"the tolerance lets the card move 1 px unseen in {missed}: tighten it", FAIL_EXIT)
        clash = [name for name in names if name not in replaced and os.path.lexists(goldens / f"{name}.png")]
        if clash:
            raise GoldenError(f"{goldens} already holds {clash}, which no golden owns: move them away first")
        if committed_head(runner, project, goldens) != commit:
            raise GoldenError("the checkout changed while blessing: bless again")
        rows = [
            (name, goldens / f"{name}.png" if name in replaced else None, first / f"{name}.png" if name in names else None)
            for name in sorted(set(replaced) | set(names))
        ]
        write_sheet(sheet, f"bless: old golden | new golden | differing pixels in red ({reason})", rows, channel)
        goldens.mkdir(parents=True, exist_ok=True)
        if not os.path.lexists(goldens / ".gdignore"):
            _publish(goldens / ".gdignore", b"")
        for name in set(replaced) - set(names):
            (goldens / f"{name}.png").unlink(missing_ok=True)
        for name in names:
            _publish(goldens / f"{name}.png", (first / f"{name}.png").read_bytes())
    manifest = {
        "reason": reason,
        "blessed_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "commit": commit,
        **{key: result[key] for key in MACHINE_KEYS},
        "tolerance": {"channel": channel, "pixels": pixels},
        # Pixels the card moved 1 px changed, per shot: what the compare catches.
        "drift_caught": caught,
        "shots": {name: {**result["shots"][name], "sha256": _sha256(goldens / f"{name}.png")} for name in names},
    }
    _publish(goldens / MANIFEST, (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    print(f"land_view_goldens: blessed {len(names)} goldens at {commit[:12]}; the 1 px drift changes {caught}")
    print(f"land_view_goldens: the owner signs off on this sheet before the goldens are committed: {sheet}")
    return 0


def _reason(value: str) -> str:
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
        command.add_argument("--goldens", type=Path, help="default: <project>/tools/land_view/goldens")
        command.add_argument("--sheet", type=Path, default=Path(tempfile.gettempdir()) / f"land_view_{name}_sheet.png")
    blessing = commands.choices["bless"]
    blessing.add_argument("--reason", type=_reason, required=True, help="why the view's pixels changed")
    blessing.add_argument("--channel", type=_count, default=0, help="how far R, G, B or A may differ and still match")
    blessing.add_argument("--pixels", type=_count, default=0, help="how many pixels a shot may have that differ")
    args = parser.parse_args(argv)
    lock = lock_path if lock_path is not None else headless_suite.default_machine_lock_path()
    try:
        project = args.project.resolve()
        goldens = (args.goldens or project / GOLDENS_IN_PROJECT).resolve()
        # Its folder resolved, not the file: a link there is replaced, not followed.
        sheet = args.sheet.parent.resolve() / args.sheet.name
        # The sheet is written over: never onto the project or the goldens.
        if sheet.suffix.lower() != ".png" or sheet.is_relative_to(project) or sheet.is_relative_to(goldens):
            raise GoldenError(f"--sheet must be a .png outside the project and the goldens: {sheet}")
        with headless_suite.machine_lock(lock) as held:
            if not held:
                print(f"land_view_goldens: blocked: another Godot suite or capture holds the machine lock ({lock}); run one at a time", file=sys.stderr)
                return headless_suite.LOCK_BLOCKED_EXIT
            if args.command == "check":
                return check(runner=runner, godot=args.godot, project=project, goldens=goldens, sheet=sheet)
            return bless(
                runner=runner,
                godot=args.godot,
                project=project,
                goldens=goldens,
                sheet=sheet,
                reason=args.reason,
                channel=args.channel,
                pixels=args.pixels,
            )
    except GoldenError as exc:
        print(f"land_view_goldens: {exc}", file=sys.stderr)
        return exc.code
    except OSError as exc:
        print(f"land_view_goldens: {exc}", file=sys.stderr)
        return NO_VERDICT_EXIT


if __name__ == "__main__":
    raise SystemExit(main())
