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


class UniqueWeaponsTier2RegressionTest(unittest.TestCase):
	def test_plasma_rifle_baseline_regen_and_exact_regen_cadence(self) -> None:
		pweapon_src = (SRC / "p_weapon.cpp").read_text(encoding="utf-8")
		cmds_src = (SRC / "g_cmds.cpp").read_text(encoding="utf-8")

		pickup = extract_function_block(pweapon_src, "Pickup_Weapon")
		self.assertIn("index == IT_WEAPON_PHALANX && other->client->pers.plasma_rifle_regen_divisor < 1", pickup)
		self.assertIn("other->client->pers.plasma_rifle_regen_divisor = 1;", pickup)

		give = extract_function_block(cmds_src, "Cmd_Give_f")
		self.assertIn("i == IT_WEAPON_PHALANX && ent->client->pers.plasma_rifle_regen_divisor < 1", give)

		regen = extract_function_block(pweapon_src, "Oblivion_UpdateWeaponRegen")
		self.assertIn("cl->plasma_pistol_next_regen + 1_sec <= level.time", regen)
		self.assertIn("cl->plasma_rifle_next_regen + regen_interval <= level.time", regen)

	def test_deatomizer_brush_impacts_lockon_best_dist_and_boss_exemptions(self) -> None:
		monster_src = (SRC / "g_monster.cpp").read_text(encoding="utf-8")

		dtouch = extract_function_block(monster_src, "TOUCH(deatom_touch)")
		self.assertNotIn("else if (other == world)", dtouch)
		self.assertIn("TE_FLECHETTE", dtouch)

		dfire = extract_function_block(monster_src, "fire_deatom")
		dot_branch = dfire.split("if (dot > best_dot)", 1)[1].split("}", 1)[0]
		self.assertIn("best_dist = dist;", dot_branch)

		can_disint = extract_function_block(monster_src, "M_CanDisintegrate")
		for boss_die in (
			"badass_die",
			"boss2_die",
			"jorg_die",
			"makron_die",
			"supertank_die",
			"carrier_die",
			"widow_die",
			"widow2_die",
			"guardian_die",
		):
			self.assertIn(boss_die, can_disint)

	def test_detpack_bbox_bsp_stick_remote_sync_and_damage_scaling(self) -> None:
		weapon_src = (SRC / "g_weapon.cpp").read_text(encoding="utf-8")
		pweapon_src = (SRC / "p_weapon.cpp").read_text(encoding="utf-8")
		client_src = (SRC / "p_client.cpp").read_text(encoding="utf-8")

		fire_det = extract_function_block(weapon_src, "fire_detpack")
		self.assertIn("charge->mins = { -4.f, -4.f, -4.f };", fire_det)
		self.assertIn("charge->maxs = { 4.f, 4.f, 4.f };", fire_det)

		touch_det = extract_function_block(weapon_src, "TOUCH(detpack_touch)")
		self.assertIn("other == world || other->solid == SOLID_BSP", touch_det)
		self.assertIn("self->enemy = other;", touch_det)
		self.assertIn("G_SyncRemoteDetonatorInventory(owner);", touch_det)

		detonate = extract_function_block(weapon_src, "THINK(detpack_detonate)")
		self.assertIn("G_SyncRemoteDetonatorInventory(owner);", detonate)

		sync_fn = extract_function_block(weapon_src, "G_SyncRemoteDetonatorInventory")
		self.assertIn("G_HasActiveDetpacks(owner, ignore)", sync_fn)
		self.assertIn("owner->client->pers.inventory[IT_AMMO_TESLA] = 0;", sync_fn)

		noammo = extract_function_block(pweapon_src, "NoAmmoWeaponChange")
		self.assertIn("item->id == IT_AMMO_TESLA && !G_HasActiveDetpacks(ent)", noammo)

		det_fire = extract_function_block(pweapon_src, "weapon_detonation_pack_fire")
		self.assertIn("if (G_HasActiveDetpacks(ent))", det_fire)
		self.assertIn("damage *= damage_multiplier;", det_fire)
		self.assertIn("G_RemoveAmmo(ent, 1);", det_fire)
		self.assertNotIn("ent->client->pers.inventory[IT_AMMO_TRAP]--;", det_fire)

		put_client = extract_function_block(client_src, "PutClientInServer")
		self.assertIn("G_SyncRemoteDetonatorInventory(ent);", put_client)

	def test_laser_mines_los_corpses_ascent_touch_world_cap_and_quad_scaling(self) -> None:
		weapon_src = (SRC / "g_weapon.cpp").read_text(encoding="utf-8")
		pweapon_src = (SRC / "p_weapon.cpp").read_text(encoding="utf-8")

		limit_fn = extract_function_block(weapon_src, "mine_enforce_limit")
		self.assertIn("mine->owner == world", limit_fn)

		mine_think = extract_function_block(weapon_src, "THINK(proximity_mine_think)")
		self.assertIn("ent->health <= 0 || ent->deadflag", mine_think)
		self.assertIn("if (!CanDamage(ent, self))", mine_think)

		mine_touch = extract_function_block(weapon_src, "TOUCH(proximity_mine_touch)")
		self.assertIn("if (self->think != proximity_mine_think)", mine_touch)
		self.assertIn("level.time >= self->pain_debounce_time", mine_touch)
		self.assertIn("other->health > 0 && !other->deadflag", mine_touch)

		mine_fire = extract_function_block(weapon_src, "fire_proximity_mine")
		self.assertIn("mine->dmg = 150 * mult;", mine_fire)
		self.assertIn("mine->style = 40 * mult;", mine_fire)

		laser_think = extract_function_block(weapon_src, "THINK(proximity_mine_laser_think)")
		self.assertIn("child->dmg = self->style > 0 ? self->style : 40;", laser_think)

		w_mine_fire = extract_function_block(pweapon_src, "Weapon_ProximityMines_Fire")
		self.assertIn("is_quad ? damage_multiplier : 1", w_mine_fire)

	def test_dod_autoswitch_noise_damage_mult_and_rtdu_hud_ammo(self) -> None:
		weapon_src = (SRC / "g_weapon.cpp").read_text(encoding="utf-8")
		pweapon_src = (SRC / "p_weapon.cpp").read_text(encoding="utf-8")
		hud_src = (SRC / "p_hud.cpp").read_text(encoding="utf-8")

		dod_wfire = extract_function_block(pweapon_src, "weapon_dod_fire")
		self.assertIn("is_quad ? damage_multiplier : 1", dod_wfire)
		self.assertIn("PlayerNoise(ent, ent->s.origin, PNOISE_WEAPON);", dod_wfire)
		self.assertIn("G_RemoveAmmo(ent, 1);", dod_wfire)
		self.assertIn("NoAmmoWeaponChange(ent, false);", dod_wfire)

		dod_fire = extract_function_block(weapon_src, "fire_dod")
		self.assertIn("dod->count = mult;", dod_fire)
		self.assertIn("dod->dmg = 50 * mult;", dod_fire)

		dod_pulse = extract_function_block(weapon_src, "THINK(dod_pulse_think)")
		self.assertIn("25 * (self->count > 0 ? self->count : 1)", dod_pulse)

		set_stats = extract_function_block(hud_src, "G_SetStats")
		self.assertIn("ent->client->remote_view_entity == ent->client->rtdu_turret", set_stats)
		self.assertIn("ent->client->ps.stats[STAT_AMMO] = max(0, ent->client->rtdu_turret->count);", set_stats)


if __name__ == "__main__":
	unittest.main()
