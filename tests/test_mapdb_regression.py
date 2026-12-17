import json
from pathlib import Path
import re
import struct
import unittest


REPO_ROOT = Path(__file__).resolve().parent.parent
MAPDB_PATH = REPO_ROOT / "pack" / "mapdb.json"
OBSTART_PATH = REPO_ROOT / "pack" / "obstart.cfg"
PACK_DIR = REPO_ROOT / "pack"
INSTALL_SCRIPT = REPO_ROOT / "tools" / "install_oblivion_dev.ps1"
RELEASE_SCRIPT = REPO_ROOT / "tools" / "windows_release.ps1"

EXPECTED_DM_MAPS = {
	"obl/centrifuge": "The Centrifuge",
	"obl/friction": "Friction",
	"obl/icepick": "Icepick",
	"obl/medieval": "Get Medieval",
}

EXPECTED_UNIT_ENTRIES = (
	"*obintro.cin+obl/huba",
	"*obl/hubb",
	"*obl/hubc",
	"*obl/hubd",
)

EXPECTED_UNIT_LEVELS = {
	1: ("obintro.cin", "obl/huba", "obl/comm1", "obl/comm2", "obl/comm3", "obl/sheild1"),
	2: ("obl/hubb", "obl/w1", "obl/w2", "obl/w3", "obl/w4", "obl/w5"),
	3: ("obl/hubc", "obl/barrack1df", "obl/barrack1", "obl/barracko", "obl/barrack2", "obl/barrack3", "obl/research1"),
	4: ("obl/hubd", "obl/harvester1", "obl/harvester2", "obl/harvester3", "obl/space1", "obl/space2", "obl/obboss"),
}


def read_bsp_worldspawn_message(bsp_path: Path) -> str | None:
	data = bsp_path.read_bytes()
	ent_ofs, ent_len = struct.unpack_from("<ii", data, 8)
	ent_text = data[ent_ofs : ent_ofs + ent_len].rstrip(b"\x00").decode("latin-1", errors="replace")
	match = re.search(r"\{([^}]*)\}", ent_text)
	if not match:
		return None
	fields = dict(re.findall(r'"([^"]+)"\s+"([^"]*)"', match.group(1)))
	return fields.get("message")


