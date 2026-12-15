"""
Regression tests verifying Quake II Rerelease (Q2RE) standards and features across all 31 Oblivion maps.
"""
from __future__ import annotations

import os
import pathlib
import re
import struct
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
MAP_DIR = REPO_ROOT / "src" / "maps" / "obl"
BSP_DIR = REPO_ROOT / "pack" / "maps" / "obl"
SOUND_DIR = REPO_ROOT / "pack" / "sound"
TEX_DIR = REPO_ROOT / "pack" / "textures"

EXPECTED_MAP_COUNT = 31
CAMPAIGN_MAPS = {
	"huba", "comm1", "comm2", "comm3",
	"hubb", "w1", "w2", "w3", "w4", "w5",
	"hubc", "barrack1df", "barrack1", "barracko", "barrack2", "barrack3", "research1",
	"hubd", "harvester1", "harvester2", "harvester3", "space1", "space2",
}
DM_MAPS = {"centrifuge", "friction", "icepick", "medieval"}
PLAYABLE_MAPS = CAMPAIGN_MAPS | DM_MAPS
BOX_MAPS = {"sheild1", "shield1", "obboss"}
INTRO_MAPS = {"base1a"}

BOSS_HEALTHBAR_EXPECTATIONS = {
	"w2": 1,
	"w3": 1,
	"harvester3": 2,
	"space2": 1,
}

TOOL_OR_SKY_STEMS = {"clip", "hint", "origin", "trigger", "msky1", "msky2"}
MOD_SOUND_PREFIXES = (
	"obworld/", "monkeyd/", "monkey/", "dod/", "infliction/",
	"deatom/", "plasma1/", "plasma2/", "spider/",
)

LUMP_ENTITIES = 0
LUMP_PLANES = 1
LUMP_VISIBILITY = 3
LUMP_NODES = 4
LUMP_LEAFS = 8

CONTENTS_SOLID = 1
CONTENTS_WINDOW = 2
CONTENTS_LAVA = 8
CONTENTS_SLIME = 16
CONTENTS_WATER = 32
CONTENTS_PLAYERCLIP = 0x10000
MASK_SOLID = CONTENTS_SOLID | CONTENTS_WINDOW | CONTENTS_PLAYERCLIP
MASK_LIQUID = CONTENTS_LAVA | CONTENTS_SLIME | CONTENTS_WATER


def parse_map_entities(text: str) -> list[dict[str, str]]:
	entities: list[dict[str, str]] = []
	depth = 0
	cur: dict[str, str] | None = None
	kv_re = re.compile(r'^\s*"([^"]+)"\s+"([^"]*)"\s*$')
	for line in text.splitlines():
		s = line.strip()
		if s == "{":
			depth += 1
			if depth == 1:
				cur = {}
		elif s == "}":
			if depth == 1 and cur is not None:
				entities.append(cur)
				cur = None
			depth -= 1
		elif depth == 1 and cur is not None:
			m = kv_re.match(line)
			if m:
				cur[m.group(1)] = m.group(2)
	return entities


def parse_bsp_entities(text: str) -> list[dict[str, str]]:
	ents: list[dict[str, str]] = []
	for blk in re.findall(r"\{([^}]*)\}", text):
		d = dict(re.findall(r'"([^"]+)"\s+"([^"]*)"', blk))
		if d:
			ents.append(d)
	return ents


def parse_vec(val: str) -> tuple[float, float, float]:
	parts = val.split()
	return float(parts[0]), float(parts[1]), float(parts[2])


