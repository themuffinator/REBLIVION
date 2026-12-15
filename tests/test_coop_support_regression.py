"""
Regression tests for full Oblivion co-op support across all 31 maps, BSPs, and C++ runtime.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import struct
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
MAP_DIR = REPO_ROOT / "src" / "maps" / "obl"
BSP_DIR = pathlib.Path(os.environ.get("COOP_TEST_BSP_DIR", str(REPO_ROOT / "pack" / "maps" / "obl")))
MAPDB_PATH = REPO_ROOT / "pack" / "mapdb.json"

PLAYER_MINS = (-16.0, -16.0, -24.0)
PLAYER_MAXS = (16.0, 16.0, 32.0)

CONTENTS_SOLID = 1
CONTENTS_WINDOW = 2
CONTENTS_LAVA = 8
CONTENTS_SLIME = 16
CONTENTS_WATER = 32
CONTENTS_PLAYERCLIP = 0x10000

MASK_PLAYERSOLID = CONTENTS_SOLID | CONTENTS_PLAYERCLIP | CONTENTS_WINDOW
DIST_EPSILON = 0.03125

AUTO_EXIT_BOX_MAPS = {"sheild1", "shield1", "obboss"}
EXPECTED_MAP_COUNT = 31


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
		ch = source[idx]
		if ch == "{":
			depth += 1
		elif ch == "}":
			depth -= 1
		idx += 1

	return source[match:idx]


def parse_map_entities(text: str) -> list[dict[str, str]]:
	"""Parse top-level entity key/value pairs from a Quake II .map file (ignoring nested brush blocks)."""
	entities: list[dict[str, str]] = []
	depth = 0
	cur: dict[str, str] | None = None
	kv_re = re.compile(r'^\s*"([^"]+)"\s+"([^"]*)"\s*$')

	for line in text.splitlines():
		stripped = line.strip()
		if stripped == "{":
			depth += 1
			if depth == 1:
				cur = {}
		elif stripped == "}":
			if depth == 1 and cur is not None:
				entities.append(cur)
				cur = None
			depth -= 1
		elif depth == 1 and cur is not None:
			m = kv_re.match(line)
			if m:
				cur[m.group(1)] = m.group(2)
	return entities


def parse_bsp_entity_text(text: str) -> list[dict[str, str]]:
	ents = []
	for blk in re.findall(r"\{([^}]*)\}", text):
		d = {}
		for m in re.finditer(r'"([^"]+)"\s+"([^"]*)"', blk):
			d[m.group(1)] = m.group(2)
		if d:
			ents.append(d)
	return ents


def get_active_starts(entities: list[dict[str, str]]) -> list[dict[str, str]]:
	"""Match Q2 SelectSingleSpawnPoint semantics: first unnamed start + first start per unique targetname."""
	active = []
	seen: set[str] = set()
	for ent in entities:
		if ent.get("classname") != "info_player_start":
			continue
		tn = ent.get("targetname")
		key = "" if not tn else tn.lower()
		if key in seen:
			continue
		seen.add(key)
		active.append(ent)
	return active


class IBSP38Collision:
	"""Minimal exact Quake II IBSP v38 brush collision verifier."""

	def __init__(self, data: bytes):
		magic, ver = struct.unpack("<4si", data[:8])
		if magic != b"IBSP" or ver != 38:
			raise ValueError(f"Invalid IBSP header: {magic!r} v{ver}")
		lumps = [struct.unpack("<ii", data[8 + i * 8 : 16 + i * 8]) for i in range(19)]

		def lump(idx: int) -> bytes:
			off, sz = lumps[idx]
			return data[off : off + sz]

		ent_bytes = lump(0)
		if b"// generated from brush" in ent_bytes:
			raise ValueError("Corrupted LUMP_ENTITIES containing raw .map brush comments")
		self.entities = parse_bsp_entity_text(ent_bytes.split(b"\x00", 1)[0].decode("latin-1", "ignore"))

		pb = lump(1)
		self.planes = [struct.unpack_from("<4fi", pb, i) for i in range(0, len(pb), 20)]
		nb = lump(4)
		self.nodes = [struct.unpack_from("<i2i6h2H", nb, i) for i in range(0, len(nb), 28)]
		lb = lump(8)
		self.leafs = [struct.unpack_from("<i2h6h4H", lb, i) for i in range(0, len(lb), 28)]
		lbb = lump(10)
		self.leafbrushes = [struct.unpack_from("<H", lbb, i)[0] for i in range(0, len(lbb), 2)]
		bb = lump(14)
		self.brushes = [struct.unpack_from("<3i", bb, i) for i in range(0, len(bb), 12)]
		bsb = lump(15)
		self.brushsides = [struct.unpack_from("<Hh", bsb, i) for i in range(0, len(bsb), 4)]
		mb = lump(13)
		self.models = []
		for i in range(0, len(mb), 48):
			vals = struct.unpack_from("<9f3i", mb, i)
			headnode = vals[9]
			self.models.append((vals[0:3], vals[3:6], headnode, self._collect_brushes(headnode)))

		self.solid_ents = []
		for ent in self.entities[1:]:
			cn = ent.get("classname", "")
			mod = ent.get("model", "")
			sf = int(ent.get("spawnflags", "0") or 0)
			if mod.startswith("*"):
				midx = int(mod[1:])
				if midx < len(self.models):
					org = tuple(float(x) for x in ent.get("origin", "0 0 0").split())
					if cn in (
						"func_door",
						"func_door_rotating",
						"func_explosive",
						"func_plat",
						"func_train",
						"func_rotate_train",
						"func_rotating",
						"func_button",
						"func_water",
					) or (cn == "func_wall" and not ((sf & 1) and not (sf & 4))):
						self.solid_ents.append((cn, self.models[midx], org))

	def _collect_brushes(self, headnode: int) -> list[int]:
		seen: set[int] = set()
		out: list[int] = []
		stack = [headnode]
		while stack:
			n = stack.pop()
			if n < 0:
				leaf = self.leafs[-1 - n]
				for i in range(leaf[11], leaf[11] + leaf[12]):
					bi = self.leafbrushes[i]
					if bi not in seen:
						seen.add(bi)
						out.append(bi)
			else:
				node = self.nodes[n]
				stack.append(node[1])
				stack.append(node[2])
		return out

	def _box_leafs(self, headnode: int, bmin, bmax) -> list[int]:
		out: list[int] = []
		stack = [headnode]
		while stack:
			n = stack.pop()
			if n < 0:
				out.append(-1 - n)
				continue
			node = self.nodes[n]
			nx, ny, nz, dist, ptype = self.planes[node[0]]
			if ptype < 3:
				if dist <= bmin[ptype]:
					side = 1
				elif dist >= bmax[ptype]:
					side = 2
				else:
					side = 3
			else:
				d1 = (
					nx * (bmax[0] if nx >= 0 else bmin[0])
					+ ny * (bmax[1] if ny >= 0 else bmin[1])
					+ nz * (bmax[2] if nz >= 0 else bmin[2])
				)
				d2 = (
					nx * (bmin[0] if nx >= 0 else bmax[0])
					+ ny * (bmin[1] if ny >= 0 else bmax[1])
					+ nz * (bmin[2] if nz >= 0 else bmax[2])
				)
				side = (1 if d1 >= dist else 0) | (2 if d2 < dist else 0)
			if side & 1:
				stack.append(node[1])
			if side & 2:
				stack.append(node[2])
		return out

	def point_contents(self, pt) -> int:
		n = self.models[0][2]
		while n >= 0:
			node = self.nodes[n]
			nx, ny, nz, dist, _ = self.planes[node[0]]
			d = nx * pt[0] + ny * pt[1] + nz * pt[2] - dist
			n = node[1] if d >= 0 else node[2]
		return self.leafs[-1 - n][0]

	def _test_box_in_brush(self, pos, brush_idx: int) -> bool:
		firstside, numsides, _ = self.brushes[brush_idx]
		for s in range(firstside, firstside + numsides):
			nx, ny, nz, dist, _ = self.planes[self.brushsides[s][0]]
			ox = PLAYER_MAXS[0] if nx < 0 else PLAYER_MINS[0]
			oy = PLAYER_MAXS[1] if ny < 0 else PLAYER_MINS[1]
			oz = PLAYER_MAXS[2] if nz < 0 else PLAYER_MINS[2]
			d = pos[0] * nx + pos[1] * ny + pos[2] * nz - (dist - (ox * nx + oy * ny + oz * nz))
			if d > 0.0:
				return False
		return True

	def box_intersects_world(self, pos, mask: int = MASK_PLAYERSOLID) -> int:
		bmin = (pos[0] + PLAYER_MINS[0] - 1, pos[1] + PLAYER_MINS[1] - 1, pos[2] + PLAYER_MINS[2] - 1)
		bmax = (pos[0] + PLAYER_MAXS[0] + 1, pos[1] + PLAYER_MAXS[1] + 1, pos[2] + PLAYER_MAXS[2] + 1)
		seen: set[int] = set()
		hit = 0
		for li in self._box_leafs(self.models[0][2], bmin, bmax):
			leaf = self.leafs[li]
			for i in range(leaf[11], leaf[11] + leaf[12]):
				bi = self.leafbrushes[i]
				if bi in seen:
					continue
				seen.add(bi)
				contents = self.brushes[bi][2]
				if (contents & mask) and self._test_box_in_brush(pos, bi):
					hit |= contents
		return hit

	def box_intersects_solid_ent(self, pos) -> str | None:
		pmin = (pos[0] + PLAYER_MINS[0], pos[1] + PLAYER_MINS[1], pos[2] + PLAYER_MINS[2])
		pmax = (pos[0] + PLAYER_MAXS[0], pos[1] + PLAYER_MAXS[1], pos[2] + PLAYER_MAXS[2])
		for cn, (mmin, mmax, _, mbrushes), org in self.solid_ents:
			if (
				pmax[0] <= mmin[0] + org[0]
				or pmin[0] >= mmax[0] + org[0]
				or pmax[1] <= mmin[1] + org[1]
				or pmin[1] >= mmax[1] + org[1]
				or pmax[2] <= mmin[2] + org[2]
				or pmin[2] >= mmax[2] + org[2]
			):
				continue
			lpos = (pos[0] - org[0], pos[1] - org[1], pos[2] - org[2])
			for bi in mbrushes:
				if (self.brushes[bi][2] & MASK_PLAYERSOLID) and self._test_box_in_brush(lpos, bi):
					return cn
		return None

	def collect_changelevel_triggers(self) -> list[tuple[str, tuple[float, float, float], tuple[float, float, float]]]:
		chg_tns = {
			e.get("targetname")
			for e in self.entities[1:]
			if e.get("classname") == "target_changelevel" and e.get("targetname")
		}
		changed = True
		while changed:
			changed = False
			for e in self.entities[1:]:
				if (
					e.get("target") in chg_tns
					and e.get("targetname")
					and e.get("classname") in ("trigger_relay", "trigger_counter", "trigger_key")
				):
					if e["targetname"] not in chg_tns:
						chg_tns.add(e["targetname"])
						changed = True
		out = []
		for e in self.entities[1:]:
			if e.get("target") in chg_tns and e.get("model", "").startswith("*"):
				mmin, mmax, _, _ = self.models[int(e["model"][1:])]
				org = tuple(float(x) for x in e.get("origin", "0 0 0").split())
				out.append(
					(
						e.get("target", ""),
						(mmin[0] + org[0], mmin[1] + org[1], mmin[2] + org[2]),
						(mmax[0] + org[0], mmax[1] + org[1], mmax[2] + org[2]),
					)
				)
		return out


class CoopMapAssetsRegressionTest(unittest.TestCase):
	def test_all_31_source_maps_have_coop_spawns_per_active_entry(self) -> None:
		map_files = sorted(MAP_DIR.glob("*.map"))
		self.assertEqual(len(map_files), EXPECTED_MAP_COUNT)

		for map_path in map_files:
			with self.subTest(map=map_path.stem):
				entities = parse_map_entities(map_path.read_text(encoding="latin-1"))
				starts = get_active_starts(entities)
				coops = [e for e in entities if e.get("classname") == "info_player_coop"]
				self.assertGreater(len(starts), 0)
				self.assertGreaterEqual(len(coops), len(starts) * 4)

				for st in starts:
					tn = st.get("targetname")
					matching = [
						c for c in coops if (c.get("targetname") or "").lower() == (tn or "").lower()
					]
					self.assertGreaterEqual(
						len(matching),
						4,
						f"{map_path.stem} entry targetname={tn!r} expected >=4 coop spots, found {len(matching)}",
					)

	def test_hubb_sdoor1_uses_reusable_trigger_multiple(self) -> None:
		hubb_ents = parse_map_entities((MAP_DIR / "hubb.map").read_text(encoding="latin-1"))
		sdoor_trigs = [e for e in hubb_ents if e.get("target") == "sdoor1"]
		self.assertEqual(len(sdoor_trigs), 1)
		self.assertEqual(sdoor_trigs[0].get("classname"), "trigger_multiple")

	def test_all_bsps_have_collision_free_coop_spawns(self) -> None:
		bsp_files = sorted(BSP_DIR.glob("*.bsp"))
		self.assertEqual(len(bsp_files), EXPECTED_MAP_COUNT)

		for bsp_path in bsp_files:
			with self.subTest(bsp=bsp_path.stem):
				bsp = IBSP38Collision(bsp_path.read_bytes())
				starts = get_active_starts(bsp.entities)
				coops = [e for e in bsp.entities if e.get("classname") == "info_player_coop"]
				self.assertGreaterEqual(len(coops), len(starts) * 4)

				for st in starts:
					tn = st.get("targetname")
					matching = [
						c for c in coops if (c.get("targetname") or "").lower() == (tn or "").lower()
					]
					self.assertGreaterEqual(len(matching), 4)

				chg_triggers = bsp.collect_changelevel_triggers()
				for sp in coops:
					pos = tuple(float(x) for x in sp["origin"].split())
					self.assertEqual(
						bsp.point_contents(pos) & CONTENTS_SOLID,
						0,
						f"{bsp_path.stem} coop spot {sp} inside void/solid leaf",
					)
					self.assertEqual(
						bsp.box_intersects_world(pos, mask=MASK_PLAYERSOLID),
						0,
						f"{bsp_path.stem} coop spot {sp} intersects solid/clip world geometry",
					)
					self.assertEqual(
						bsp.box_intersects_world(pos, mask=CONTENTS_LAVA | CONTENTS_SLIME),
						0,
						f"{bsp_path.stem} coop spot {sp} intersects lava/slime",
					)
					self.assertIsNone(
						bsp.box_intersects_solid_ent(pos),
						f"{bsp_path.stem} coop spot {sp} intersects solid brush entity",
					)
					if bsp_path.stem not in AUTO_EXIT_BOX_MAPS:
						pmin = (pos[0] + PLAYER_MINS[0], pos[1] + PLAYER_MINS[1], pos[2] + PLAYER_MINS[2])
						pmax = (pos[0] + PLAYER_MAXS[0], pos[1] + PLAYER_MAXS[1], pos[2] + PLAYER_MAXS[2])
						for chg_tn, bmin, bmax in chg_triggers:
							overlap = not (
								pmax[0] <= bmin[0]
								or pmin[0] >= bmax[0]
								or pmax[1] <= bmin[1]
								or pmin[1] >= bmax[1]
								or pmax[2] <= bmin[2]
								or pmin[2] >= bmax[2]
							)
							self.assertFalse(
								overlap,
								f"{bsp_path.stem} coop spot {sp} overlaps changelevel trigger {chg_tn}",
							)

				if bsp_path.stem == "hubb":
					sdoor_trigs = [e for e in bsp.entities if e.get("target") == "sdoor1"]
					self.assertEqual(len(sdoor_trigs), 1)
					self.assertEqual(sdoor_trigs[0].get("classname"), "trigger_multiple")

	def test_mapdb_enables_coop_on_all_campaign_unit_entries(self) -> None:
		data = json.loads(MAPDB_PATH.read_text(encoding="utf-8"))
		expected_units = {
			"*obintro.cin+obl/huba",
			"*obl/hubb",
			"*obl/hubc",
			"*obl/hubd",
		}
		found = {m.get("bsp"): m for m in data.get("maps", []) if m.get("bsp") in expected_units}
		self.assertEqual(set(found.keys()), expected_units)
		for bsp_name, entry in found.items():
			with self.subTest(unit=bsp_name):
				self.assertTrue(entry.get("coop"))


class CoopRuntimeCodeRegressionTest(unittest.TestCase):
	def test_select_coop_spawn_point_named_fallback_and_random_loop_fix(self) -> None:
		src = (REPO_ROOT / "src" / "p_client.cpp").read_text(encoding="utf-8")
		block = extract_function_block(src, "SelectCoopSpawnPoint")
		self.assertIn("edict_t *primary_spot = SelectSingleSpawnPoint(ent);", block)
		self.assertIn("effective_target = primary_spot->targetname;", block)
		self.assertIn("if (!g_coop_player_collision->integer && num_valid_spots > 0)", block)
		self.assertIn("return SelectSingleSpawnPoint(ent);", block)
		self.assertNotIn("return SelectSingleSpawnPoint(spot);", block)
		# Verify bogus num_valid_spots++ inside random selection loop was removed
		rand_section = block[block.index("num_valid_spots = irandom(num_valid_spots);") :]
		self.assertNotIn("num_valid_spots++;", rand_section)

	def test_remote_view_end_called_on_death_disconnect_respawn_and_intermission(self) -> None:
		p_client = (REPO_ROOT / "src" / "p_client.cpp").read_text(encoding="utf-8")
		for fn in ("DIE(player_die)", "void PutClientInServer", "void ClientDisconnect"):
			with self.subTest(function=fn):
				block = extract_function_block(p_client, fn)
				self.assertIn("RemoteView_End(", block)

		p_hud = (REPO_ROOT / "src" / "p_hud.cpp").read_text(encoding="utf-8")
		intermission = extract_function_block(p_hud, "MoveClientToIntermission")
		self.assertIn("RemoteView_End(ent);", intermission)

	def test_camera_skips_dead_or_spectating_clients_and_broadcasts_message(self) -> None:
		cam = (REPO_ROOT / "src" / "g_camera.cpp").read_text(encoding="utf-8")
		activate = extract_function_block(cam, "Camera_Activate")
		self.assertIn("player->deadflag", activate)
		self.assertIn("player->client->resp.spectator", activate)
		self.assertIn("player->client->awaiting_respawn", activate)

		trigger_fire = extract_function_block(cam, "TriggerCamera_Fire")
		self.assertIn("G_PrintActivationMessage(self, self->activator, true);", trigger_fire)

	def test_rtdu_fire_lead_and_proximity_mine_and_dod_coop_safety(self) -> None:
		weap = (REPO_ROOT / "src" / "g_weapon.cpp").read_text(encoding="utf-8")

		fire_lead = extract_function_block(weap, "static void fire_lead")
		self.assertIn("edict_t *attacker = (self->owner && self->owner->client) ? self->owner : self;", fire_lead)
		self.assertIn("if (attacker->client && !G_ShouldPlayersCollide(true))", fire_lead)

		pierce = extract_function_block(weap, "struct fire_lead_pierce_t")
		self.assertIn("T_Damage(tr.ent, self, attacker,", pierce)

		dod = extract_function_block(weap, "THINK(dod_pulse_think)")
		self.assertIn("remote_view_cmd_hook == dod_client_reset", dod)

		mine_think = extract_function_block(weap, "THINK(proximity_mine_think)")
		self.assertIn("OnSameTeam(ent, self->owner)", mine_think)

		mine_touch = extract_function_block(weap, "TOUCH(proximity_mine_touch)")
		self.assertIn("OnSameTeam(other, self->owner)", mine_touch)

	def test_deatomizer_respects_coop_player_collision_and_team_homing(self) -> None:
		mon = (REPO_ROOT / "src" / "g_monster.cpp").read_text(encoding="utf-8")
		block = extract_function_block(mon, "void fire_deatom")
		self.assertIn("if (self->client && !G_ShouldPlayersCollide(true))", block)
		self.assertIn("deatom->clipmask &= ~CONTENTS_PLAYER;", block)
		self.assertIn("if (OnSameTeam(ent, self))", block)


if __name__ == "__main__":
	unittest.main()
