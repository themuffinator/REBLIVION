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


class UniqueMonsterAIRegressionTest(unittest.TestCase):
	def test_spider_checkattack_traces_players_and_pain_debounces(self) -> None:
		spider_src = (SRC / "m_spider.cpp").read_text(encoding="utf-8")

		check = extract_function_block(spider_src, "MONSTERINFO_CHECKATTACK(spider_checkattack)")
		self.assertIn("CONTENTS_PLAYER", check)
		self.assertIn("FL_NOVISIBLE", check)
		self.assertIn("invisibility_fade_time", check)
		self.assertNotIn("FL_FLY", check)

		pain = extract_function_block(spider_src, "PAIN(spider_pain)")
		self.assertIn("if (level.time < self->pain_debounce_time)", pain)
		self.assertIn("if (!M_ShouldReactToPain(self, mod))", pain)
		self.assertNotIn("skill->value == 3", pain)

	def test_cyborg_checkattack_uses_los_cooldown_and_full_elevation_and_valid_audio(self) -> None:
		cyborg_src = (SRC / "m_cyborg.cpp").read_text(encoding="utf-8")

		check = extract_function_block(cyborg_src, "MONSTERINFO_CHECKATTACK(cyborg_checkattack)")
		self.assertIn("gi.traceline(", check)
		self.assertIn("CONTENTS_PLAYER", check)
		self.assertIn("FL_NOVISIBLE", check)

		check_range = extract_function_block(cyborg_src, "cyborg_check_range")
		self.assertIn("attack_finished", check_range)
		self.assertIn("RANGE_MID", check_range)
		self.assertNotIn("absmin[2]", check_range)
		self.assertNotIn("absmax[2]", check_range)

		footstep = extract_function_block(cyborg_src, "cyborg_footstep")
		self.assertIn("CHAN_BODY", footstep)
		self.assertNotIn("CHAN_VOICE", footstep)

		spawn = extract_function_block(cyborg_src, "SP_monster_cyborg")
		self.assertNotIn('"cyborg/', spawn)
		self.assertIn('"mutant/mutsght1.wav"', spawn)
		self.assertIn('"deatom/dfire.wav"', spawn)
		self.assertIn('"models/objects/deatom/tris.md2"', spawn)

	def test_badass_activation_state_machine_and_death_audio(self) -> None:
		badass_src = (SRC / "m_badass.cpp").read_text(encoding="utf-8")

		run = extract_function_block(badass_src, "MONSTERINFO_RUN(badass_run)")
		self.assertIn("&badass_move_idle_closed", run)
		self.assertIn("&badass_move_activate", run)
		self.assertIn("AI_STAND_GROUND", run)

		sight = extract_function_block(badass_src, "MONSTERINFO_SIGHT(badass_sight)")
		self.assertIn("active_move != &badass_move_activate", sight)

		stand = extract_function_block(badass_src, "MONSTERINFO_STAND(badass_stand)")
		self.assertIn("&badass_move_activate", stand)

		pain = extract_function_block(badass_src, "PAIN(badass_pain)")
		self.assertIn("&badass_move_activate", pain)
		self.assertIn("M_ShouldReactToPain(self, mod)", pain)

		die = extract_function_block(badass_src, "DIE(badass_die)")
		self.assertIn("sound_death", die)

		spawn = extract_function_block(badass_src, "SP_monster_badass")
		self.assertIn('sound_death.assign("tank/death.wav")', spawn)

		deact = badass_src.split("badass_frames_deactivate[] = {", 1)[1].split("};", 1)[0]
		self.assertIn("ai_stand", deact)
		self.assertNotIn("ai_move", deact)

	def test_kigrax_exits_sight_and_scan_loops_and_uses_valid_engine_audio(self) -> None:
		kigrax_src = (SRC / "m_kigrax.cpp").read_text(encoding="utf-8")

		self.assertIn(
			"MMOVE_T(kigrax_move_scan) = { KIGRAX_FRAME_SCAN_FIRST, KIGRAX_FRAME_SCAN_LAST, kigrax_frames_scan, kigrax_stand };",
			kigrax_src,
		)
		self.assertIn(
			"MMOVE_T(kigrax_move_sight) = { KIGRAX_FRAME_SIGHT_FIRST, KIGRAX_FRAME_SIGHT_LAST, kigrax_frames_sight, kigrax_run };",
			kigrax_src,
		)

		stand = extract_function_block(kigrax_src, "MONSTERINFO_STAND(kigrax_stand)")
		self.assertIn("M_SetAnimation(self, &kigrax_move_stand);", stand)

		sight = extract_function_block(kigrax_src, "MONSTERINFO_SIGHT(kigrax_sight)")
		self.assertIn("AI_STAND_GROUND", sight)

		dead = extract_function_block(kigrax_src, "kigrax_dead")
		self.assertIn("self->monsterinfo.engine_sound = 0;", dead)

		spawn = extract_function_block(kigrax_src, "SP_monster_kigrax")
		self.assertNotIn('"kigrax/', spawn)
		self.assertIn('"hover/hovidle1.wav"', spawn)
		self.assertIn("self->monsterinfo.engine_sound = sound_idle;", spawn)
		self.assertNotIn("self->s.sound = sound_idle;", spawn)

	def test_monster_deatomizer_fire_sound_flash_and_soldier_precaches(self) -> None:
		monster_src = (SRC / "g_monster.cpp").read_text(encoding="utf-8")
		mfire = extract_function_block(monster_src, "monster_fire_deatom")
		self.assertIn('"deatom/dfire.wav"', mfire)
		self.assertIn("MZ_NUKE4", mfire)
		self.assertNotIn("monster_muzzleflash(", mfire)

		soldier_src = (SRC / "m_soldier.cpp").read_text(encoding="utf-8")
		deatom_spawn = extract_function_block(soldier_src, "SP_monster_soldier_deatom")
		self.assertIn('"models/objects/deatom/tris.md2"', deatom_spawn)
		self.assertIn('"deatom/dfire.wav"', deatom_spawn)
		self.assertIn('"deatom/dfly.wav"', deatom_spawn)
		self.assertIn('"deatom/dimpact.wav"', deatom_spawn)

	def test_p1_fire_deatom_dodge_ally_exclusion_and_lost_lock_cleanup(self) -> None:
		monster_src = (SRC / "g_monster.cpp").read_text(encoding="utf-8")

		dfire = extract_function_block(monster_src, "void fire_deatom")
		self.assertIn("deatom->flags |= FL_DODGE;", dfire)
		self.assertIn("shooter_is_hostile_monster", dfire)
		self.assertIn("deatom->timestamp = level.time + 10_sec;", dfire)

		dthink = extract_function_block(monster_src, "THINK(deatom_think)")
		self.assertIn("target->health <= 0", dthink)
		self.assertIn("level.time >= self->timestamp", dthink)
		self.assertNotIn("60_sec", dthink)

	def test_p1_spider_leap_hold_single_hit_clear_shot_and_deadzone(self) -> None:
		spider_src = (SRC / "m_spider.cpp").read_text(encoding="utf-8")

		run1 = spider_src.split("spider_frames_run1[] = {", 1)[1].split("};", 1)[0]
		self.assertIn("ai_charge", run1)
		self.assertNotIn("ai_run", run1)

		touch = extract_function_block(spider_src, "TOUCH(spider_charge_touch)")
		self.assertIn("self->style == 1", touch)
		self.assertIn("self->style = 0;", touch)
		self.assertIn("SPIDER_FRAME_RUN1_START + 1", touch)

		end = extract_function_block(spider_src, "void spider_charge_end")
		self.assertIn("monster_jump_finished(self);", end)
		self.assertIn("SPIDER_FRAME_RUN1_START + 7", end)
		self.assertIn("spider_clear_leap(self);", end)

		check = extract_function_block(spider_src, "MONSTERINFO_CHECKATTACK(spider_checkattack)")
		self.assertIn("SPIDER_ATTACK_MIN_RANGE", check)
		self.assertIn("M_CheckClearShot", check)

		rleft = extract_function_block(spider_src, "void spider_rocket_left")
		rright = extract_function_block(spider_src, "void spider_rocket_right")
		self.assertIn("M_CheckClearShot", rleft)
		self.assertIn("visible(self, self->enemy)", rleft)
		self.assertIn("M_CheckClearShot", rright)
		self.assertIn("visible(self, self->enemy)", rright)

	def test_p1_cyborg_backflip_hold_knockdown_bbox_and_clear_shot(self) -> None:
		cyborg_src = (SRC / "m_cyborg.cpp").read_text(encoding="utf-8")

		aend = extract_function_block(cyborg_src, "static void cyborg_attack_end")
		self.assertIn("monster_jump_finished(self);", aend)
		self.assertIn("CYBORG_FRAME_ATTACK_BACKFLIP_FIRST + 7", aend)
		self.assertIn("cyborg_clear_backflip(self);", aend)

		touch = extract_function_block(cyborg_src, "TOUCH(cyborg_touch)")
		self.assertIn("self->style == 1", touch)
		self.assertNotIn("CYBORG_FRAME_ATTACK_BACKFLIP_FIRST + 5", touch)

		melee = extract_function_block(cyborg_src, "MONSTERINFO_MELEE(cyborg_melee)")
		self.assertIn("cyborg_can_backflip(self)", melee)

		hit_r = extract_function_block(cyborg_src, "static void cyborg_hit_right")
		self.assertIn("self->maxs[0]", hit_r)
		self.assertNotIn("self->mins[0]", hit_r)

		run = extract_function_block(cyborg_src, "MONSTERINFO_RUN(cyborg_run)")
		self.assertIn("duck_wait_time", run)
		self.assertNotIn("frandom() < 0.1f", run)

		pdown = extract_function_block(cyborg_src, "static void cyborg_prone_down")
		self.assertIn("self->maxs[2] = -8.0f;", pdown)
		self.assertIn("AI_DUCKED", pdown)

		pain = extract_function_block(cyborg_src, "PAIN(cyborg_pain)")
		self.assertIn("M_ShouldReactToPain(self, mod)", pain)
		self.assertIn("heavy_hit", pain)

		attack = extract_function_block(cyborg_src, "MONSTERINFO_ATTACK(cyborg_attack)")
		self.assertIn("M_CheckClearShot", attack)

		a2 = cyborg_src.split("cyborg_frames_attack2[] = {", 1)[1].split("};", 1)[0]
		self.assertTrue(a2.strip().startswith("{ ai_charge, 0 },"))

	def test_p1_badass_clear_shot_salvo_cap_melee_bash_and_gib_offsets(self) -> None:
		badass_src = (SRC / "m_badass.cpp").read_text(encoding="utf-8")

		check = extract_function_block(badass_src, "MONSTERINFO_CHECKATTACK(badass_checkattack)")
		self.assertIn("M_CheckAttack_Base", check)
		self.assertIn("badass_has_clear_rocket_shot", check)
		self.assertIn("BADASS_MIN_ROCKET_RANGE", check)

		attack = extract_function_block(badass_src, "MONSTERINFO_ATTACK(badass_attack)")
		self.assertNotIn("frandom() < 0.5f", attack)
		self.assertIn("badass_has_clear_rocket_shot", attack)
		self.assertIn("&badass_move_melee", attack)

		loop = extract_function_block(badass_src, "static void badass_attack_loop")
		self.assertIn("BADASS_MAX_SALVO_VOLLEYS", loop)
		self.assertIn("BADASS_MIN_ROCKET_RANGE", loop)
		self.assertIn("badass_run(self);", loop)

		rocket = extract_function_block(badass_src, "static void badass_rocket")
		self.assertIn("M_CheckClearShot", rocket)

		gibs = extract_function_block(badass_src, "THINK(badass_die_gibs)")
		self.assertIn("gib->owner = nullptr;", gibs)
		self.assertIn("right * 32.0f", gibs)

		spawn = extract_function_block(badass_src, "SP_monster_badass")
		self.assertIn("self->monsterinfo.checkattack = badass_checkattack;", spawn)

	def test_p1_kigrax_rake_timing_clear_shot_pain_and_corpse_flag(self) -> None:
		kigrax_src = (SRC / "m_kigrax.cpp").read_text(encoding="utf-8")

		melee2 = kigrax_src.split("kigrax_frames_melee2[] = {", 1)[1].split("};", 1)[0]
		melee2_entries = [line.strip() for line in melee2.splitlines() if "{" in line]
		self.assertIn("kigrax_strike2", melee2_entries[6])
		self.assertNotIn("kigrax_strike2", melee2_entries[4])

		check = extract_function_block(kigrax_src, "MONSTERINFO_CHECKATTACK(kigrax_checkattack)")
		self.assertIn("M_CheckClearShot", check)

		fire = extract_function_block(kigrax_src, "static void kigrax_fire_plasma")
		self.assertIn("M_CheckClearShot", fire)

		pain = extract_function_block(kigrax_src, "PAIN(kigrax_pain)")
		self.assertIn("M_ShouldReactToPain(self, mod)", pain)
		self.assertLess(pain.find("gi.sound("), pain.find("M_ShouldReactToPain"))

		spawn = extract_function_block(kigrax_src, "SP_monster_kigrax")
		self.assertIn("SPAWNFLAG_MONSTER_CORPSE", spawn)
		self.assertIn("self->monsterinfo.checkattack = kigrax_checkattack;", spawn)

	def test_p1_soldier_deatom_speed_attack_routing_and_no_death_homing(self) -> None:
		soldier_src = (SRC / "m_soldier.cpp").read_text(encoding="utf-8")

		run = extract_function_block(soldier_src, "MONSTERINFO_RUN(soldier_run)")
		self.assertIn("soldier_move_run_deatom", run)
		self.assertIn("soldier_move_start_run_deatom", run)

		cock = extract_function_block(soldier_src, "void soldier_cock")
		self.assertIn("soldier_uses_deatomizer(self)", cock)

		fire_v = extract_function_block(soldier_src, "void soldier_fire_vanilla")
		self.assertIn("SPAWNFLAG_MONSTER_DEAD) || soldier_uses_deatomizer(self)", fire_v)

		attack = extract_function_block(soldier_src, "MONSTERINFO_ATTACK(soldier_attack)")
		self.assertIn("self->count < 4 || soldier_uses_deatomizer(self)", attack)

		refire3 = extract_function_block(soldier_src, "void soldier_attack3_refire")
		self.assertIn("soldier_uses_deatomizer(self)", refire3)

		deatom_spawn = extract_function_block(soldier_src, "SP_monster_soldier_deatom")
		self.assertIn("self->monsterinfo.blindfire = true;", deatom_spawn)

	def test_p2_badass_ignore_shots_blindfire_blocked_and_predict_aim(self) -> None:
		badass_src = (SRC / "m_badass.cpp").read_text(encoding="utf-8")

		spawn = extract_function_block(badass_src, "SP_monster_badass")
		self.assertIn("AI_IGNORE_SHOTS", spawn)
		self.assertIn("self->monsterinfo.blindfire = true;", spawn)
		self.assertIn("self->monsterinfo.blocked = badass_blocked;", spawn)

		blocked = extract_function_block(badass_src, "MONSTERINFO_BLOCKED(badass_blocked)")
		self.assertIn("blocked_checkplat(self, dist)", blocked)

		attack = extract_function_block(badass_src, "MONSTERINFO_ATTACK(badass_attack)")
		self.assertIn("AS_BLIND", attack)
		self.assertIn("AI_MANUAL_STEERING", attack)
		self.assertIn("blind_fire_target", attack)

		loop = extract_function_block(badass_src, "static void badass_attack_loop")
		self.assertIn("AI_MANUAL_STEERING", loop)

		rocket = extract_function_block(badass_src, "static void badass_rocket")
		self.assertIn("M_AdjustBlindfireTarget", rocket)
		self.assertIn("PredictAim(", rocket)

	def test_p2_kigrax_alternate_fly_thrusters_settle_plasma_audio_and_impact_explosion(self) -> None:
		kigrax_src = (SRC / "m_kigrax.cpp").read_text(encoding="utf-8")

		self.assertIn(
			"MMOVE_T(kigrax_move_settle) = { KIGRAX_FRAME_SETTLE_FIRST, KIGRAX_FRAME_SETTLE_LAST, kigrax_frames_settle, kigrax_stand };",
			kigrax_src,
		)

		stand = extract_function_block(kigrax_src, "MONSTERINFO_STAND(kigrax_stand)")
		self.assertIn("&kigrax_move_settle", stand)

		fly_params = extract_function_block(kigrax_src, "static void kigrax_set_fly_parameters")
		self.assertIn("fly_thrusters = true;", fly_params)
		self.assertIn("fly_thrusters = false;", fly_params)

		attack = extract_function_block(kigrax_src, "MONSTERINFO_ATTACK(kigrax_attack)")
		self.assertIn("kigrax_set_fly_parameters(self, true);", attack)

		fire = extract_function_block(kigrax_src, "static void kigrax_fire_plasma")
		self.assertIn("PredictAim(", fire)
		self.assertIn("sound_plasma_fire", fire)

		dead = extract_function_block(kigrax_src, "static void kigrax_dead")
		self.assertIn("AI_ALTERNATE_FLY", dead)
		self.assertIn("FL_FLY", dead)
		self.assertIn("self->timestamp", dead)

		dying = extract_function_block(kigrax_src, "static void kigrax_dying_check")
		self.assertIn("self->groundentity", dying)
		self.assertIn("kigrax_explode(self);", dying)
		self.assertIn("KIGRAX_FRAME_DEATH_LAST", dying)

		spawn = extract_function_block(kigrax_src, "SP_monster_kigrax")
		self.assertIn("AI_ALTERNATE_FLY", spawn)
		self.assertIn('sound_plasma_fire.assign("plasma2/fire.wav");', spawn)
		self.assertIn("self->touch = kigrax_touch;", spawn)

	def test_p2_spider_tactical_leap_blocked_predict_aim_and_monster_dead(self) -> None:
		spider_src = (SRC / "m_spider.cpp").read_text(encoding="utf-8")

		run = extract_function_block(spider_src, "MONSTERINFO_RUN(spider_run)")
		self.assertNotIn("&spider_move_run1", run)

		check = extract_function_block(spider_src, "MONSTERINFO_CHECKATTACK(spider_checkattack)")
		self.assertIn("spider_can_leap(self)", check)
		self.assertIn("self->timestamp", check)
		self.assertIn("self->style = 2;", check)

		attack = extract_function_block(spider_src, "MONSTERINFO_ATTACK(spider_attack)")
		self.assertIn("self->style == 2", attack)
		self.assertIn("&spider_move_run1", attack)

		blocked = extract_function_block(spider_src, "MONSTERINFO_BLOCKED(spider_blocked)")
		self.assertIn("blocked_checkjump", blocked)
		self.assertIn("blocked_checkplat", blocked)

		rleft = extract_function_block(spider_src, "void spider_rocket_left")
		rright = extract_function_block(spider_src, "void spider_rocket_right")
		self.assertIn("PredictAim(", rleft)
		self.assertIn("PredictAim(", rright)

		dead = extract_function_block(spider_src, "void spider_dead")
		self.assertIn("monster_dead(self);", dead)

		spawn = extract_function_block(spider_src, "SP_monster_spider")
		self.assertIn("self->monsterinfo.blocked = spider_blocked;", spawn)
		self.assertIn("self->monsterinfo.can_jump = true;", spawn)

	def test_p2_cyborg_dodge_blocked_corpse_predict_aim_and_monster_dead(self) -> None:
		cyborg_src = (SRC / "m_cyborg.cpp").read_text(encoding="utf-8")

		sidestep = extract_function_block(cyborg_src, "MONSTERINFO_SIDESTEP(cyborg_sidestep)")
		self.assertIn("&cyborg_move_attack_backflip", sidestep)
		self.assertIn("&cyborg_move_run", sidestep)

		blocked = extract_function_block(cyborg_src, "MONSTERINFO_BLOCKED(cyborg_blocked)")
		self.assertIn("blocked_checkjump", blocked)
		self.assertIn("blocked_checkplat", blocked)

		fleft = extract_function_block(cyborg_src, "static void cyborg_fire_left")
		fright = extract_function_block(cyborg_src, "static void cyborg_fire_right")
		self.assertIn("PredictAim(", fleft)
		self.assertIn("PredictAim(", fright)

		dead = extract_function_block(cyborg_src, "static void cyborg_dead")
		self.assertIn("monster_dead(self);", dead)

		spawn = extract_function_block(cyborg_src, "SP_monster_cyborg")
		self.assertIn("self->monsterinfo.dodge = M_MonsterDodge;", spawn)
		self.assertIn("self->monsterinfo.sidestep = cyborg_sidestep;", spawn)
		self.assertIn("self->monsterinfo.blocked = cyborg_blocked;", spawn)
		self.assertIn("self->monsterinfo.can_jump = true;", spawn)
		self.assertIn("SPAWNFLAG_MONSTER_CORPSE", spawn)
		corpse_branch = spawn.split("SPAWNFLAG_MONSTER_CORPSE", 1)[1].split("return;", 1)[0]
		self.assertNotIn("takedamage", corpse_branch)

	def test_p2_soldier_deatom_differentiated_damage_speed_and_predict_aim(self) -> None:
		soldier_src = (SRC / "m_soldier.cpp").read_text(encoding="utf-8")
		self.assertIn("SOLDIER_DEATOM_DAMAGE = 35", soldier_src)
		self.assertIn("SOLDIER_DEATOM_SPEED = 550", soldier_src)

		fire_v = extract_function_block(soldier_src, "void soldier_fire_vanilla")
		self.assertIn("PredictAim(", fire_v)
		self.assertIn("SOLDIER_DEATOM_DAMAGE", fire_v)
		self.assertIn("SOLDIER_DEATOM_SPEED", fire_v)

	def test_audit_kigrax_death_drift_pinning_guards_and_audio(self) -> None:
		kigrax_src = (SRC / "m_kigrax.cpp").read_text(encoding="utf-8")

		death_frames = kigrax_src.split("kigrax_frames_death[] = {", 1)[1].split("};", 1)[0]
		self.assertNotIn("ai_move", death_frames)

		die = extract_function_block(kigrax_src, "DIE(kigrax_die)")
		self.assertIn("AI_ALTERNATE_FLY", die)

		attack = extract_function_block(kigrax_src, "MONSTERINFO_ATTACK(kigrax_attack)")
		self.assertIn("fly_position_time = level.time + 1.1_sec;", attack)
		self.assertNotIn("max(self->monsterinfo.fly_position_time", attack)

		run = extract_function_block(kigrax_src, "MONSTERINFO_RUN(kigrax_run)")
		self.assertIn("self->monsterinfo.fly_pinned = false;", run)

		ai_stand_fn = extract_function_block(kigrax_src, "static void kigrax_ai_stand")
		self.assertIn("AI_STAND_GROUND", ai_stand_fn)
		self.assertIn("AI_ALTERNATE_FLY", ai_stand_fn)

		walk = extract_function_block(kigrax_src, "MONSTERINFO_WALK(kigrax_walk)")
		self.assertIn("fly_speed = 90.0f;", walk)

		strike1 = extract_function_block(kigrax_src, "static void kigrax_strike1")
		strike2 = extract_function_block(kigrax_src, "static void kigrax_strike2")
		self.assertIn("!self->enemy || !self->enemy->inuse", strike1)
		self.assertIn("!self->enemy || !self->enemy->inuse", strike2)

		fire = extract_function_block(kigrax_src, "static void kigrax_fire_plasma")
		self.assertIn("CHAN_AUTO, sound_plasma_fire", fire)

	def test_audit_spider_guards_takeoff_timeout_shrink_and_audio(self) -> None:
		spider_src = (SRC / "m_spider.cpp").read_text(encoding="utf-8")

		cend = extract_function_block(spider_src, "void spider_charge_end")
		self.assertNotIn("SPIDER_FRAME_RUN1_START + 1", cend)

		blocked = extract_function_block(spider_src, "MONSTERINFO_BLOCKED(spider_blocked)")
		self.assertIn("!self->groundentity || (self->monsterinfo.aiflags & AI_DUCKED)", blocked)

		pain = extract_function_block(spider_src, "PAIN(spider_pain)")
		self.assertIn("if (!self->groundentity)", pain)
		self.assertIn("spider_clear_leap(self);", pain)

		hit = extract_function_block(spider_src, "void spider_melee_hit")
		self.assertIn("!self->enemy || !self->enemy->inuse", hit)

		jup = extract_function_block(spider_src, "static void spider_jump_up")
		jdown = extract_function_block(spider_src, "static void spider_jump_down")
		self.assertIn("self->groundentity = nullptr;", jup)
		self.assertIn("self->groundentity = nullptr;", jdown)

		die = extract_function_block(spider_src, "DIE(spider_die)")
		self.assertIn("sound_death", die)

		spawn = extract_function_block(spider_src, "SP_monster_spider")
		self.assertIn('sound_death.assign("gladiator/glddeth2.wav")', spawn)
		self.assertIn("spider_shrink", spider_src)
		self.assertIn("spider_footstep", spider_src)

	def test_audit_cyborg_guards_corpse_bbox_pacing_takeoff_and_shrink(self) -> None:
		cyborg_src = (SRC / "m_cyborg.cpp").read_text(encoding="utf-8")

		blocked = extract_function_block(cyborg_src, "MONSTERINFO_BLOCKED(cyborg_blocked)")
		self.assertIn("!self->groundentity || (self->monsterinfo.aiflags & AI_DUCKED)", blocked)

		pain = extract_function_block(cyborg_src, "PAIN(cyborg_pain)")
		self.assertIn("!self->groundentity", pain)
		self.assertIn("&cyborg_move_move", pain)
		self.assertIn("cyborg_clear_backflip(self);", pain)

		die = extract_function_block(cyborg_src, "DIE(cyborg_die)")
		self.assertIn("!self->deadflag && self->maxs[2] < 0.0f", die)

		aend = extract_function_block(cyborg_src, "static void cyborg_attack_end")
		self.assertIn("level.time + random_time(1.0_sec, 1.5_sec)", aend)

		for fn in ("static void cyborg_hit_left", "static void cyborg_hit_right", "static void cyborg_hit_alt"):
			self.assertIn("!self->enemy || !self->enemy->inuse", extract_function_block(cyborg_src, fn))

		jup = extract_function_block(cyborg_src, "static void cyborg_jump_up")
		jdown = extract_function_block(cyborg_src, "static void cyborg_jump_down")
		self.assertIn("self->groundentity = nullptr;", jup)
		self.assertIn("self->groundentity = nullptr;", jdown)
		self.assertIn("cyborg_shrink", cyborg_src)

	def test_audit_badass_soldier_deatom_and_bot_flags(self) -> None:
		badass_src = (SRC / "m_badass.cpp").read_text(encoding="utf-8")
		melee_frames = badass_src.split("badass_frames_melee[] = {", 1)[1].split("};", 1)[0]
		self.assertIn("{ ai_charge, 4.0f }", melee_frames)
		self.assertIn("badass_shrink_thud", badass_src)
		self.assertIn("badass_activate_sound", badass_src)
		self.assertIn("badass_activate_turn", badass_src)
		pain = extract_function_block(badass_src, "PAIN(badass_pain)")
		self.assertIn("&badass_move_deactivate", pain)

		soldier_src = (SRC / "m_soldier.cpp").read_text(encoding="utf-8")
		fire_v = extract_function_block(soldier_src, "void soldier_fire_vanilla")
		self.assertIn("AI_MANUAL_STEERING", fire_v)
		deatom_spawn = extract_function_block(soldier_src, "SP_monster_soldier_deatom")
		self.assertLess(
			deatom_spawn.find("self->health = self->max_health = 40 * st.health_multiplier;"),
			deatom_spawn.find("SP_monster_soldier_x(self, true);"),
		)

		monsters_cfg = (REPO_ROOT / "pack" / "bots" / "monsters.txt").read_text(encoding="utf-8")
		self.assertIn('"monster_badass"\n  flags\t\t\tranged | tank | melee', monsters_cfg.replace("\r\n", "\n"))
		self.assertIn('"monster_kigrax"\n  flags\t\t\tflyer | ranged | melee', monsters_cfg.replace("\r\n", "\n"))


if __name__ == "__main__":
	unittest.main()
