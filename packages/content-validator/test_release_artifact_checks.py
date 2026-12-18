#!/usr/bin/env python3
"""Negative and portability tests for the Gate 0 release artifact contract."""

from __future__ import annotations

import json
import struct
import tempfile
import unittest
from pathlib import Path

from release_artifact_checks import (
    PckFormatError,
    pinned_engine_version,
    read_pck_inventory,
    verify_pck,
    verify_sha256sums,
    write_sha256sums,
)


def _directory(entries: list[str]) -> bytes:
    directory = bytearray(struct.pack("<I", len(entries)))
    for entry in entries:
        encoded = entry.encode("utf-8")
        padded = encoded + (b"\0" * ((4 - (len(encoded) % 4)) % 4))
        directory.extend(struct.pack("<I", len(padded)))
        directory.extend(padded)
        directory.extend(struct.pack("<QQ", 0, 0))
        directory.extend(b"\0" * 16)
        directory.extend(struct.pack("<I", 0))
    return bytes(directory)


class ReleaseArtifactChecksTest(unittest.TestCase):
    @staticmethod
    def _write_synthetic_pck(path: Path, entries: list[str]) -> None:
        """A Godot 4.2 PCK (format 2): the directory follows the header."""
        payload = bytearray(b"GDPC")
        payload.extend(struct.pack("<IIII", 2, 4, 2, 2))
        payload.extend(struct.pack("<IQ", 0, 0))
        payload.extend(struct.pack("<" + ("I" * 16), *([0] * 16)))
        payload.extend(_directory(entries))
        path.write_bytes(payload)

    @staticmethod
    def _write_v3_pck(
        path: Path,
        entries: list[str],
        version: tuple[int, int, int] | None = None,
        directory_offset: int | None = None,
        pack_format: int = 3,
    ) -> None:
        """A Godot 4.4+ PCK (format 3), laid out as Godot 4.6 writes one.

        The header holds the directory's offset, file data comes first, the
        directory sits at the end, and paths are stored without "res://".
        """
        if version is None:
            major, minor = pinned_engine_version()
            version = (major, minor, 3)
        header = bytearray(b"GDPC")
        header.extend(struct.pack("<IIII", pack_format, *version))
        header.extend(struct.pack("<IQQ", 2, 112, 0))  # flags, file base, directory
        header.extend(b"\0" * 64)
        data = bytes(header) + b"\0" * 8 + b"file data" * 7
        stored = [entry.removeprefix("res://") for entry in entries]
        payload = bytearray(data + _directory(stored))
        struct.pack_into("<Q", payload, 32, len(data) if directory_offset is None else directory_offset)
        path.write_bytes(payload)

    def test_reads_godot_4_6_pck_directory_at_its_offset(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            pck = Path(temp) / "synthetic.pck"
            entries = ["res://project.binary", "res://scripts/launch_router.gd"]
            self._write_v3_pck(pck, entries)
            self.assertEqual(read_pck_inventory(pck), set(entries))

    def test_pck_from_another_engine_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            pck = Path(temp) / "synthetic.pck"
            self._write_v3_pck(pck, ["res://project.binary"], version=(4, 7, 2))
            with self.assertRaisesRegex(PckFormatError, "toolchain pins"):
                read_pck_inventory(pck)

    def test_unknown_pck_format_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            pck = Path(temp) / "synthetic.pck"
            self._write_v3_pck(pck, ["res://project.binary"], pack_format=4)
            with self.assertRaisesRegex(PckFormatError, "unsupported PCK format 4"):
                read_pck_inventory(pck)

    def test_pck_directory_offset_must_lie_in_the_file(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            pck = Path(temp) / "synthetic.pck"
            for offset in (8, 1_000_000):
                with self.subTest(offset=offset):
                    self._write_v3_pck(pck, ["res://project.binary"], directory_offset=offset)
                    with self.assertRaisesRegex(PckFormatError, "outside the file"):
                        read_pck_inventory(pck)

    def test_pinned_engine_version_follows_the_toolchain(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            toolchain = Path(temp) / "toolchain.json"
            toolchain.write_text(json.dumps({"godot_version": "4.6.3"}), encoding="utf-8")
            self.assertEqual(pinned_engine_version(toolchain), (4, 6))

    def test_checksum_paths_are_artifact_root_relative_and_verify(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "BuddyRuntime.exe").write_bytes(b"exe")
            (root / "BuddyRuntime.pck").write_bytes(b"pck")
            self.assertEqual(write_sha256sums(root), 2)
            manifest = (root / "SHA256SUMS").read_text(encoding="ascii")
            self.assertIn("  BuddyRuntime.exe\n", manifest)
            self.assertIn("  BuddyRuntime.pck\n", manifest)
            self.assertNotIn(str(root), manifest)
            self.assertEqual(verify_sha256sums(root), [])

    def test_missing_artifact_file_fails_verification(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            payload = root / "BuddyRuntime.exe"
            payload.write_bytes(b"exe")
            write_sha256sums(root)
            payload.unlink()
            self.assertIn(
                "missing artifact file: BuddyRuntime.exe", verify_sha256sums(root)
            )

    def test_mismatched_artifact_file_fails_verification(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            payload = root / "BuddyRuntime.exe"
            payload.write_bytes(b"before")
            write_sha256sums(root)
            payload.write_bytes(b"after")
            self.assertIn(
                "checksum mismatch: BuddyRuntime.exe", verify_sha256sums(root)
            )

    def test_unlisted_artifact_file_fails_verification(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "BuddyRuntime.exe").write_bytes(b"exe")
            write_sha256sums(root)
            (root / "surprise.dll").write_bytes(b"unexpected")
            self.assertIn(
                "unlisted artifact file: surprise.dll", verify_sha256sums(root)
            )

    def test_unexpected_exportable_resource_fails_pck_gate(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            pck = root / "BuddyRuntime.pck"
            contract = root / "shipping_inventory.json"
            expected = ["res://project.binary", "res://scripts/launch_router.gd"]
            self._write_v3_pck(
                pck, expected + ["res://unexpected_exportable_resource.gd"]
            )
            contract.write_text(
                json.dumps(
                    {
                        "export_resources": [],
                        "include_files": [],
                        "pck_files": expected,
                    }
                ),
                encoding="utf-8",
            )
            self.assertEqual(
                verify_pck(pck, contract),
                ["unexpected PCK file: res://unexpected_exportable_resource.gd"],
            )

    def test_reads_padded_godot_4_2_pck_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            pck = Path(temp) / "synthetic.pck"
            self._write_synthetic_pck(pck, ["res://project.binary"])
            self.assertEqual(read_pck_inventory(pck, (4, 2)), {"res://project.binary"})


if __name__ == "__main__":
    unittest.main()
