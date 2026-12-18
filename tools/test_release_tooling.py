#!/usr/bin/env python3
"""Unit tests for REBLIVION manual release tooling."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

import make_pak
from release_notes import render_notes
from release_version import VersionError, resolve_release


def git(repo: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return completed.stdout.strip()


def init_repo(root: Path, version: str = "0.1.0") -> str:
    git(root, "init")
    git(root, "config", "user.name", "Test User")
    git(root, "config", "user.email", "test@example.com")
    (root / "VERSION").write_text(f"{version}\n", encoding="utf-8")
    git(root, "add", "VERSION")
    git(root, "commit", "-m", "Initial commit")
    return git(root, "rev-parse", "HEAD")


class ReleaseVersionTests(unittest.TestCase):
    def test_first_release_ignores_legacy_nightly_tags(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            head = init_repo(repo, "0.1.0")
            git(repo, "tag", "v0.1.0-nightly.20260406.052327.g1129c509")

            meta = resolve_release(repo, bump_mode="auto", source_sha=head)
            self.assertEqual(meta["version"], "0.1.0")
            self.assertEqual(meta["release_tag"], "v0.1.0")
            self.assertEqual(meta["release_name"], "REBLIVION v0.1.0")
            self.assertEqual(meta["latest_release_tag"], "")
            self.assertEqual(meta["previous_tag"], "")

    def test_auto_bumps_patch_after_release_tag_exists(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            init_repo(repo, "0.1.0")
            git(repo, "tag", "v0.1.0")
            (repo / "README.md").write_text("update\n", encoding="utf-8")
            git(repo, "add", "README.md")
            git(repo, "commit", "-m", "Update docs")
            head = git(repo, "rev-parse", "HEAD")

            meta = resolve_release(repo, bump_mode="auto", source_sha=head)
            self.assertEqual(meta["version"], "0.1.1")
            self.assertEqual(meta["release_tag"], "v0.1.1")
            self.assertEqual(meta["previous_tag"], "v0.1.0")

    def test_auto_honors_manual_version_bump(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            init_repo(repo, "0.1.0")
            git(repo, "tag", "v0.1.0")
            (repo / "VERSION").write_text("0.2.0\n", encoding="utf-8")
            git(repo, "add", "VERSION")
            git(repo, "commit", "-m", "Bump VERSION to 0.2.0")
            head = git(repo, "rev-parse", "HEAD")

            meta = resolve_release(repo, bump_mode="auto", source_sha=head)
            self.assertEqual(meta["version"], "0.2.0")
            self.assertEqual(meta["previous_tag"], "v0.1.0")

    def test_explicit_bump_modes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            init_repo(repo, "0.1.0")
            git(repo, "tag", "v0.1.0")
            head = git(repo, "rev-parse", "HEAD")

            self.assertEqual(
                resolve_release(repo, bump_mode="patch (..x)", source_sha=head)["version"],
                "0.1.1",
            )
            self.assertEqual(
                resolve_release(repo, bump_mode="minor (.x.)", source_sha=head)["version"],
                "0.2.0",
            )
            self.assertEqual(
                resolve_release(repo, bump_mode="major (x..)", source_sha=head)["version"],
                "1.0.0",
            )

    def test_version_override_rejects_regression_and_collision(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            first = init_repo(repo, "0.2.0")
            git(repo, "tag", "v0.2.0")
            (repo / "change.txt").write_text("x\n", encoding="utf-8")
            git(repo, "add", "change.txt")
            git(repo, "commit", "-m", "Next change")
            second = git(repo, "rev-parse", "HEAD")

            with self.assertRaises(VersionError):
                resolve_release(repo, version_override="0.1.9", source_sha=second)

            with self.assertRaises(VersionError):
                resolve_release(repo, version_override="v0.2.0", source_sha=second)

            # Re-running the exact same commit for an existing tag is permitted.
            same = resolve_release(repo, version_override="v0.2.0", source_sha=first)
            self.assertEqual(same["release_tag"], "v0.2.0")

            # Explicit forward override with or without leading 'v' works.
            forward = resolve_release(repo, version_override="v0.3.0", source_sha=second)
            self.assertEqual(forward["version"], "0.3.0")
            self.assertEqual(forward["previous_tag"], "v0.2.0")


class ReleaseNotesTests(unittest.TestCase):
    def test_renders_commits_downloads_and_checksums(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            init_repo(repo, "0.1.0")
            git(repo, "tag", "v0.1.0")
            (repo / "feature.txt").write_text("hello\n", encoding="utf-8")
            git(repo, "add", "feature.txt")
            git(repo, "commit", "-m", "Add plasma balance pass")
            head = git(repo, "rev-parse", "HEAD")

            archive_dir = repo / "dist"
            archive_dir.mkdir()
            (archive_dir / "reblivion-windows-x64-v0.1.1.zip").write_bytes(b"zipdata")
            (archive_dir / "reblivion-leveldesign-v0.1.1.zip").write_bytes(b"lddata")
            checksums = archive_dir / "SHA256SUMS.txt"
            checksums.write_text(
                "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa  reblivion-leveldesign-v0.1.1.zip\n"
                "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb  reblivion-windows-x64-v0.1.1.zip\n",
                encoding="utf-8",
            )

            notes = render_notes(
                repo,
                version="0.1.1",
                release_tag="v0.1.1",
                commit=head,
                previous_tag="v0.1.0",
                repository="themuffinator/REBLIVION",
                summary="Maintenance release with weapon balance tweaks.",
                checksums_path=checksums,
                archive_dir=archive_dir,
                run_url="https://github.com/themuffinator/REBLIVION/actions/runs/123",
                built_at_utc="2026-12-15T15:30:00Z",
            )

            self.assertIn("## REBLIVION v0.1.1", notes)
            self.assertIn("Maintenance release with weapon balance tweaks.", notes)
            self.assertIn("Add plasma balance pass", notes)
            self.assertIn("compare/v0.1.0...v0.1.1", notes)
            self.assertIn("reblivion-windows-x64-v0.1.1.zip", notes)
            self.assertIn("### SHA-256 Checksums", notes)
            self.assertIn("bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", notes)

    def test_prefers_curated_release_notes_when_present(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            head = init_repo(repo, "0.2.0")
            curated = repo / "docs" / "releases" / "v0.2.0.md"
            curated.parent.mkdir(parents=True)
            curated.write_text("### Highlights\n\n- Remastered Hub A.\n", encoding="utf-8")

            notes = render_notes(
                repo,
                version="0.2.0",
                release_tag="v0.2.0",
                commit=head,
            )
            self.assertIn("### Highlights", notes)
            self.assertIn("Remastered Hub A.", notes)
            self.assertNotIn("Initial commit", notes)


class MakePakTests(unittest.TestCase):
    def test_exclude_prefix_omits_matching_directory_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "pack"
            (root / "music").mkdir(parents=True)
            (root / "sound").mkdir(parents=True)
            (root / "music" / "track32.ogg").write_bytes(b"OggS")
            (root / "sound" / "music_cue.wav").write_bytes(b"RIFF")
            (root / "mapdb.json").write_text("{}", encoding="utf-8")

            pak_path = Path(tmp) / "pak0.pak"
            make_pak.build_pak(root, pak_path, exclude_prefixes=("music",))

            with pak_path.open("rb") as pak_file:
                magic, dir_offset, dir_size = make_pak.PAK_HEADER.unpack(pak_file.read(make_pak.PAK_HEADER.size))
                self.assertEqual(magic, make_pak.PAK_MAGIC)
                pak_file.seek(dir_offset)
                names = [
                    make_pak.PAK_ENTRY.unpack(pak_file.read(make_pak.PAK_ENTRY.size))[0]
                    .split(b"\0", 1)[0]
                    .decode("ascii")
                    for _ in range(dir_size // make_pak.PAK_ENTRY.size)
                ]

            self.assertEqual(names, ["mapdb.json", "sound/music_cue.wav"])

    def test_multiple_exclude_prefixes_omit_music_and_video(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "pack"
            (root / "music").mkdir(parents=True)
            (root / "video").mkdir(parents=True)
            (root / "sound").mkdir(parents=True)
            (root / "music" / "track32.ogg").write_bytes(b"OggS")
            (root / "video" / "obintro.ogv").write_bytes(b"OggS")
            (root / "video" / "obintro.cin").write_bytes(b"CIN!")
            (root / "sound" / "cue.wav").write_bytes(b"RIFF")
            (root / "mapdb.json").write_text("{}", encoding="utf-8")

            pak_path = Path(tmp) / "pak0.pak"
            make_pak.build_pak(root, pak_path, exclude_prefixes=("music", "video"))

            with pak_path.open("rb") as pak_file:
                _, dir_offset, dir_size = make_pak.PAK_HEADER.unpack(pak_file.read(make_pak.PAK_HEADER.size))
                pak_file.seek(dir_offset)
                names = [
                    make_pak.PAK_ENTRY.unpack(pak_file.read(make_pak.PAK_ENTRY.size))[0]
                    .split(b"\0", 1)[0]
                    .decode("ascii")
                    for _ in range(dir_size // make_pak.PAK_ENTRY.size)
                ]

            self.assertEqual(names, ["mapdb.json", "sound/cue.wav"])

    def test_skips_non_runtime_compiler_and_os_artifacts_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "pack"
            (root / "maps" / "obl").mkdir(parents=True)
            (root / "sound" / "obworld").mkdir(parents=True)
            (root / "__pycache__").mkdir(parents=True)

            (root / "mapdb.json").write_text("{}", encoding="utf-8")
            (root / "maps" / "obl" / "huba.bsp").write_bytes(b"IBSP")
            (root / "maps" / "obl" / "huba.log").write_text("qbsp log", encoding="utf-8")
            (root / "maps" / "obl" / "huba.prt").write_text("PRT1", encoding="utf-8")
            (root / "maps" / "obl" / "huba.leak.prt").write_text("PRT1", encoding="utf-8")
            (root / "maps" / "obl" / "huba.pts").write_text("0 0 0", encoding="utf-8")
            (root / "maps" / "obl" / "huba.texinfo.json").write_text("{}", encoding="utf-8")
            (root / "sound" / "obworld" / "Voiceover.wav").write_bytes(b"RIFF")
            (root / "sound" / "obworld" / "voiceover.zip").write_bytes(b"PK\x03\x04")
            (root / "sound" / "obworld" / "Thumbs.db").write_bytes(b"\x00")
            (root / ".DS_Store").write_bytes(b"\x00")
            (root / "__pycache__" / "temp.pyc").write_bytes(b"\x00")

            pak_path = Path(tmp) / "pak0.pak"
            make_pak.build_pak(root, pak_path)

            with pak_path.open("rb") as pak_file:
                _, dir_offset, dir_size = make_pak.PAK_HEADER.unpack(pak_file.read(make_pak.PAK_HEADER.size))
                pak_file.seek(dir_offset)
                names = [
                    make_pak.PAK_ENTRY.unpack(pak_file.read(make_pak.PAK_ENTRY.size))[0]
                    .split(b"\0", 1)[0]
                    .decode("ascii")
                    for _ in range(dir_size // make_pak.PAK_ENTRY.size)
                ]

            self.assertEqual(
                names,
                [
                    "mapdb.json",
                    "maps/obl/huba.bsp",
                    "sound/obworld/Voiceover.wav",
                ],
            )


if __name__ == "__main__":
    unittest.main()