class IBSP38Inspector:
	def __init__(self, path: pathlib.Path):
		self.data = path.read_bytes()
		magic, ver = struct.unpack_from("<4si", self.data, 0)
		if magic != b"IBSP" or ver != 38:
			raise ValueError(f"{path.name}: invalid IBSP header ({magic!r}, {ver})")
		self.lumps = [struct.unpack_from("<ii", self.data, 8 + i * 8) for i in range(19)]

		e_ofs, e_len = self.lumps[LUMP_ENTITIES]
		self.ent_text = self.data[e_ofs:e_ofs + e_len].rstrip(b"\x00").decode("latin1")
		if "// brush " in self.ent_text or "// generated from brush " in self.ent_text:
			raise ValueError(f"{path.name}: corrupted LUMP_ENTITIES containing raw .map brush comments")
		self.entities = parse_bsp_entities(self.ent_text)
		self.vis_len = self.lumps[LUMP_VISIBILITY][1]

		# Parse BSPX directory
		self.bspx: dict[str, tuple[int, int]] = {}
		max_end = max((o + l for o, l in self.lumps if l > 0), default=0)
		bspx_ofs = (max_end + 3) & ~3
		if bspx_ofs + 8 <= len(self.data) and self.data[bspx_ofs:bspx_ofs + 4] == b"BSPX":
			cnt = struct.unpack_from("<i", self.data, bspx_ofs + 4)[0]
			for i in range(cnt):
				n, o, l = struct.unpack_from("<24sii", self.data, bspx_ofs + 8 + i * 32)
				self.bspx[n.split(b"\0", 1)[0].decode("latin1")] = (o, l)

		# Parse tree for point/box checks
		p_ofs, p_len = self.lumps[LUMP_PLANES]
		self.planes = [struct.unpack_from("<4fi", self.data, p_ofs + i) for i in range(0, p_len, 20)]
		n_ofs, n_len = self.lumps[LUMP_NODES]
		self.nodes = [struct.unpack_from("<iii", self.data, n_ofs + i) for i in range(0, n_len, 28)]
		l_ofs, l_len = self.lumps[LUMP_LEAFS]
		self.leafs = [struct.unpack_from("<ihh", self.data, l_ofs + i) for i in range(0, l_len, 28)]

	def point_leaf(self, x: float, y: float, z: float) -> tuple[int, int, int]:
		idx = 0
		while idx >= 0:
			pnum, c0, c1 = self.nodes[idx]
			nx, ny, nz, dist, _ = self.planes[pnum]
			idx = c0 if (nx * x + ny * y + nz * z - dist) >= 0.0 else c1
		return self.leafs[-(idx + 1)]

	def is_open_air(self, x: float, y: float, z: float) -> bool:
		contents, cluster, _ = self.point_leaf(x, y, z)
		return contents == 0 and cluster >= 0

	def box_is_clear(self, x: float, y: float, z: float, mins: tuple[float, float, float], maxs: tuple[float, float, float]) -> bool:
		for px in (x + mins[0], x, x + maxs[0]):
			for py in (y + mins[1], y, y + maxs[1]):
				for pz in (z + mins[2], z, z + maxs[2]):
					contents, cluster, _ = self.point_leaf(px, py, pz)
					if cluster < 0 or (contents & (MASK_SOLID | MASK_LIQUID)):
						return False
		return True


