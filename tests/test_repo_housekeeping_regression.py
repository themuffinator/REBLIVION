"""Regression tests guarding repository layout, editor FGD sync, packaging, and project hygiene."""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import unittest
import xml.etree.ElementTree as ET


REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_ROOT = REPO_ROOT / "src"
MSBUILD_NS = {"ms": "http://schemas.microsoft.com/developer/msbuild/2003"}

BASE_QUAKE2_FGDS = (
    REPO_ROOT / "editor" / "netradiant-custom" / "gamepacks" / "reblivion.game" / "baseq2" / "Quake2.fgd",
    REPO_ROOT / "editor" / "viberadiant" / "gamepacks" / "reblivion.game" / "baseq2" / "Quake2.fgd",
    REPO_ROOT / "editor" / "trenchbroom" / "games" / "REBLIVION" / "Quake2.fgd",
)

OVERLAY_REBLIVION_FGDS = (
    REPO_ROOT / "editor" / "netradiant-custom" / "gamepacks" / "reblivion.game" / "reblivion" / "REBLIVION.fgd",
    REPO_ROOT / "editor" / "viberadiant" / "gamepacks" / "reblivion.game" / "reblivion" / "REBLIVION.fgd",
    REPO_ROOT / "editor" / "trenchbroom" / "games" / "REBLIVION" / "REBLIVION.fgd",
)


class RepoHousekeepingRegressionTest(unittest.TestCase):
    def test_no_stray_test_modules_at_repo_root(self) -> None:
        root_tests = sorted(p.name for p in REPO_ROOT.glob("test_*.py"))
        self.assertEqual(
            root_tests,
            [],
            f"Regression test modules belong under tests/ (or tools/), not repo root: {root_tests}",
        )

    def test_editor_fgd_overlays_match_generator(self) -> None:
        completed = subprocess.run(
            [sys.executable, str(REPO_ROOT / "tools" / "generate_reblivion_entity_defs.py"), "--check"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(
            completed.returncode,
            0,
            f"FGD sync check failed:\nSTDOUT:\n{completed.stdout}\nSTDERR:\n{completed.stderr}",
        )

    def test_editor_packs_avoid_duplicate_base_fgds(self) -> None:
        stale_nrc_monolith = (
            REPO_ROOT / "editor" / "netradiant-custom" / "gamepacks" / "reblivion.game" / "reblivion" / "Quake2.fgd"
        )
        self.assertFalse(
            stale_nrc_monolith.exists(),
            "NRC pack should use baseq2/Quake2.fgd + reblivion/REBLIVION.fgd without a duplicate reblivion/Quake2.fgd",
        )

        for overlay_path in OVERLAY_REBLIVION_FGDS:
            text = overlay_path.read_text(encoding="utf-8")
            self.assertNotIn("= worldspawn", text, f"Overlay FGD should not duplicate base Quake2.fgd: {overlay_path}")

    def test_base_quake2_fgds_stay_aligned_on_runtime_flags(self) -> None:
        required_snippets = (
            '2 : "Reverse / Touch Pain (Oblivion)" : 0',
            '4 : "X Axis / Loop (Oblivion)" : 0',
            '16 : "Pain on Touch / Animated Fast (Oblivion)" : 0',
            'rotate(vector) : "Oblivion Rotate Delta" : "0 0 0"',
            '4 : "Sight" : 0',
            '262144 : "No Item Drop" : 0',
            '524288 : "Scenic" : 0',
            '8 : "Hyperblaster" : 0',
            '32 : "Guardian" : 0',
            '64 : "Heat-Seeking Missiles" : 0',
            '16 : "Machine Gun" : 0',
            '64 : "Heatbeam" : 0',
            '128 : "Thin" : 0',
        )
        for fgd_path in BASE_QUAKE2_FGDS:
            text = fgd_path.read_text(encoding="utf-8")
            for snippet in required_snippets:
                self.assertIn(snippet, text, f"{fgd_path.relative_to(REPO_ROOT)} missing {snippet!r}")

    def test_packaging_scripts_exclude_loose_music_and_video_from_pak(self) -> None:
        install_script = (REPO_ROOT / "tools" / "install_oblivion_dev.ps1").read_text(encoding="utf-8")
        release_script = (REPO_ROOT / "tools" / "windows_release.ps1").read_text(encoding="utf-8")

        self.assertIn("--exclude music --exclude video", install_script)
        self.assertIn('"--exclude",\n    "music",\n    "--exclude",\n    "video"', release_script)
        self.assertFalse(
            (REPO_ROOT / "pack" / "video" / "idlog.cin").exists(),
            "Unused idlog.cin should not remain in pack/video/ (preserved in references/)",
        )

    def test_vcxproj_and_filters_match_src_tree(self) -> None:
        proj = ET.parse(SRC_ROOT / "game.vcxproj")
        proj_cpp = {
            el.attrib["Include"].replace("\\", "/")
            for el in proj.findall(".//ms:ClCompile", MSBUILD_NS)
            if "Include" in el.attrib
        }
        proj_h = {
            el.attrib["Include"].replace("\\", "/")
            for el in proj.findall(".//ms:ClInclude", MSBUILD_NS)
            if "Include" in el.attrib
        }

        filt = ET.parse(SRC_ROOT / "game.vcxproj.filters")
        filt_cpp = {
            el.attrib["Include"].replace("\\", "/")
            for el in filt.findall(".//ms:ClCompile", MSBUILD_NS)
            if "Include" in el.attrib
        }
        filt_h = {
            el.attrib["Include"].replace("\\", "/")
            for el in filt.findall(".//ms:ClInclude", MSBUILD_NS)
            if "Include" in el.attrib
        }

        disk_cpp = {
            p.relative_to(SRC_ROOT).as_posix()
            for p in SRC_ROOT.rglob("*.cpp")
            if "x64" not in p.relative_to(SRC_ROOT).parts
        }
        disk_h = {
            p.relative_to(SRC_ROOT).as_posix()
            for p in SRC_ROOT.rglob("*.h")
            if "x64" not in p.relative_to(SRC_ROOT).parts
        }

        self.assertEqual(proj_cpp, disk_cpp)
        self.assertEqual(proj_h, disk_h)
        self.assertEqual(filt_cpp, proj_cpp)
        self.assertEqual(filt_h, proj_h)


if __name__ == "__main__":
    unittest.main()
