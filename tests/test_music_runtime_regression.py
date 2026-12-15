from pathlib import Path
import re
import struct
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import make_pak  # noqa: E402

G_LOCAL_HEADER = REPO_ROOT / "src" / "g_local.h"
G_SPAWN_SOURCE = REPO_ROOT / "src" / "g_spawn.cpp"
G_TARGET_SOURCE = REPO_ROOT / "src" / "g_target.cpp"
INSTALL_SCRIPT = REPO_ROOT / "tools" / "install_oblivion_dev.ps1"
RELEASE_SCRIPT = REPO_ROOT / "tools" / "windows_release.ps1"
MUSIC_DIR = REPO_ROOT / "pack" / "music"
PACK_OBL_MAPS = REPO_ROOT / "pack" / "maps" / "obl"
SRC_OBL_MAPS = REPO_ROOT / "src" / "maps" / "obl"

EXPECTED_TRACK_NUMBERS = tuple(range(32, 40))
EXPECTED_TRACK_FILES = tuple(f"track{num:02d}.ogg" for num in EXPECTED_TRACK_NUMBERS)


def extract_function_block(source: str, function_name: str) -> str:
    search_start = 0
    match = None
    while True:
        idx = source.find(function_name, search_start)
        if idx == -1:
            raise AssertionError(f"Function {function_name} not found")
        brace_idx = source.find("{", idx)
        semi_idx = source.find(";", idx)
        if brace_idx != -1 and (semi_idx == -1 or brace_idx < semi_idx):
            match = idx
            start = brace_idx + 1
            break
        search_start = idx + len(function_name)

    depth = 1
    idx = start
    while idx < len(source) and depth > 0:
        char = source[idx]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
        idx += 1

    return source[match:idx]


def resolve_oblivion_track(track: int) -> int:
    if 2 <= track <= 9:
        return track + 30
    return track