class TestMapQ2REStandardsRegression(unittest.TestCase):
	@classmethod
	def setUpClass(cls) -> None:
		cls.map_paths = sorted(MAP_DIR.glob("*.map"))
		cls.bsp_paths = sorted(BSP_DIR.glob("*.bsp"))
		cls.map_names = [p.stem for p in cls.map_paths]
		cls.map_texts = {p.stem: p.read_text(encoding="utf-8") for p in cls.map_paths}
		cls.map_entities = {name: parse_map_entities(txt) for name, txt in cls.map_texts.items()}
		cls.bsps = {p.stem: IBSP38Inspector(p) for p in cls.bsp_paths}

	def test_all_31_maps_and_bsps_exist(self) -> None:
		self.assertEqual(len(self.map_paths), EXPECTED_MAP_COUNT)
		self.assertEqual(set(self.map_names), set(self.bsps.keys()))
		self.assertEqual(set(self.map_names), PLAYABLE_MAPS | BOX_MAPS | INTRO_MAPS)

	def test_all_31_bsps_have_q2re_bspx_lumps_and_vis(self) -> None:
		for name, bsp in sorted(self.bsps.items()):
			with self.subTest(map=name):
				self.assertGreater(bsp.vis_len, 0, f"{name}.bsp missing VIS data")
				for lump_name in ("DECOUPLED_LM", "LIGHTGRID_OCTREE", "FACENORMALS"):
					self.assertIn(lump_name, bsp.bspx, f"{name}.bsp missing BSPX lump {lump_name}")
					self.assertGreater(bsp.bspx[lump_name][1], 0, f"{name}.bsp has empty {lump_name}")

	def test_clean_escapes_fields_textures_and_mod_sounds(self) -> None:
		mod_sounds = {
			p.relative_to(SOUND_DIR).as_posix().lower()
			for p in SOUND_DIR.rglob("*")
			if p.is_file()
		}
		bad_escape_re = re.compile(r'\\[^n"\\]')

		for name, txt in sorted(self.map_texts.items()):
			with self.subTest(map=name):
				# Brush face backslash check
				for lineno, line in enumerate(txt.splitlines(), 1):
					if line.lstrip().startswith("("):
						self.assertNotIn("\\", line, f"{name}.map:{lineno} has backslash in brush texture path")

				ents = self.map_entities[name]
				ws = ents[0]
				self.assertNotIn("_sun_surface", ws, f"{name}.map still uses invalid ArghRad _sun_surface scalar")

				for ent in ents:
					self.assertNotIn("sound", ent, f"{name}.map has invalid 'sound' field instead of 'noise'")
					for k, v in ent.items():
						self.assertIsNone(
							bad_escape_re.search(v),
							f"{name}.map entity {ent.get('classname')} key {k!r} has invalid escape: {v!r}",
						)
					noise = ent.get("noise", "").strip()
					if noise and noise.lower() not in ("nosound", "none"):
						norm = noise.lower()
						if norm.startswith("sound/"):
							norm = norm[len("sound/"):]
						if not norm.endswith((".wav", ".ogg")):
							norm += ".wav"
						if norm.startswith(MOD_SOUND_PREFIXES):
							self.assertIn(norm, mod_sounds, f"{name}.map missing mod sound: {noise}")

	def test_titles_music_and_calibrated_fog(self) -> None:
		for name, ents in sorted(self.map_entities.items()):
			ws = ents[0]
			with self.subTest(map=name):
				self.assertTrue(ws.get("message", "").strip(), f"{name}.map missing worldspawn message")
				if name in PLAYABLE_MAPS or name in INTRO_MAPS:
					sounds_val = int(ws.get("sounds", "0"))
					self.assertGreaterEqual(sounds_val, 2, f"{name}.map missing valid music track 'sounds'")
				if name in PLAYABLE_MAPS:
					for key in (
						"fog_color", "fog_density", "fog_sky_factor",
						"heightfog_density", "heightfog_start_dist", "heightfog_end_dist",
					):
						self.assertIn(key, ws, f"{name}.map missing Q2RE fog key {key}")
					h_start = float(ws["heightfog_start_dist"])
					h_end = float(ws["heightfog_end_dist"])
					self.assertGreater(h_start, h_end, f"{name}.map heightfog_start_dist must exceed end_dist")

					# Compute playable entity Z range and ensure heightfog is calibrated (neither drowning nor disconnected)
					zs = [
						parse_vec(e["origin"])[2]
						for e in ents[1:]
						if "origin" in e and e.get("classname", "").startswith(("info_player_", "monster_", "item_", "weapon_", "ammo_"))
					]
					zmin, zmax = min(zs), max(zs)
					self.assertLess(h_end, zmax, f"{name}.map heightfog_end_dist ({h_end}) above map ceiling ({zmax})")
					self.assertGreater(h_start, zmin - 256.0, f"{name}.map heightfog_start_dist ({h_start}) far below map floor ({zmin})")
					self.assertLess(h_end, zmin + 256.0, f"{name}.map heightfog_end_dist ({h_end}) drowns playable floor ({zmin})")

	def test_campaign_pois_boss_healthbars_and_autosaves(self) -> None:
		for name in sorted(CAMPAIGN_MAPS):
			ents = self.map_entities[name]
			bsp = self.bsps[name]
			with self.subTest(map=name):
				pois = [e for e in ents if e.get("classname") == "target_poi"]
				self.assertGreaterEqual(len(pois), 1, f"{name} missing target_poi")
				self.assertTrue(
					any(e.get("classname") == "trigger_always" and e.get("target") == "obl_poi_init" for e in ents),
					f"{name} missing initial POI trigger_always",
				)
				for poi in pois:
					self.assertGreaterEqual(int(poi.get("count", "0")), 1)
					x, y, z = parse_vec(poi["origin"])
					self.assertTrue(bsp.is_open_air(x, y, z), f"{name} target_poi at {poi['origin']} not in open air")

				# Parity between .map and compiled .bsp
				bsp_pois = [e for e in bsp.entities if e.get("classname") == "target_poi"]
				self.assertEqual(len(pois), len(bsp_pois), f"{name} BSP target_poi count mismatch")

				# Boss healthbar validation
				if name in BOSS_HEALTHBAR_EXPECTATIONS:
					hbs = [e for e in ents if e.get("classname") == "target_healthbar"]
					self.assertEqual(len(hbs), BOSS_HEALTHBAR_EXPECTATIONS[name], f"{name} target_healthbar count mismatch")
					monster_tns = {
						e.get("targetname")
						for e in ents
						if e.get("classname", "").startswith("monster_") and e.get("targetname")
					}
					for hb in hbs:
						self.assertIn(hb.get("target"), monster_tns, f"{name} healthbar target {hb.get('target')!r} missing monster")
						self.assertTrue(hb.get("message", "").strip())
						self.assertEqual(int(hb.get("spawnflags", "0")) & 1, 1, f"{name} healthbar should set PVS_ONLY")
					bsp_hbs = [e for e in bsp.entities if e.get("classname") == "target_healthbar"]
					self.assertEqual(len(hbs), len(bsp_hbs), f"{name} BSP target_healthbar count mismatch")

	def test_dynamic_lights_and_dm_standards(self) -> None:
		for name in sorted(PLAYABLE_MAPS):
			ents = self.map_entities[name]
			bsp = self.bsps[name]
			with self.subTest(map=name):
				dls = [e for e in ents if e.get("classname") == "dynamic_light"]
				self.assertGreaterEqual(len(dls), 3, f"{name} needs curated dynamic_light entities")
				self.assertLessEqual(len(dls), 256, f"{name} exceeds MAX_SHADOW_LIGHTS")
				for dl in dls:
					self.assertGreater(float(dl.get("shadowlightradius", "0")), 0.0)
					x, y, z = parse_vec(dl["origin"])
					self.assertTrue(bsp.is_open_air(x, y, z), f"{name} dynamic_light at {dl['origin']} not in open air")
				bsp_dls = [e for e in bsp.entities if e.get("classname") == "dynamic_light"]
				self.assertEqual(len(dls), len(bsp_dls), f"{name} BSP dynamic_light count mismatch")

		for dm in sorted(DM_MAPS):
			ents = self.map_entities[dm]
			bsp = self.bsps[dm]
			with self.subTest(dm_map=dm):
				spawns = [e for e in ents if e.get("classname") == "info_player_deathmatch"]
				inters = [e for e in ents if e.get("classname") == "info_player_intermission"]
				self.assertGreaterEqual(len(spawns), 8, f"{dm} must have at least 8 DM spawns")
				self.assertGreaterEqual(len(inters), 1, f"{dm} must have an info_player_intermission")
				for sp in spawns:
					x, y, z = parse_vec(sp["origin"])
					self.assertTrue(
						bsp.box_is_clear(x, y, z, (-16.0, -16.0, -24.0), (16.0, 16.0, 32.0)),
						f"{dm} DM spawn at {sp['origin']} collides with solid/liquid",
					)
				for inter in inters:
					x, y, z = parse_vec(inter["origin"])
					self.assertTrue(bsp.is_open_air(x, y, z), f"{dm} intermission at {inter['origin']} not in open air")

	def test_all_non_tool_oblivion_textures_have_mat_files(self) -> None:
		missing = []
		for wal in sorted(TEX_DIR.rglob("*.wal")):
			if wal.stem.lower() in TOOL_OR_SKY_STEMS:
				continue
			mat = wal.with_suffix(".mat")
			if not mat.is_file() or not mat.read_text(encoding="utf-8").strip():
				missing.append(wal.relative_to(TEX_DIR).as_posix())
		self.assertEqual(missing, [], f"Oblivion WAL textures missing .mat files: {missing[:10]}")


if __name__ == "__main__":
	unittest.main()
