import re
from pathlib import Path
import unittest


REPO_ROOT = Path(__file__).resolve().parent.parent
SRC = REPO_ROOT / "src"


def extract_function_block(source: str, function_name: str) -> str:
	pattern = re.compile(rf"(?m)^[^\n]*\b{re.escape(function_name)}\s*\([^{{;]*\)\s*(?:->\s*[^{{;]+)?\{{")
	match = pattern.search(source)
	if not match:
		raise AssertionError(f"Function {function_name} not found")
	start = match.end()
	depth = 1
	idx = start
	while idx < len(source) and depth > 0:
		char = source[idx]
		if char == "{":
			depth += 1
		elif char == "}":
			depth -= 1
		idx += 1
	return source[match.start():idx]


def extract_item_block(items_src: str, classname: str) -> str:
	marker = f'/* classname */ "{classname}",'
	start = items_src.index(marker)
	end = items_src.index("\n\t}", start)
	return items_src[start:end]


def extract_sort_id(items_src: str, classname: str) -> int:
	block = extract_item_block(items_src, classname)
	match = re.search(r"/\* sort_id \*/\s*(-?\d+)", block)
	if not match:
		raise AssertionError(f"sort_id not found for {classname}")
	return int(match.group(1))


class UniqueWeaponsTier3RegressionTest(unittest.TestCase):
	def test_weapon_wheel_sort_id_and_weap_cycle_ordering(self) -> None:
		items_src = (SRC / "g_items.cpp").read_text(encoding="utf-8")
		cmds_src = (SRC / "g_cmds.cpp").read_text(encoding="utf-8")

		expected_order = [
			"weapon_blaster",
			"weapon_plasma_pistol",
			"weapon_shotgun",
			"weapon_supershotgun",
			"weapon_machinegun",
			"weapon_chaingun",
			"ammo_grenades",
			"ammo_mines",
			"ammo_detpack",
			"weapon_remote_detonator",
			"weapon_grenadelauncher",
			"weapon_rocketlauncher",
			"weapon_hellfury",
			"weapon_hyperblaster",
			"weapon_plasma_rifle",
			"weapon_deatomizer",
			"weapon_railgun",
			"weapon_bfg",
			"ammo_dod",
		]
		sort_ids = [extract_sort_id(items_src, name) for name in expected_order]
		self.assertEqual(sort_ids, sorted(sort_ids))
		self.assertEqual(len(set(sort_ids)), len(sort_ids))

		cycle_fn = extract_function_block(cmds_src, "Cmd_WeapCycle")
		self.assertIn("itemlist[a].sort_id < itemlist[b].sort_id", cycle_fn)
		self.assertIn("Cmd_WeapCycle(ent, -1);", extract_function_block(cmds_src, "Cmd_WeapPrev_f"))
		self.assertIn("Cmd_WeapCycle(ent, 1);", extract_function_block(cmds_src, "Cmd_WeapNext_f"))

	def test_plasma_silent_green_flash_weapon_channels_and_idle_hums(self) -> None:
		pweapon_src = (SRC / "p_weapon.cpp").read_text(encoding="utf-8")
		weapon_src = (SRC / "g_weapon.cpp").read_text(encoding="utf-8")
		view_src = (SRC / "p_view.cpp").read_text(encoding="utf-8")
		items_src = (SRC / "g_items.cpp").read_text(encoding="utf-8")

		plasma_fire = extract_function_block(pweapon_src, "Weapon_Plasma_Fire")
		self.assertIn("MZ_NUKE2 | is_silenced", plasma_fire)
		self.assertNotIn("gi.WriteByte(MZ_BLASTER2", plasma_fire)
		self.assertIn("CHAN_WEAPON", plasma_fire)
		self.assertNotIn("CHAN_VOICE", plasma_fire)

		deatom_fire = extract_function_block(pweapon_src, "weapon_deatomizer_fire")
		self.assertIn("CHAN_WEAPON", deatom_fire)
		self.assertNotIn("CHAN_VOICE", deatom_fire)

		dod_fire = extract_function_block(weapon_src, "fire_dod")
		self.assertIn("CHAN_WEAPON", dod_fire)
		self.assertNotIn("CHAN_VOICE", dod_fire)

		client_sound = extract_function_block(view_src, "G_SetClientSound")
		self.assertIn('IT_WEAPON_DISRUPTOR', client_sound)
		self.assertIn('"weapons/deat_hum.wav"', client_sound)
		self.assertIn('IT_AMMO_DOD', client_sound)
		self.assertIn('"dod/DoD_hum.wav"', client_sound)

		deatom_item = extract_item_block(items_src, "weapon_deatomizer")
		self.assertIn("weapons/deat_hum.wav", deatom_item)

	def test_proximity_mines_uses_throw_generic_and_pitch_clamp(self) -> None:
		pweapon_src = (SRC / "p_weapon.cpp").read_text(encoding="utf-8")

		mine_fire = extract_function_block(pweapon_src, "Weapon_ProximityMines_Fire")
		self.assertIn("max(-62.5f, ent->client->v_angle[0])", mine_fire)

		mine_fn = extract_function_block(pweapon_src, "Weapon_ProximityMines")
		self.assertIn("Throw_Generic(ent, 15, 48, 5,", mine_fn)
		self.assertIn("Weapon_ProximityMines_Fire, false);", mine_fn)

	def test_hellfury_reload_sound_initial_spread_and_per_rocket_ammo_guard(self) -> None:
		pweapon_src = (SRC / "p_weapon.cpp").read_text(encoding="utf-8")
		weapon_src = (SRC / "g_weapon.cpp").read_text(encoding="utf-8")

		oblit_fire = extract_function_block(pweapon_src, "weapon_obliterator_fire")
		self.assertIn("ent->client->pers.inventory[ent->client->pers.weapon->ammo] < 1", oblit_fire)
		self.assertNotIn("AngleVectors(", oblit_fire)

		oblit_fn = extract_function_block(pweapon_src, "Weapon_Obliterator")
		self.assertIn("prev_frame != 25 && ent->client->ps.gunframe == 25", oblit_fn)
		self.assertIn('"weapons/rocklr1b.wav"', oblit_fn)

		proj_fire = extract_function_block(weapon_src, "fire_obliterator_projectile")
		self.assertIn("rocket->pos1 * (crandom() * 0.5f)", proj_fire)
		self.assertIn("rocket->pos2 * (crandom() * 0.5f)", proj_fire)
		self.assertIn("rocket->movedir.normalize();", proj_fire)

	def test_rtdu_start_stop_animations_tripod_origin_and_non_droppable(self) -> None:
		rtdu_src = (SRC / "g_rtdu.cpp").read_text(encoding="utf-8")
		items_src = (SRC / "g_items.cpp").read_text(encoding="utf-8")

		self.assertIn("RTDU_START_FRAME_FIRST = 1", rtdu_src)
		self.assertIn("RTDU_START_FRAME_LAST = 6", rtdu_src)
		self.assertIn("RTDU_STOP_FRAME_FIRST = 16", rtdu_src)
		self.assertIn("RTDU_STOP_FRAME_LAST = 24", rtdu_src)

		init_fn = extract_function_block(rtdu_src, "RTDU_InitTurret")
		self.assertIn("self->s.frame = RTDU_START_FRAME_FIRST;", init_fn)

		think_fn = extract_function_block(rtdu_src, "THINK(RTDU_TurretThink)")
		self.assertIn("RTDU_START_FRAME_LAST", think_fn)
		self.assertIn("RTDU_STOP_FRAME_FIRST", think_fn)
		self.assertIn("RTDU_STOP_FRAME_LAST", think_fn)

		tripod_fn = extract_function_block(rtdu_src, "RTDU_SpawnTripod")
		self.assertNotIn("RTDU_TRIPOD_Z_OFFSET", tripod_fn)
		self.assertIn("tripod->mins = { -12.0f, -12.0f, -14.0f };", tripod_fn)

		rtdu_item = extract_item_block(items_src, "weapon_rtdu")
		self.assertIn("/* drop */ nullptr,", rtdu_item)

	def test_oblivion_pickups_enable_ef_bob(self) -> None:
		items_src = (SRC / "g_items.cpp").read_text(encoding="utf-8")
		for classname in ("weapon_hellfury", "weapon_plasma_rifle", "ammo_dod", "ammo_rifleplasma"):
			with self.subTest(item=classname):
				block = extract_item_block(items_src, classname)
				self.assertIn("/* world_model_flags */ EF_ROTATE | EF_BOB,", block)


if __name__ == "__main__":
	unittest.main()
