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


class OblivionParityRegressionTest(unittest.TestCase):
	def test_weapons_items_and_client_parity(self) -> None:
		monster_src = (SRC / "g_monster.cpp").read_text(encoding="utf-8")
		dthink = extract_function_block(monster_src, "THINK(deatom_think)")
		self.assertIn("!target || !target->inuse", dthink)
		self.assertNotIn("!target->client", dthink)
		self.assertIn("saved_roll = self->s.angles[ROLL];", dthink)
		self.assertIn("self->s.angles[ROLL] = saved_roll;", dthink)

		dtouch = extract_function_block(monster_src, "TOUCH(deatom_touch)")
		self.assertIn("TE_FLECHETTE", dtouch)
		self.assertNotIn("TE_BLUEHYPERBLASTER", dtouch)

		dfire = extract_function_block(monster_src, "fire_deatom")
		self.assertIn("!(ent->svflags & SVF_MONSTER) && !ent->client", dfire)

		mfire = extract_function_block(monster_src, "monster_fire_deatom")
		self.assertNotIn("monster_muzzleflash(", mfire)

		weapon_src = (SRC / "g_weapon.cpp").read_text(encoding="utf-8")
		plasma = extract_function_block(weapon_src, "fire_plasma_bolt")
		self.assertIn("RF_SHELL_RED | RF_SHELL_GREEN | RF_SHELL_BLUE", plasma)
		self.assertNotIn("RF_WEAPONMODEL", plasma)

		oblit = extract_function_block(weapon_src, "THINK(obliterator_projectile_think)")
		self.assertIn("60_sec", oblit)

		detpack = extract_function_block(weapon_src, "TOUCH(detpack_touch)")
		self.assertIn("self->enemy", detpack)

		dod = extract_function_block(weapon_src, "fire_dod")
		self.assertIn("CHAN_VOICE", dod)

		mine = extract_function_block(weapon_src, "fire_proximity_mine")
		self.assertIn("MASK_PLAYERSOLID", mine)
		self.assertIn("mine->nextthink = 0_ms;", mine)
		self.assertIn("crandom() * 10.0f", mine)

		pweapon_src = (SRC / "p_weapon.cpp").read_text(encoding="utf-8")
		change = extract_function_block(pweapon_src, "ChangeWeapon")
		self.assertIn("remote_view_saved_gunindex", change)
		for fn in (
			"weapon_deatomizer_fire",
			"weapon_dod_fire",
			"Weapon_Plasma_Fire",
			"weapon_detonation_pack_fire",
			"weapon_remote_detonator_fire",
		):
			with self.subTest(weapon_fn=fn):
				block = extract_function_block(pweapon_src, fn)
				self.assertNotIn("gunframe++", block)
		detpack_w = extract_function_block(pweapon_src, "Weapon_DetonationPack")
		self.assertIn("{ 16, 21, 30, 0 }", detpack_w)

		items_src = (SRC / "g_items.cpp").read_text(encoding="utf-8")
		bandolier = extract_function_block(items_src, "Pickup_Bandolier")
		pack = extract_function_block(items_src, "Pickup_Pack")
		self.assertNotIn("AMMO_MAGSLUG", bandolier)
		self.assertNotIn("AMMO_FLECHETTES", bandolier)
		self.assertNotIn("AMMO_MAGSLUG", pack)
		self.assertNotIn("AMMO_FLECHETTES", pack)
		self.assertIn('/* precaches */ "models/objects/dod/tris.md2 dod/DoD_hum.wav dod/DoD.wav"', items_src)

		cmds_src = (SRC / "g_cmds.cpp").read_text(encoding="utf-8")
		self.assertIn('"Rifle Plasma"', extract_function_block(cmds_src, "Cmd_Give_f"))
		self.assertIn("Cmd_UseToggle_f", cmds_src)
		self.assertIn('"usetoggle"', extract_function_block(cmds_src, "ClientCommand"))

		client_src = (SRC / "p_client.cpp").read_text(encoding="utf-8")
		obituary = extract_function_block(client_src, "ClientObituary")
		self.assertIn("case MOD_MINE_SPLASH:", obituary)
		self.assertIn("has a short memory.", obituary)
		self.assertIn("pistol-whipped", obituary)
		self.assertIn("hot sticky plasma", obituary)
		deatom_ent = extract_function_block(client_src, "G_DeatomizeEntity")
		self.assertIn("MZ_LOGOUT | MZ_SILENCED", deatom_ent)
		cthink = extract_function_block(client_src, "ClientThink")
		self.assertNotIn("else if (client->remote_view_active)", cthink)

		view_src = (SRC / "p_view.cpp").read_text(encoding="utf-8")
		endframe = extract_function_block(view_src, "ClientEndServerFrame")
		self.assertIn("if (!current_client->remote_view_active)", endframe)

	def test_boss_disintegration_exemption_and_monster_parity(self) -> None:
		monster_src = (SRC / "g_monster.cpp").read_text(encoding="utf-8")
		self.assertNotIn("Monster_SpawnCorpse", monster_src)
		can_disint = extract_function_block(monster_src, "M_CanDisintegrate")
		for boss_die in ("badass_die", "boss2_die", "jorg_die", "makron_die", "supertank_die"):
			self.assertIn(boss_die, can_disint)
		process_pain = extract_function_block(monster_src, "M_ProcessPain")
		self.assertIn("MOD_DISINTEGRATOR && M_CanDisintegrate(e)", process_pain)
		m_deatom = extract_function_block(monster_src, "M_DeatomizeMonster")
		self.assertIn("EV_PLAYER_TELEPORT", m_deatom)
		self.assertIn("self->think = G_FreeEdict;", m_deatom)

		actor_src = (SRC / "m_actor.cpp").read_text(encoding="utf-8")
		actor_run = extract_function_block(actor_src, "MONSTERINFO_RUN(actor_run)")
		self.assertIn("(level.time < self->pain_debounce_time) && !self->enemy", actor_run)
		self.assertNotIn("MOD_DISINTEGRATOR", extract_function_block(actor_src, "DIE(actor_die)"))

		badass_src = (SRC / "m_badass.cpp").read_text(encoding="utf-8")
		self.assertIn("MZ2_TANK_ROCKET_1", extract_function_block(badass_src, "badass_rocket"))
		self.assertIn("self->s.frame++", extract_function_block(badass_src, "THINK(badass_gib_think)"))
		self.assertIn("MOVETYPE_TOSS", extract_function_block(badass_src, "THINK(badass_die_gibs)"))

		kigrax_src = (SRC / "m_kigrax.cpp").read_text(encoding="utf-8")
		self.assertIn("KIGRAX_STAND_SELECT_CHANCE = 0.3f", kigrax_src)
		self.assertIn("KIGRAX_MELEE_PRIMARY_CHANCE = 0.7f", kigrax_src)
		self.assertIn("irandom(10, 16)", extract_function_block(kigrax_src, "kigrax_strike1"))
		self.assertIn("irandom(20, 40)", extract_function_block(kigrax_src, "kigrax_strike2"))
		self.assertIn("MZ2_TANK_BLASTER_1", extract_function_block(kigrax_src, "kigrax_fire_plasma"))
		self.assertNotIn("nextthink = 0_ms", extract_function_block(kigrax_src, "kigrax_dead"))
		self.assertNotIn("MOD_DISINTEGRATOR", extract_function_block(kigrax_src, "DIE(kigrax_die)"))

		cyborg_src = (SRC / "m_cyborg.cpp").read_text(encoding="utf-8")
		self.assertIn("CYBORG_MELEE_DAMAGE_MAX = 15", cyborg_src)
		self.assertIn("CYBORG_COLLISION_DAMAGE_MAX = 50", cyborg_src)
		self.assertIn("irandom(0, 3)", extract_function_block(cyborg_src, "cyborg_footstep"))
		self.assertIn("AI_DUCKED", extract_function_block(cyborg_src, "cyborg_attack_start"))
		self.assertIn("r < 0.3f", extract_function_block(cyborg_src, "MONSTERINFO_MELEE(cyborg_melee)"))
		self.assertIn("frandom() < 0.33f", extract_function_block(cyborg_src, "PAIN(cyborg_pain)"))
		self.assertNotIn("MOD_DISINTEGRATOR", extract_function_block(cyborg_src, "DIE(cyborg_die)"))

		spider_src = (SRC / "m_spider.cpp").read_text(encoding="utf-8")
		self.assertIn("SPIDER_CHARGE_DAMAGE_MAX = 50", spider_src)
		self.assertIn("irandom(20, 25)", extract_function_block(spider_src, "spider_melee_hit"))
		self.assertIn("CHAN_AUTO", extract_function_block(spider_src, "spider_melee_hit"))
		self.assertIn("MZ2_CHICK_ROCKET_1", extract_function_block(spider_src, "spider_rocket_left"))
		self.assertIn("MZ2_CHICK_ROCKET_1", extract_function_block(spider_src, "spider_rocket_right"))
		self.assertIn("self->mass = 400;", extract_function_block(spider_src, "SP_monster_spider"))
		self.assertNotIn("MOD_DISINTEGRATOR", extract_function_block(spider_src, "DIE(spider_die)"))

		for filename, spawner in (
			("m_berserk.cpp", "SP_monster_berserk"),
			("m_brain.cpp", "SP_monster_brain"),
			("m_chick.cpp", "SP_monster_chick"),
			("m_gladiator.cpp", "SP_monster_gladiator"),
			("m_gunner.cpp", "SP_monster_gunner"),
			("m_infantry.cpp", "SP_monster_infantry"),
			("m_soldier.cpp", "SP_monster_soldier_x"),
			("m_tank.cpp", "SP_monster_tank"),
		):
			with self.subTest(corpse_file=filename):
				src = (SRC / filename).read_text(encoding="utf-8")
				block = extract_function_block(src, spawner)
				self.assertIn("SPAWNFLAG_MONSTER_CORPSE", block)
				self.assertIn("self->s.skinnum |= 1;", block)

	def test_entities_camera_rtdu_and_movers_parity(self) -> None:
		target_src = (SRC / "g_target.cpp").read_text(encoding="utf-8")
		trocket = extract_function_block(target_src, "SP_target_rocket")
		self.assertIn("100 + irandom(20)", trocket)
		self.assertIn("self->speed = 650;", trocket)
		tlaser_think = extract_function_block(target_src, "THINK(target_laser_think)")
		self.assertIn("self->owner = nullptr;", tlaser_think)
		self.assertNotIn("self->owner = world;", tlaser_think)
		tlaser_start = extract_function_block(target_src, "THINK(target_laser_start)")
		self.assertIn("self->s.frame = 2;", tlaser_start)

		trigger_src = (SRC / "g_trigger.cpp").read_text(encoding="utf-8")
		tpush = extract_function_block(trigger_src, "SP_trigger_push")
		self.assertIn("oblivion_start_off", tpush)

		rtrain_src = (SRC / "g_rtrain.cpp").read_text(encoding="utf-8")
		self.assertIn("if (ent->speed > 0.0f)", extract_function_block(rtrain_src, "THINK(rotate_train_find)"))

		func_src = (SRC / "g_func.cpp").read_text(encoding="utf-8")
		self.assertIn("SPAWNFLAG_ROTATING_OBLIVION_LOOP = 32_spawnflag;", func_src)
		self.assertIn("rotating_has_decel", extract_function_block(func_src, "USE(rotating_use)"))
		self.assertIn("self->dmg = 20;", extract_function_block(func_src, "SP_func_train"))

		cam_src = (SRC / "g_camera.cpp").read_text(encoding="utf-8")
		self.assertIn("move_time / FRAME_TIME_S.seconds()", extract_function_block(cam_src, "Camera_MoveStep"))
		self.assertIn("Camera_ResetPathState(self, self->target != nullptr);", extract_function_block(cam_src, "Camera_Activate"))
		cthink = extract_function_block(cam_src, "THINK(Camera_Think)")
		self.assertIn("self->enemy->velocity * 0.1f", cthink)
		self.assertNotIn("current_forward", cthink)

		rtdu_src = (SRC / "g_rtdu.cpp").read_text(encoding="utf-8")
		rcmd = extract_function_block(rtdu_src, "REMOTE_VIEW_CMD(RTDU_RemoteViewCmd)")
		self.assertIn("* 0.25f", rcmd)
		self.assertIn("turret->pain_debounce_time", rcmd)
		rthink = extract_function_block(rtdu_src, "THINK(RTDU_TurretThink)")
		self.assertIn("self->timestamp > 0_ms", rthink)
		self.assertIn("self->target_ent->velocity = self->velocity;", rthink)
		self.assertIn("MASK_PLAYERSOLID", extract_function_block(rtdu_src, "RTDU_InitTurret"))

		misc_src = (SRC / "g_misc.cpp").read_text(encoding="utf-8")
		self.assertIn("THINK(ScreenFader_Begin)", misc_src)
		self.assertIn("void G_ScreenFade_RebuildActive()", misc_src)
		self.assertNotIn("self->wait = 1.0f;", extract_function_block(misc_src, "SP_misc_screenfader"))
		self.assertIn("G_ScreenFade_RebuildActive();", extract_function_block((SRC / "g_save.cpp").read_text(encoding="utf-8"), "ReadLevelJson"))

	def test_round2_retail_parity_fixes(self) -> None:
		for filename, spawner, marker in (
			("m_actor.cpp", "SP_misc_actor", "SPAWNFLAG_ACTOR_CORPSE"),
			("m_spider.cpp", "SP_monster_spider", "SPAWNFLAG_SPIDER_CORPSE"),
			("m_tank.cpp", "SP_monster_tank", "SPAWNFLAG_MONSTER_CORPSE"),
		):
			with self.subTest(corpse_crash_guard=filename):
				block = extract_function_block((SRC / filename).read_text(encoding="utf-8"), spawner)
				corpse_branch = block.split(marker, 1)[1].split("return;", 1)[0]
				self.assertNotIn("takedamage", corpse_branch)
				self.assertNotIn("tank_dead", corpse_branch)

		for filename, spawner, bogus_name in (
			("m_badass.cpp", "SP_monster_badass", '"monster_tank"'),
			("m_cyborg.cpp", "SP_monster_cyborg", '"monster_gladiator"'),
			("m_kigrax.cpp", "SP_monster_kigrax", '"monster_hover"'),
			("m_spider.cpp", "SP_monster_spider", '"monster_chick"'),
			("m_soldier.cpp", "SP_monster_soldier_deatom", '"monster_soldier_ss"'),
		):
			with self.subTest(classname_preserved=filename):
				block = extract_function_block((SRC / filename).read_text(encoding="utf-8"), spawner)
				self.assertNotIn(f"self->classname = {bogus_name};", block)

		view_src = (SRC / "p_view.cpp").read_text(encoding="utf-8")
		self.assertNotIn("IT_WEAPON_PHALANX", extract_function_block(view_src, "G_SetClientSound"))

		weapon_src = (SRC / "g_weapon.cpp").read_text(encoding="utf-8")
		oblit_fire = extract_function_block(weapon_src, "fire_obliterator_projectile")
		self.assertIn("EF_GRENADE", oblit_fire)
		self.assertNotIn("EF_ROCKET", oblit_fire)
		mine_exp = extract_function_block(weapon_src, "THINK(proximity_mine_explode)")
		self.assertIn("MULTICAST_PVS", mine_exp)
		self.assertNotIn("MULTICAST_PHS", mine_exp)

		rtdu_src = (SRC / "g_rtdu.cpp").read_text(encoding="utf-8")
		self.assertIn("gi.multicast(self->s.origin, MULTICAST_PVS, false);", extract_function_block(rtdu_src, "RTDU_TurretAttack"))

		pweapon_src = (SRC / "p_weapon.cpp").read_text(encoding="utf-8")
		self.assertIn("ent->client->grenade_finished_time = 0_ms;", extract_function_block(pweapon_src, "Weapon_ProximityMines"))
		deatom_fire = extract_function_block(pweapon_src, "weapon_deatomizer_fire")
		self.assertIn("DEATOMIZER_AMMO_COST = 10", deatom_fire)
		self.assertIn("weapons/noammo.wav", deatom_fire)
		self.assertNotIn("PlayerNoise", extract_function_block(pweapon_src, "weapon_detonation_pack_fire"))

		items_src = (SRC / "g_items.cpp").read_text(encoding="utf-8")
		self.assertNotIn("IT_WEAPON_DISRUPTOR", extract_function_block(items_src, "G_WeaponAmmoRequired"))
		self.assertIn("item->id == IT_AMMO_GRENADES", extract_function_block(items_src, "Drop_Ammo"))
		self.assertNotIn("item = GetItemByIndex(IT_WEAPON_DISRUPTOR);", extract_function_block(items_src, "SpawnItem"))
		detpack_item = items_src.split('/* classname */ "ammo_detpack",', 1)[1].split("},", 1)[0]
		self.assertIn("/* world_model_flags */ EF_NONE,", detpack_item)
		self.assertNotIn("IF_NO_INFINITE_AMMO", detpack_item)
		pplasma_item = items_src.split('/* classname */ "ammo_pistolplasma",', 1)[1].split("},", 1)[0]
		self.assertIn("/* world_model */ nullptr,", pplasma_item)

		cmds_src = (SRC / "g_cmds.cpp").read_text(encoding="utf-8")
		use_block = extract_function_block(cmds_src, "Cmd_Use_f")
		self.assertIn('Q_strcasecmp(cmd, "use_only")', use_block)
		self.assertIn("toggled_pair ||", use_block)

		client_src = (SRC / "p_client.cpp").read_text(encoding="utf-8")
		self.assertIn('"gender"', extract_function_block(client_src, "ClientObituaryGender"))
		self.assertIn("had its electrons unbound by", extract_function_block(client_src, "ClientObituary"))

		misc_src = (SRC / "g_misc.cpp").read_text(encoding="utf-8")
		self.assertIn("self->mins = { -32, -32, -24 };", extract_function_block(misc_src, "SP_info_teleport_dest"))
		self.assertIn("self->maxs = { 32, 32, 16 };", extract_function_block(misc_src, "SP_info_teleport_dest"))
		self.assertIn("self->wait ? self->wait", extract_function_block(misc_src, "DIE(func_explosive_explode)"))
		self.assertIn("self->wait = (float) (self->dmg * self->count + 40);", extract_function_block(misc_src, "SP_func_explosive"))

		target_src = (SRC / "g_target.cpp").read_text(encoding="utf-8")
		self.assertIn("self->delay, self->count", extract_function_block(target_src, "USE(use_target_rocket)"))
		self.assertIn("self->delay = 120.0f;", extract_function_block(target_src, "SP_target_rocket"))

		spawn_src = (SRC / "g_spawn.cpp").read_text(encoding="utf-8")
		self.assertIn("FIELD_AUTO(mangle),", spawn_src)
		self.assertNotIn('FIELD_AUTO_NAMED("mangle", rotate),', spawn_src)
		self.assertIn("FIELD_AUTO(mangle),", (SRC / "g_save.cpp").read_text(encoding="utf-8"))

		func_src = (SRC / "g_func.cpp").read_text(encoding="utf-8")
		self.assertIn("self->use = nullptr;", extract_function_block(func_src, "USE(rotating_use)"))
		self.assertIn("ent->s.angles = ent->mangle;", extract_function_block(func_src, "SP_func_rotating"))
		self.assertNotIn("ent->decel = ent->accel;", extract_function_block(func_src, "SP_func_rotating"))
		self.assertIn("% 360", extract_function_block(func_src, "MOVEINFO_ENDFUNC(rotating_done)"))

		cam_src = (SRC / "g_camera.cpp").read_text(encoding="utf-8")
		self.assertIn("<= level.time", extract_function_block(cam_src, "THINK(Camera_Think)"))


if __name__ == "__main__":
	unittest.main()
