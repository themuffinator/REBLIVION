import re
from pathlib import Path
import unittest


REPO_ROOT = Path(__file__).resolve().parent.parent
SRC = REPO_ROOT / "src"
BOT_WEAPONS_PATH = REPO_ROOT / "pack" / "bots" / "weapons.txt"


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
	end = items_src.index("},", start)
	return items_src[start:end]


def parse_bot_weapons(text: str) -> dict[str, dict[str, str]]:
	weapons: dict[str, dict[str, str]] = {}
	for block in re.findall(r"\{[^{}]*\}", text):
		props: dict[str, str] = {}
		for raw_line in block.splitlines():
			line = raw_line.split("//", 1)[0].strip()
			if not line or line in ("{", "}"):
				continue
			parts = line.split(None, 1)
			if len(parts) == 2:
				props[parts[0]] = parts[1].strip().strip('"')
		if "name" in props:
			weapons[props["name"]] = props
	return weapons


class UniqueWeaponsTier1RegressionTest(unittest.TestCase):
	def test_deatomizer_quantity_matches_fire_cost_and_avoids_double_noammo(self) -> None:
		items_src = (SRC / "g_items.cpp").read_text(encoding="utf-8")
		pweapon_src = (SRC / "p_weapon.cpp").read_text(encoding="utf-8")

		deatom_item = extract_item_block(items_src, "weapon_deatomizer")
		self.assertIn("/* quantity */ 10,", deatom_item)

		deatom_fire = extract_function_block(pweapon_src, "weapon_deatomizer_fire")
		self.assertIn("DEATOMIZER_AMMO_COST = 10", deatom_fire)
		self.assertIn("empty_click_sound", deatom_fire)
		self.assertIn("NoAmmoWeaponChange(ent, false);", deatom_fire)
		self.assertNotIn("NoAmmoWeaponChange(ent, true);", deatom_fire)

	def test_deathmatch_respawn_for_rifleplasma_and_rtdu(self) -> None:
		items_src = (SRC / "g_items.cpp").read_text(encoding="utf-8")
		rtdu_src = (SRC / "g_rtdu.cpp").read_text(encoding="utf-8")

		pickup_rifle = extract_function_block(items_src, "Pickup_RiflePlasma")
		self.assertIn("deathmatch->integer", pickup_rifle)
		self.assertIn("SetRespawn(ent, 30_sec);", pickup_rifle)

		pickup_rtdu = extract_function_block(rtdu_src, "Pickup_RTDU")
		self.assertIn("deathmatch->integer", pickup_rtdu)
		self.assertIn("SetRespawn(ent, 60_sec);", pickup_rtdu)

	def test_detpack_detonate_registered_as_saveable_think(self) -> None:
		weapon_src = (SRC / "g_weapon.cpp").read_text(encoding="utf-8")
		self.assertIn("THINK(detpack_detonate) (edict_t *self) -> void", weapon_src)
		self.assertNotRegex(weapon_src, r"(?m)^void detpack_detonate\s*\(")

	def test_client_skinnum_guards_missing_vwep_index(self) -> None:
		client_src = (SRC / "p_client.cpp").read_text(encoding="utf-8")
		assign = extract_function_block(client_src, "P_AssignClientSkinnum")
		self.assertIn("level.vwep_offset > 0", assign)
		self.assertIn("ent->client->pers.weapon->vwep_index >= level.vwep_offset", assign)

	def test_proximity_mines_clear_grenade_time_and_guard_death_throw(self) -> None:
		pweapon_src = (SRC / "p_weapon.cpp").read_text(encoding="utf-8")

		mine_fire = extract_function_block(pweapon_src, "Weapon_ProximityMines_Fire")
		self.assertIn("ent->client->grenade_time = 0_ms;", mine_fire)
		self.assertNotIn("ent->client->grenade_time = level.time + 1_sec;", mine_fire)

		mine_think = extract_function_block(pweapon_src, "Weapon_ProximityMines")
		self.assertIn("Throw_Generic(", mine_think)

		throw_generic = extract_function_block(pweapon_src, "Throw_Generic")
		death_branch = throw_generic.split("if (ent->health <= 0)", 1)[1].split("return;", 1)[0]
		self.assertIn("G_CheckInfiniteAmmo(", death_branch)
		self.assertIn("pers.inventory[ent->client->pers.weapon->ammo] > 0", death_branch)
		self.assertIn("ent->client->grenade_time = 0_ms;", death_branch)
		self.assertIn("!ent->client->grenade_time && !ent->client->grenade_finished_time && !ent->client->grenade_blew_up", throw_generic)
		self.assertNotIn("ent->pain_debounce_time", throw_generic)

	def test_cmd_use_removes_dead_obliterator_and_preserves_weapon_chains(self) -> None:
		cmds_src = (SRC / "g_cmds.cpp").read_text(encoding="utf-8")
		items_src = (SRC / "g_items.cpp").read_text(encoding="utf-8")

		toggle_pair = extract_function_block(cmds_src, "Cmd_Use_TogglePair")
		self.assertIn("gitem_t *alternate = FindItem(alternate_name);", toggle_pair)
		self.assertIn("!ent->client->pers.inventory[alternate->id]", toggle_pair)

		use_fn = extract_function_block(cmds_src, "Cmd_Use_f")
		self.assertNotIn('"Obliterator"', use_fn)
		self.assertNotIn('"HyperBlaster"', use_fn)
		self.assertNotIn('"Grenades"', use_fn)
		self.assertNotIn('"HellFury"', use_fn)
		self.assertIn('"Detonation Pack"', use_fn)
		self.assertIn('"Remote Detonator"', use_fn)

		dod_item = extract_item_block(items_src, "ammo_dod")
		self.assertIn("/* chain */ IT_WEAPON_BFG,", dod_item)

	def test_rtdu_give_all_count_sync_and_coop_respawn_inventory_safety(self) -> None:
		cmds_src = (SRC / "g_cmds.cpp").read_text(encoding="utf-8")
		rtdu_src = (SRC / "g_rtdu.cpp").read_text(encoding="utf-8")
		local_h = (SRC / "g_local.h").read_text(encoding="utf-8")

		self.assertIn("constexpr int32_t RTDU_PICKUP_COUNT = 200;", local_h)
		give_fn = extract_function_block(cmds_src, "Cmd_Give_f")
		self.assertIn("IT_ITEM_RTDU", give_fn)
		self.assertIn("RTDU_PICKUP_COUNT", give_fn)

		init_fn = extract_function_block(rtdu_src, "RTDU_InitTurret")
		self.assertIn("std::clamp(self->owner->client->pers.inventory[self->item->id], 0, RTDU_AMMO)", init_fn)

		attack_fn = extract_function_block(rtdu_src, "RTDU_TurretAttack")
		self.assertIn("owner->client->pers.inventory[self->item->id] = max(0, self->count);", attack_fn)

		remove_fn = extract_function_block(rtdu_src, "DIE(RTDU_RemoveTurret)")
		self.assertIn("if (self->item && owner->client->rtdu_turret == self)", remove_fn)

		use_fn = extract_function_block(rtdu_src, "rtdu_use")
		self.assertIn("if (ent->client->pers.inventory[IT_ITEM_RTDU] <= 0)", use_fn)

	def test_weapon_precaches_positioned_impact_sounds_and_bot_weapon_stats(self) -> None:
		items_src = (SRC / "g_items.cpp").read_text(encoding="utf-8")
		weapon_src = (SRC / "g_weapon.cpp").read_text(encoding="utf-8")
		monster_src = (SRC / "g_monster.cpp").read_text(encoding="utf-8")

		pistol = extract_item_block(items_src, "weapon_plasma_pistol")
		self.assertIn("misc/lasfly.wav", pistol)

		rifle = extract_item_block(items_src, "weapon_plasma_rifle")
		self.assertIn("models/objects/plasma/tris.md2", rifle)
		self.assertIn("misc/lasfly.wav", rifle)

		dod = extract_item_block(items_src, "ammo_dod")
		self.assertIn("models/objects/dod/tris.md2", dod)

		plasma_touch = extract_function_block(weapon_src, "TOUCH(plasma_bolt_touch)")
		self.assertIn("gi.positioned_sound(self->s.origin, world, CHAN_AUTO,", plasma_touch)

		deatom_touch = extract_function_block(monster_src, "TOUCH(deatom_touch)")
		self.assertIn("gi.positioned_sound(self->s.origin, world, CHAN_AUTO,", deatom_touch)

		bots = parse_bot_weapons(BOT_WEAPONS_PATH.read_text(encoding="utf-8"))
		self.assertEqual(bots["weapon_plasma_pistol"]["speed"], "2000")
		self.assertEqual(bots["weapon_plasma_pistol"]["max_ammo"], "50")
		self.assertEqual(bots["weapon_plasma_rifle"]["damage"], "50")
		self.assertEqual(bots["weapon_plasma_rifle"]["speed"], "2000")
		self.assertEqual(bots["weapon_plasma_rifle"]["min_ammo"], "5")
		self.assertEqual(bots["weapon_deatomizer"]["damage"], "105")
		self.assertEqual(bots["weapon_deatomizer"]["speed"], "1000")
		self.assertEqual(bots["weapon_deatomizer"]["min_ammo"], "10")
		self.assertEqual(bots["weapon_hellfury"]["speed"], "900")
		self.assertEqual(bots["weapon_hellfury"]["max_ammo"], "50")
		self.assertEqual(bots["weapon_hellfury"]["aim_point"], "feet")
		self.assertEqual(bots["ammo_detpack"]["damage"], "400")
		self.assertEqual(bots["ammo_detpack"]["speed"], "400")
		self.assertEqual(bots["ammo_detpack"]["max_ammo"], "10")
		self.assertEqual(bots["ammo_detpack"]["trigger_type"], "continuous")
		self.assertEqual(bots["weapon_remote_detonator"]["max_ammo"], "1")
		self.assertEqual(bots["weapon_remote_detonator"]["trigger_type"], "continuous")
		self.assertEqual(bots["ammo_mines"]["damage"], "150")
		self.assertEqual(bots["ammo_mines"]["max_ammo"], "25")
		self.assertEqual(bots["ammo_dod"]["min_range"], "0")
		self.assertEqual(bots["ammo_dod"]["max_range"], "384")


if __name__ == "__main__":
	unittest.main()