def read_pak_entries(pak_path: Path) -> list[str]:
    with pak_path.open("rb") as pak_file:
        magic, dir_offset, dir_size = make_pak.PAK_HEADER.unpack(pak_file.read(make_pak.PAK_HEADER.size))
        if magic != make_pak.PAK_MAGIC:
            raise AssertionError(f"Unexpected PAK magic: {magic!r}")
        pak_file.seek(dir_offset)
        entries: list[str] = []
        for _ in range(dir_size // make_pak.PAK_ENTRY.size):
            raw_name, _offset, _size = make_pak.PAK_ENTRY.unpack(pak_file.read(make_pak.PAK_ENTRY.size))
            entries.append(raw_name.split(b"\0", 1)[0].decode("ascii"))
        return entries


def extract_worldspawn_sounds(entity_text: str) -> str | None:
    match = re.search(r"\{\s*(.*?)(?:\n\s*\{|\n\s*\})", entity_text, re.S)
    if not match:
        return None
    for key, value in re.findall(r'"([^"]+)"\s+"([^"]*)"', match.group(1)):
        if key.lower() == "sounds":
            return value
    return None


class MusicRuntimeRegressionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.g_local = G_LOCAL_HEADER.read_text(encoding="utf-8")
        cls.g_spawn = G_SPAWN_SOURCE.read_text(encoding="utf-8")
        cls.g_target = G_TARGET_SOURCE.read_text(encoding="utf-8")
        cls.install_script = INSTALL_SCRIPT.read_text(encoding="utf-8")
        cls.release_script = RELEASE_SCRIPT.read_text(encoding="utf-8")

    def test_resolve_cdtrack_declared_and_remaps_oblivion_tracks(self) -> None:
        self.assertIn("int32_t G_ResolveCDTrack(int32_t track);", self.g_local)
        block = extract_function_block(self.g_spawn, "int32_t G_ResolveCDTrack(")
        self.assertIn('!Q_strncasecmp(level.mapname, "obl/", 4)', block)
        self.assertIn("OBLIVION_CDTRACK_MIN", block)
        self.assertIn("OBLIVION_CDTRACK_MAX", block)
        self.assertIn("track + OBLIVION_CDTRACK_OFFSET", block)

    def test_worldspawn_and_targets_route_numeric_tracks_through_resolver(self) -> None:
        worldspawn = extract_function_block(self.g_spawn, "void SP_worldspawn(")
        self.assertIn('gi.configstring(CS_CDTRACK, st.music);', worldspawn)
        self.assertIn('gi.configstring(CS_CDTRACK, G_Fmt("{}", G_ResolveCDTrack(ent->sounds)).data());', worldspawn)

        target_goal = extract_function_block(self.g_target, "USE(use_target_goal)")
        self.assertIn('G_ResolveCDTrack(ent->sounds)', target_goal)

        target_camera = extract_function_block(self.g_target, "USE(use_target_camera)")
        self.assertIn('G_ResolveCDTrack(self->sounds)', target_camera)

        target_music = extract_function_block(self.g_target, "USE(use_target_music)")
        self.assertIn('G_ResolveCDTrack(ent->sounds)', target_music)

    def test_all_oblivion_soundtrack_ogg_files_are_valid_vorbis(self) -> None:
        for track_name in EXPECTED_TRACK_FILES:
            track_path = MUSIC_DIR / track_name
            self.assertTrue(track_path.is_file(), f"Missing soundtrack file: {track_path}")
            header = track_path.read_bytes()[:4096]
            self.assertTrue(header.startswith(b"OggS"), f"{track_name} does not start with OggS")
            self.assertIn(b"\x01vorbis", header, f"{track_name} missing Vorbis identification header")
            self.assertIn(b"\x03vorbis", header, f"{track_name} missing Vorbis comment header")

    def test_every_oblivion_map_sounds_key_resolves_to_bundled_track(self) -> None:
        resolved_tracks: set[int] = set()

        for bsp_path in sorted(PACK_OBL_MAPS.glob("*.bsp")):
            data = bsp_path.read_bytes()
            ent_off, ent_len = struct.unpack_from("<ii", data, 8)
            ents = data[ent_off : ent_off + ent_len].decode("latin-1", errors="replace")
            sounds = extract_worldspawn_sounds(ents)
            if sounds and sounds != "0":
                track_num = resolve_oblivion_track(int(sounds))
                self.assertIn(track_num, EXPECTED_TRACK_NUMBERS, f"{bsp_path.name} resolved to missing track {track_num}")
                resolved_tracks.add(track_num)

        for map_path in sorted(SRC_OBL_MAPS.glob("*.map")):
            sounds = extract_worldspawn_sounds(map_path.read_text(encoding="latin-1", errors="replace"))
            if sounds and sounds != "0":
                track_num = resolve_oblivion_track(int(sounds))
                self.assertIn(track_num, EXPECTED_TRACK_NUMBERS, f"{map_path.name} resolved to missing track {track_num}")
                resolved_tracks.add(track_num)

        self.assertEqual(resolved_tracks, set(EXPECTED_TRACK_NUMBERS))

    def test_make_pak_exclude_omits_music_directory_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "pack"
            (root / "music").mkdir(parents=True)
            (root / "maps" / "obl").mkdir(parents=True)
            (root / "sound").mkdir(parents=True)

            (root / "mapdb.json").write_text("{}", encoding="utf-8")
            (root / "music" / "track32.ogg").write_bytes(b"OggSfake")
            (root / "maps" / "obl" / "huba.bsp").write_bytes(b"IBSP")
            (root / "sound" / "music_box.wav").write_bytes(b"RIFF")

            filtered_pak = Path(tmp) / "filtered.pak"
            make_pak.build_pak(root, filtered_pak, exclude_prefixes=("music",))
            filtered_entries = read_pak_entries(filtered_pak)
            self.assertNotIn("music/track32.ogg", filtered_entries)
            self.assertIn("mapdb.json", filtered_entries)
            self.assertIn("maps/obl/huba.bsp", filtered_entries)
            self.assertIn("sound/music_box.wav", filtered_entries)

            full_pak = Path(tmp) / "full.pak"
            make_pak.build_pak(root, full_pak)
            self.assertIn("music/track32.ogg", read_pak_entries(full_pak))

    def test_staging_and_release_scripts_stage_loose_music_and_exclude_from_pak(self) -> None:
        for script_name, content in (
            ("install_oblivion_dev.ps1", self.install_script),
            ("windows_release.ps1", self.release_script),
        ):
            for track_name in EXPECTED_TRACK_FILES:
                self.assertIn(f'"{track_name}"', content, f"{script_name} missing {track_name}")
            self.assertIn("music", content, f"{script_name} missing music staging")
            self.assertIn("--exclude", content, f"{script_name} missing --exclude music for make_pak.py")

        self.assertIn('"$StageFolderName/music/$musicTrackName"', self.release_script)


if __name__ == "__main__":
    unittest.main()