class MapDbRegressionTest(unittest.TestCase):
	@classmethod
	def setUpClass(cls) -> None:
		cls.mapdb = json.loads(MAPDB_PATH.read_text(encoding="utf-8"))
		cls.obstart = OBSTART_PATH.read_text(encoding="utf-8")
		cls.install_script = INSTALL_SCRIPT.read_text(encoding="utf-8")
		cls.release_script = RELEASE_SCRIPT.read_text(encoding="utf-8")

	def test_mapdb_exposes_only_oblivion_campaign_episode(self) -> None:
		episodes = self.mapdb.get("episodes")
		self.assertIsInstance(episodes, list)
		self.assertEqual(len(episodes), 1, f"Expected only the Oblivion episode, got: {episodes!r}")

		episode = episodes[0]
		self.assertEqual(episode.get("id"), "oblivion")
		self.assertEqual(episode.get("name"), "Oblivion")
		self.assertEqual(episode.get("command"), "exec obstart.cfg")
		self.assertTrue(episode.get("needsSkillSelect"))
		self.assertIn('gamemap "*obintro.cin+obl/huba"', self.obstart)

	def test_mapdb_contains_only_oblivion_campaign_and_deathmatch_maps(self) -> None:
		maps = self.mapdb.get("maps")
		self.assertIsInstance(maps, list)

		seen_bsps: set[str] = set()
		dm_entries: dict[str, dict] = {}
		sp_entries: list[dict] = []
		unit_levels: dict[int, list[str]] = {1: [], 2: [], 3: [], 4: []}

		for entry in maps:
			bsp = entry.get("bsp")
			self.assertIsInstance(bsp, str)
			self.assertNotIn(bsp, seen_bsps, f"Duplicate mapdb entry for {bsp}")
			seen_bsps.add(bsp)

			self.assertEqual(
				entry.get("episode"),
				"oblivion",
				f"Non-Oblivion map entry found in mapdb.json: {entry!r}",
			)
			self.assertFalse(entry.get("ctf", False), f"Unexpected CTF flag on {bsp}")

			if entry.get("dm"):
				dm_entries[bsp] = entry
				self.assertFalse(entry.get("sp", False), f"DM map {bsp} should not be flagged sp")
				self.assertIsNone(entry.get("unit"), f"DM map {bsp} should not have a campaign unit")
				self.assertTrue(entry.get("bot"), f"DM map {bsp} should be flagged bot=true")
			elif entry.get("sp"):
				sp_entries.append(entry)
				self.assertTrue(entry.get("coop"), f"Campaign unit {bsp} should support coop")
				self.assertTrue(entry.get("bot"), f"Campaign unit {bsp} should be flagged bot=true")
				self.assertIs(entry.get("display_bsp"), False, f"Campaign unit {bsp} should hide raw bsp")
				self.assertTrue(entry.get("start_items"), f"Campaign unit {bsp} missing start_items")
			else:
				unit = entry.get("unit")
				self.assertIn(unit, unit_levels, f"Unexpected non-DM/non-unit map entry: {entry!r}")
				unit_levels[unit].append(bsp)
				if not bsp.endswith(".cin") and bsp not in ("obl/sheild1", "obl/obboss"):
					self.assertTrue(entry.get("bot"), f"Playable campaign map {bsp} should be flagged bot=true")

		self.assertEqual(set(dm_entries.keys()), set(EXPECTED_DM_MAPS.keys()))
		for bsp, expected_title in EXPECTED_DM_MAPS.items():
			self.assertEqual(dm_entries[bsp].get("title"), expected_title)

		self.assertEqual(tuple(e["bsp"] for e in sp_entries), EXPECTED_UNIT_ENTRIES)
		for unit_num, expected_levels in EXPECTED_UNIT_LEVELS.items():
			self.assertEqual(tuple(unit_levels[unit_num]), expected_levels)

	def test_every_mapdb_entry_resolves_to_shipped_asset_and_matching_title(self) -> None:
		for entry in self.mapdb["maps"]:
			bsp = entry["bsp"]
			if bsp.startswith("*"):
				# Unit start string like "*obintro.cin+obl/huba" or "*obl/hubb"
				for part in bsp.lstrip("*").split("+"):
					if part.endswith(".cin"):
						self.assertTrue((PACK_DIR / "video" / part).is_file(), f"Missing cinematic {part}")
					else:
						self.assertTrue((PACK_DIR / "maps" / f"{part}.bsp").is_file(), f"Missing map {part}")
			elif bsp.endswith(".cin"):
				self.assertTrue((PACK_DIR / "video" / bsp).is_file(), f"Missing cinematic {bsp}")
			else:
				bsp_path = PACK_DIR / "maps" / f"{bsp}.bsp"
				self.assertTrue(bsp_path.is_file(), f"Missing BSP for mapdb entry {bsp}: {bsp_path}")
				self.assertEqual(
					read_bsp_worldspawn_message(bsp_path),
					entry.get("title"),
					f"mapdb title mismatch for {bsp}",
				)

	def test_dev_and_release_scripts_stage_and_verify_mapdb(self) -> None:
		self.assertIn("Copy-Item -Force $packMapDbPath $stageMapDbPath", self.install_script)
		self.assertIn('Copy-Item -Force $packMapDbPath (Join-Path $savedGamesModPath "mapdb.json")', self.install_script)
		self.assertNotIn("Remove-Item -Force $stageMapDbPath", self.install_script)

		self.assertIn('Copy-Item -Force $packMapDbPath (Join-Path $stageDir "mapdb.json")', self.release_script)
		self.assertIn('"$StageFolderName/mapdb.json"', self.release_script)


if __name__ == "__main__":
	unittest.main()
