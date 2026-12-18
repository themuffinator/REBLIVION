from pathlib import Path
import unittest


REPO_ROOT = Path(__file__).resolve().parent.parent
ACTOR_SOURCE = REPO_ROOT / "src" / "m_actor.cpp"
AI_SOURCE = REPO_ROOT / "src" / "g_ai.cpp"
LOCAL_HEADER = REPO_ROOT / "src" / "g_local.h"
TRAIL_SOURCE = REPO_ROOT / "src" / "p_trail.cpp"
KIGRAX_SOURCE = REPO_ROOT / "src" / "m_kigrax.cpp"
HUBA_MAP = REPO_ROOT / "src" / "maps" / "obl" / "huba.map"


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


class MiscActorRuntimeRegressionTest(unittest.TestCase):
	@classmethod
	def setUpClass(cls) -> None:
		cls.actor_source = ACTOR_SOURCE.read_text(encoding="utf-8")
		cls.ai_source = AI_SOURCE.read_text(encoding="utf-8")
		cls.header_source = LOCAL_HEADER.read_text(encoding="utf-8")
		cls.trail_source = TRAIL_SOURCE.read_text(encoding="utf-8")
		cls.kigrax_source = KIGRAX_SOURCE.read_text(encoding="utf-8")
		cls.huba_source = HUBA_MAP.read_text(encoding="utf-8")

	def test_actor_attack_endfunc_resumes_single_shot_paths(self) -> None:
		self.assertIn("AI_ACTOR_TEMP_HOLD = bit_v<43>", self.header_source)
		self.assertIn("bool Actor_ResumeScriptedPath(edict_t *self);", self.header_source)
		self.assertIn("actor_attack_finished", self.actor_source)
		self.assertIn("actor_attack_finished };", self.actor_source)

		block = extract_function_block(self.actor_source, "actor_attack_finished")
		self.assertIn("AI_ACTOR_SHOOT_ONCE", block)
		self.assertIn("self->enemy = nullptr;", block)
		self.assertIn("Actor_ResumeScriptedPath(self)", block)

	def test_actor_checkattack_handles_single_shot_and_blocked_stand_ground(self) -> None:
		self.assertIn("bool Actor_SanitizeEnemy(edict_t *self);", self.header_source)

		block = extract_function_block(self.actor_source, "actor_checkattack")
		self.assertIn("Actor_SanitizeEnemy(self)", block)
		self.assertIn("AI_ACTOR_SHOOT_ONCE", block)
		self.assertIn("M_CheckClearShot(self, monster_flash_offset[MZ2_ACTOR_MACHINEGUN_1])", block)
		self.assertIn("M_CheckAttack_Base(self, 0.85f, 0.85f, 0.7f, 0.45f, 0.18f, 1.0f)", block)

	def test_target_actor_touch_queues_waits_and_marks_temporary_hold(self) -> None:
		block = extract_function_block(self.actor_source, "target_actor_touch")
		self.assertIn("Actor_QueueNodePause(other, self->wait);", block)
		self.assertIn("other->monsterinfo.aiflags |= AI_ACTOR_TEMP_HOLD;", block)
		self.assertIn("other->monsterinfo.pausetime = other->timestamp;", block)

	def test_good_guy_actor_can_break_script_path_for_nearby_hostiles(self) -> None:
		block = extract_function_block(self.ai_source, "FindTarget")
		self.assertIn("Actor_FindEnemyTarget(self, ACTOR_PATH_COMBAT_RANGE)", block)
		self.assertIn("Actor_IsPathNode(self->goalentity) || Actor_IsPathNode(self->movetarget)", block)

	def test_companion_escort_selection_is_player_anchored_and_coop_aware(self) -> None:
		block = extract_function_block(self.ai_source, "Actor_SelectEscortTarget")
		self.assertIn("self->target_ent", block)
		self.assertIn("active_players()", block)
		self.assertIn("Actor_ScoreEscortTarget(self, player, current)", block)
		self.assertIn("ACTOR_ESCORT_SWITCH_SCORE", block)

		score_block = extract_function_block(self.ai_source, "Actor_ScoreEscortTarget")
		self.assertIn("Actor_CountFollowers(player, self)", score_block)
		self.assertIn("Actor_PlayerUnderPressure(player)", score_block)
		self.assertIn("self->enemy && self->enemy->inuse && self->enemy->enemy == player", score_block)

	def test_follow_target_selection_uses_escort_state_and_breadcrumbs(self) -> None:
		block = extract_function_block(self.ai_source, "Actor_FindFollowTarget")
		self.assertIn("escort = Actor_SelectEscortTarget(self);", block)
		self.assertIn("self->target_ent = escort;", block)
		self.assertIn("goal = Actor_SelectFollowGoal(self, escort);", block)
		self.assertIn("self->goalentity = self->movetarget = goal;", block)
		self.assertIn("ACTOR_FOLLOW_FRONT_STOP_DISTANCE", block)
		self.assertIn("ACTOR_FOLLOW_RUN_DISTANCE", block)
		self.assertIn("ACTOR_FOLLOW_WALK_DISTANCE", block)
		self.assertIn("ACTOR_FOLLOW_STOP_DISTANCE", block)

		select_block = extract_function_block(self.ai_source, "Actor_SelectFollowGoal")
		self.assertIn("visible(self, escort)", select_block)
		self.assertIn("Actor_PickEscortBreadcrumb(self, escort)", select_block)

		breadcrumb_block = extract_function_block(self.ai_source, "Actor_PickEscortBreadcrumb")
		self.assertIn("PlayerTrail_PickTarget(self, escort, false)", breadcrumb_block)
		self.assertIn("PlayerTrail_PickTarget(self, escort, true)", breadcrumb_block)
		self.assertIn("escort->client->trail_head", breadcrumb_block)
		self.assertIn("best_visible", breadcrumb_block)
		self.assertIn("best_any", breadcrumb_block)

	def test_companion_threat_selection_prioritizes_player_protection(self) -> None:
		block = extract_function_block(self.ai_source, "Actor_ScoreThreatTarget")
		self.assertIn("ent->enemy == escort", block)
		self.assertIn("visible(escort, ent)", block)
		self.assertIn("!infront(escort, ent)", block)
		self.assertIn("Actor_PlayerUnderPressure(escort)", block)
		self.assertIn("ACTOR_PLAYER_PROTECT_RANGE", block)

	def test_idle_companions_only_break_follow_for_protection_threats(self) -> None:
		block = extract_function_block(self.ai_source, "FindTarget")
		self.assertIn("Actor_FindEnemyTarget(self, ACTOR_PLAYER_PROTECT_RANGE)", block)
		self.assertIn("Actor_FindEnemyTarget(self, ACTOR_PATH_COMBAT_RANGE)", block)

	def test_damage_reaction_uses_actor_specific_hook_and_never_inherits_player_enemy(self) -> None:
		self.assertIn("edict_t *PlayerTrail_PickTarget(edict_t *self, edict_t *target, bool next);", self.header_source)

		combat_source = (REPO_ROOT / "src" / "g_combat.cpp").read_text(encoding="utf-8")
		combat_block = extract_function_block(combat_source, "M_ReactToDamage")
		self.assertIn("Actor_ReactToDamage(targ, attacker, inflictor)", combat_block)
		self.assertLess(
			combat_source.index("Actor_ReactToDamage(targ, attacker, inflictor)"),
			combat_source.index("if (!(attacker->client) && !(attacker->svflags & SVF_MONSTER))"),
		)

		reaction_block = extract_function_block(self.ai_source, "Actor_ReactToDamage")
		self.assertIn("Actor_ResolveDamageThreat(attacker, inflictor)", reaction_block)
		self.assertIn("edict_t *threat =", reaction_block)
		self.assertIn("if (attacker->client || (attacker->monsterinfo.aiflags & AI_GOOD_GUY))", reaction_block)
		self.assertIn("Actor_BeginDefensiveFire(self, escort, threat)", reaction_block)
		self.assertIn("self->enemy = threat;", reaction_block)
		self.assertNotIn("attacker->enemy", reaction_block)

	def test_companion_cleanup_sanitizes_player_enemy_and_can_withdraw(self) -> None:
		sanitize_block = extract_function_block(self.ai_source, "Actor_SanitizeEnemy")
		self.assertIn("self->enemy->client", sanitize_block)
		self.assertIn("Actor_ResolveDamageThreat(self->monsterinfo.damage_attacker, self->monsterinfo.damage_inflictor)", sanitize_block)
		self.assertIn("self->goalentity = threat;", sanitize_block)
		self.assertIn("self->goalentity = self->movetarget;", sanitize_block)
		self.assertIn("self->monsterinfo.last_player_enemy = nullptr;", sanitize_block)

		run_block = extract_function_block(self.ai_source, "void ai_run(edict_t *self, float dist)")
		self.assertIn("Actor_SanitizeEnemy(self)", run_block)
		self.assertIn("Actor_ShouldWithdraw(self, escort, self->enemy)", run_block)
		self.assertIn("Actor_FindFollowTarget(self);", run_block)
		self.assertIn("self->goalentity = self->movetarget;", run_block)

	def test_friendly_actor_pain_and_firing_paths_reject_player_targets(self) -> None:
		pain_block = extract_function_block(self.actor_source, "actor_pain")
		self.assertIn("Actor_SanitizeEnemy(self);", pain_block)
		self.assertIn("!(self->monsterinfo.aiflags & AI_ACTOR_FRIENDLY)", pain_block)

		fire_block = extract_function_block(self.actor_source, "actorMachineGun")
		self.assertIn("Actor_SanitizeEnemy(self)", fire_block)

	def test_player_trail_can_be_picked_for_explicit_follow_target(self) -> None:
		block = extract_function_block(self.trail_source, "PlayerTrail_PickTarget")
		self.assertIn("!self || !target || !target->client || !target->client->trail_head", block)
		self.assertIn("for (marker = target->client->trail_head; marker; marker = marker->enemy)", block)
		self.assertIn("return PlayerTrail_PickTarget(self, self->enemy, next);", self.trail_source)

	def test_misc_actor_spawns_as_ranged_companion_and_clears_escort_on_script_use(self) -> None:
		spawn_block = extract_function_block(self.actor_source, "SP_misc_actor")
		self.assertIn("self->monsterinfo.combat_style = COMBAT_RANGED;", spawn_block)
		self.assertIn("!self->spawnflags.has(SPAWNFLAG_MONSTER_TRIGGER_SPAWN)", spawn_block)

		leave_idle_block = extract_function_block(self.actor_source, "Actor_LeaveIdlePath")
		self.assertIn("self->target_ent = nullptr;", leave_idle_block)
		self.assertIn("AI_ACTOR_DEFENSIVE_FIRE", leave_idle_block)

		use_block = extract_function_block(self.actor_source, "actor_use")
		self.assertIn("self->target_ent = nullptr;", use_block)
		self.assertIn("if (self->monsterinfo.aiflags & AI_SPAWNED_ALIVE)", use_block)
		self.assertIn("self->target = nullptr;", use_block)

	def test_start_on_huba_actor_keeps_route_until_monster_startup_consumes_it(self) -> None:
		use_block = extract_function_block(self.actor_source, "actor_use")
		self.assertIn("START_ON actors are pre-used before monster_start_go() runs", use_block)
		self.assertIn("if (self->monsterinfo.aiflags & AI_SPAWNED_ALIVE)", use_block)

		self.assertIn('"origin" "-1168 -1600 -216"', self.huba_source)
		self.assertIn('"spawnflags" "96"', self.huba_source)
		self.assertIn('"target" "t26"', self.huba_source)
		self.assertIn('"targetname" "t26"', self.huba_source)

	def test_defensive_follow_fire_keeps_escort_state_and_updates_reliably(self) -> None:
		self.assertIn("AI_ACTOR_DEFENSIVE_FIRE = bit_v<44>", self.header_source)

		begin_block = extract_function_block(self.ai_source, "Actor_BeginDefensiveFire")
		self.assertIn("AI_ACTOR_DEFENSIVE_FIRE | AI_ACTOR_FOLLOW", begin_block)
		self.assertIn("self->monsterinfo.run(self);", begin_block)

		run_block = extract_function_block(self.ai_source, "Actor_RunDefensiveFollow")
		self.assertIn("ai_checkattack(self, dist)", run_block)
		self.assertIn("ACTOR_DEFENSIVE_FIRE_TIMEOUT", run_block)
		self.assertIn("Actor_MoveFollowGoal(self, dist, self->enemy)", run_block)
		self.assertIn("Actor_FindFollowTarget(self);", run_block)

	def test_following_actor_can_yield_out_of_player_path_and_guard_their_rear(self) -> None:
		yield_block = extract_function_block(self.ai_source, "Actor_BuildYieldGoal")
		self.assertIn("ACTOR_YIELD_SIDE_DISTANCE", yield_block)
		self.assertIn("ACTOR_YIELD_BACKSTEP", yield_block)
		self.assertIn("gi.trace(self->s.origin, self->mins, self->maxs, candidate, self, MASK_MONSTERSOLID)", yield_block)

		move_block = extract_function_block(self.ai_source, "Actor_MoveFollowGoal")
		self.assertIn("Actor_BuildYieldGoal(self, escort, yield_goal)", move_block)
		self.assertIn("Actor_ShouldGuardRear(self, escort, threat)", move_block)
		self.assertIn("M_MoveToGoal(self, dist)", move_block)

	def test_kigrax_uses_a_bbox_consistent_viewheight_for_visibility_and_attack_traces(self) -> None:
		kigrax_block = extract_function_block(self.kigrax_source, "SP_monster_kigrax")
		self.assertIn("self->viewheight = 12;", kigrax_block)
		self.assertNotIn("self->viewheight = 90;", kigrax_block)
		self.assertIn("other->viewheight", self.ai_source)
		self.assertIn("self->enemy->viewheight", self.ai_source)

	def test_enemy_death_clears_temporary_actor_hold_before_generic_recovery(self) -> None:
		block = extract_function_block(self.ai_source, "ai_checkattack")
		self.assertIn("AI_ACTOR_SHOOT_ONCE | AI_ACTOR_TEMP_HOLD | AI_BRUTAL | AI_STAND_GROUND | AI_ACTOR_DEFENSIVE_FIRE", block)
		self.assertIn("scripted_pause_waiting", block)
		self.assertIn("Actor_ResumeScriptedPath(self)", block)

	def test_actor_weapon_model_uses_vwep_clears_on_corpse_and_restores_on_load(self) -> None:
		setup_block = extract_function_block(self.actor_source, "Actor_SetupRenderModel")
		self.assertIn("self->s.modelindex = MODELINDEX_PLAYER;", setup_block)
		self.assertIn("gi.configstring(CS_PLAYERSKINS + ACTOR_PLAYER_SKIN_SLOT, ACTOR_PLAYER_SKIN);", setup_block)
		self.assertIn("self->s.modelindex2 = MODELINDEX_PLAYER;", setup_block)
		self.assertIn("packed.vwep_index = vwep_index;", setup_block)
		self.assertIn("self->s.modelindex2 = 0;", setup_block)

		spawn_block = extract_function_block(self.actor_source, "SP_misc_actor")
		self.assertIn("Actor_SetupRenderModel(self, false);", spawn_block)
		self.assertIn("Actor_SetupRenderModel(self, true);", spawn_block)

		die_block = extract_function_block(self.actor_source, "DIE(actor_die)")
		self.assertGreaterEqual(die_block.count("Actor_ClearWeaponModel(self);"), 2)

		save_source = (REPO_ROOT / "src" / "g_save.cpp").read_text(encoding="utf-8")
		read_level_block = extract_function_block(save_source, "ReadLevelJson")
		self.assertIn("G_InitVwepModels();", read_level_block)
		self.assertIn("Actor_RestoreRenderModels();", read_level_block)

	def test_actor_friendly_fire_safety_and_burst_discipline(self) -> None:
		eval_block = extract_function_block(self.ai_source, "Actor_EvaluateShot")
		self.assertIn("Actor_IsFriendlyEntity(self->enemy)", eval_block)
		self.assertIn("gi.traceline(self->s.origin, start, self, shot_mask)", eval_block)
		self.assertIn("Actor_IsFriendlyEntity(muzzle_tr.ent)", eval_block)
		self.assertIn("Actor_IsFriendlyEntity(tr.ent)", eval_block)
		self.assertIn("Actor_IsFriendlyEntity(safe_tr.ent)", eval_block)
		self.assertIn("Actor_RayIntersectsBox", eval_block)
		self.assertIn("DEFAULT_BULLET_HSPREAD", eval_block)
		self.assertIn("BLOCKED_FRIENDLY", eval_block)

		clear_block = extract_function_block(self.ai_source, "Actor_HasClearShot")
		self.assertIn("Actor_EvaluateShot(self, start, target) == actor_shot_status_t::CLEAR", clear_block)

		monster_source = (REPO_ROOT / "src" / "g_monster.cpp").read_text(encoding="utf-8")
		monster_clear_block = extract_function_block(monster_source, "M_CheckClearShot")
		self.assertIn("Actor_IsFriendlyEntity(tr.ent)", monster_clear_block)
		self.assertIn("!is_good_guy && tr.ent && tr.ent->client", monster_clear_block)
		self.assertIn("gi.traceline(self->s.origin, start, self", monster_clear_block)

		check_base_block = extract_function_block(self.ai_source, "M_CheckAttack_Base")
		self.assertIn("!(self->monsterinfo.aiflags & AI_GOOD_GUY) && (tr.ent->svflags & SVF_PLAYER)", check_base_block)

		fire_block = extract_function_block(self.actor_source, "actor_fire")
		self.assertIn("!visible(self, self->enemy)", fire_block)
		self.assertIn("!Actor_TryFireMachineGun(self)", fire_block)
		self.assertIn("actor_run(self);", fire_block)

	def test_actor_navigation_avoids_run_thrashing_and_supports_obstacles_and_trails(self) -> None:
		run_block = extract_function_block(self.ai_source, "void ai_run(edict_t *self, float dist)")
		self.assertIn("Actor_RunFollow(self, dist);", run_block)

		follow_block = extract_function_block(self.ai_source, "Actor_FindFollowTarget")
		self.assertIn("bad_move_time > level.time", follow_block)
		self.assertIn("random_change_time > level.time", follow_block)

		move_follow_block = extract_function_block(self.ai_source, "Actor_MoveFollowGoal")
		self.assertIn("Actor_FindClearSteerYaw", move_follow_block)
		self.assertIn("Actor_ComputeFormationGoal", move_follow_block)
		self.assertNotIn("G_Spawn()", move_follow_block)

		blocked_block = extract_function_block(self.actor_source, "MONSTERINFO_BLOCKED(actor_blocked)")
		self.assertIn("Actor_BlockedCheckDoor(self, dist)", blocked_block)
		self.assertIn("Actor_BlockedCheckPlat(self, goal, dist)", blocked_block)
		self.assertIn("Actor_BlockedCheckJump(self, goal, dist)", blocked_block)

		spawn_block = extract_function_block(self.actor_source, "SP_misc_actor")
		self.assertIn("self->monsterinfo.blocked = actor_blocked;", spawn_block)
		self.assertIn("self->monsterinfo.dodge = actor_dodge;", spawn_block)
		self.assertIn("self->monsterinfo.can_jump = true;", spawn_block)

		move_source = (REPO_ROOT / "src" / "m_move.cpp").read_text(encoding="utf-8")
		path_block = extract_function_block(move_source, "M_MoveToPath")
		self.assertIn('"misc_actor"', path_block)
		goal_block = extract_function_block(move_source, "M_MoveToGoal")
		self.assertIn('"target_actor"', goal_block)

		self.assertIn("constexpr size_t TRAIL_LENGTH = 32;", self.trail_source)

	def test_actor_intelligence_detects_front_threats_and_guards_target_actor_picktarget(self) -> None:
		threat_block = extract_function_block(self.ai_source, "Actor_ScoreThreatTarget")
		self.assertNotIn("|| infront(escort, ent))", threat_block)
		self.assertIn("Actor_EvaluateShot(self, start, target)", threat_block)
		self.assertIn("BLOCKED_FRIENDLY", threat_block)

		begin_block = extract_function_block(self.ai_source, "Actor_BeginDefensiveFire")
		self.assertIn("self->monsterinfo.trail_time = level.time;", begin_block)

		defensive_block = extract_function_block(self.ai_source, "Actor_RunDefensiveFollow")
		self.assertIn("if (retval || self->monsterinfo.attack_state >= AS_MISSILE)", defensive_block)
		self.assertIn("ai_run_slide(self, dist);", defensive_block)

		touch_block = extract_function_block(self.actor_source, "target_actor_touch")
		self.assertIn("self->pathtarget ? G_PickTarget(self->pathtarget) : nullptr", touch_block)
		self.assertIn("self->target ? G_PickTarget(self->target) : nullptr", touch_block)

		pain_block = extract_function_block(self.actor_source, "actor_pain")
		self.assertIn("(other && other->client)", pain_block)

		dodge_block = extract_function_block(self.actor_source, "actor_dodge")
		self.assertIn("!Actor_IsFriendlyEntity(attacker)", dodge_block)

	def test_actor_tactics_state_priority_flanking_and_fireline_discipline(self) -> None:
		priority_block = extract_function_block(self.ai_source, "Actor_ShouldPrioritizeFollow")
		self.assertIn("ACTOR_FOLLOW_LEASH_DISTANCE", priority_block)
		self.assertIn("Actor_IsUrgentThreat(self, escort, threat)", priority_block)

		find_enemy_block = extract_function_block(self.ai_source, "Actor_FindEnemyTarget")
		self.assertIn("Actor_ShouldPrioritizeFollow(self, escort, best)", find_enemy_block)

		defensive_block = extract_function_block(self.ai_source, "Actor_RunDefensiveFollow")
		self.assertIn("Actor_ShouldPrioritizeFollow(self, escort, self->enemy)", defensive_block)
		self.assertIn("Actor_TrySwitchToClearThreat", defensive_block)
		self.assertIn("Actor_TryBackpedal(self, dist)", defensive_block)
		self.assertIn("Actor_ChooseFlankDirection", defensive_block)
		self.assertIn("Actor_IsInPlayerFireLine(self, escort)", defensive_block)

		flank_block = extract_function_block(self.ai_source, "Actor_ChooseFlankDirection")
		self.assertIn("Actor_StepProbeSafe", flank_block)
		self.assertIn("Actor_EvaluateShot(self, test_start, target)", flank_block)
		self.assertIn("Actor_IsInPlayerFireLine(self, escort)", flank_block)

		tactics_block = extract_function_block(self.ai_source, "Actor_RunCombatTactics")
		self.assertIn("Actor_TrySwitchToClearThreat", tactics_block)
		self.assertIn("Actor_TryBackpedal(self, dist)", tactics_block)
		self.assertIn("Actor_ChooseFlankDirection", tactics_block)
		self.assertIn("Actor_CheckFriendlyAhead", tactics_block)
		self.assertIn("BLOCKED_FRIENDLY", tactics_block)

		run_block = extract_function_block(self.ai_source, "void ai_run(edict_t *self, float dist)")
		self.assertIn("Actor_RunCombatTactics(self, dist, escort)", run_block)

		yield_block = extract_function_block(self.ai_source, "Actor_BuildYieldGoal")
		self.assertIn("Actor_IsInPlayerFireLine(self, escort)", yield_block)

		checkattack_block = extract_function_block(self.actor_source, "actor_checkattack")
		self.assertIn("Actor_EvaluateShot(self, start, target, &blocker)", checkattack_block)
		self.assertIn("Actor_ChooseFlankDirection(self, target, blocker)", checkattack_block)

	def test_actor_actively_attacks_nearby_enemies_and_chains_targets(self) -> None:
		find_target_block = extract_function_block(self.ai_source, "FindTarget")
		self.assertIn("Actor_IsCompanion(self) && Actor_FindEnemyTarget(self, ACTOR_PLAYER_PROTECT_RANGE)", find_target_block)
		self.assertIn("Actor_IsCompanion(self) && Actor_FindEnemyTarget(self, ACTOR_PATH_COMBAT_RANGE)", find_target_block)

		run_follow_block = extract_function_block(self.ai_source, "Actor_RunFollow")
		self.assertIn("Actor_IsCompanion(self) &&", run_follow_block)

		checkattack_block = extract_function_block(self.ai_source, "ai_checkattack")
		self.assertIn("Actor_FindEnemyTarget(self, (self->monsterinfo.aiflags & AI_ACTOR_PATH_IDLE)", checkattack_block)

		switch_block = extract_function_block(self.ai_source, "Actor_TrySwitchToClearThreat")
		self.assertIn("self->monsterinfo.strafe_check_time", switch_block)
		self.assertNotIn("self->monsterinfo.search_time", switch_block)

		find_enemy_block = extract_function_block(self.ai_source, "Actor_FindEnemyTarget")
		self.assertIn("Actor_AlertNearbyAllies(self, escort, best);", find_enemy_block)

		react_block = extract_function_block(self.ai_source, "Actor_ReactToDamage")
		self.assertIn("Actor_AlertNearbyAllies(self, escort, threat);", react_block)

		attack_done_block = extract_function_block(self.actor_source, "actor_attack_finished")
		self.assertIn("random_time(250_ms, 550_ms)", attack_done_block)

	def test_actor_avoids_getting_stuck_on_locked_doors_and_recovers_from_stalls(self) -> None:
		can_open_block = extract_function_block(self.ai_source, "Actor_CanOpenDoor")
		self.assertIn("FL_LOCKED", can_open_block)
		self.assertIn("door->targetname", can_open_block)
		self.assertIn("door->health", can_open_block)
		self.assertIn("door->message", can_open_block)
		self.assertIn("ACTOR_DOOR_FLAG_NOMONSTER", can_open_block)
		self.assertIn("ACTOR_DOOR_FLAG_TOGGLE", can_open_block)

		locked_block = extract_function_block(self.ai_source, "Actor_IsLockedDoor")
		self.assertIn("func_door_secret", locked_block)
		self.assertIn("!Actor_CanOpenDoor(ent)", locked_block)

		steer_block = extract_function_block(self.ai_source, "Actor_FindClearSteerYaw")
		self.assertIn("Actor_IsOpenableDoorBlocking(direct_tr)", steer_block)

		door_block = extract_function_block(self.actor_source, "Actor_BlockedCheckDoor")
		self.assertIn("Actor_IsLockedDoor(tr.ent)", door_block)
		self.assertIn("Actor_OnBlockedByLockedDoor(self, tr.ent)", door_block)
		self.assertIn("Actor_CanOpenDoor(tr.ent)", door_block)
		self.assertIn("if (door->moveinfo.state == STATE_UP)", door_block)
		self.assertIn("Actor_OnBlockedByLockedDoor(self, door)", door_block)

		follow_block = extract_function_block(self.ai_source, "Actor_FindFollowTarget")
		self.assertIn("Actor_SegmentHitsLockedDoor", follow_block)
		self.assertIn("duck_wait_time", follow_block)

		move_follow_block = extract_function_block(self.ai_source, "Actor_MoveFollowGoal")
		self.assertIn("duck_wait_time", move_follow_block)
		self.assertIn("Actor_UpdateProgressAndRecover(self, self->goalentity);", move_follow_block)

		threat_block = extract_function_block(self.ai_source, "Actor_ScoreThreatTarget")
		self.assertIn("Actor_SegmentHitsLockedDoor(self, ent->s.origin)", threat_block)
		self.assertIn("Actor_CountAlliesTargeting(ent, self)", threat_block)

		run_block = extract_function_block(self.ai_source, "void ai_run(edict_t *self, float dist)")
		self.assertIn("Actor_UpdateProgressAndRecover(self, self->enemy);", run_block)

	def test_actor_ladder_traversal_is_smooth_bidirectional_and_safe(self) -> None:
		header_source = (REPO_ROOT / "src" / "g_local.h").read_text(encoding="utf-8")
		self.assertIn("AI_ACTOR_CLIMBING = bit_v<45>", header_source)
		self.assertIn("bool Actor_IsOnLadder(const edict_t *self);", header_source)
		self.assertIn("void Actor_CancelLadder(edict_t *self);", header_source)
		self.assertIn("bool Actor_TryStartLadder(edict_t *self, edict_t *goal, float dist);", header_source)
		self.assertIn("bool Actor_FindNearbyLadderEntry(edict_t *self, const vec3_t &goal_pos, vec3_t &out_entry);", header_source)

		self.assertIn("MMOVE_T(actor_move_ladder)", self.actor_source)

		ladder_ai = extract_function_block(self.actor_source, "static void ai_actor_ladder")
		self.assertIn("self->flags |= FL_FLY;", ladder_ai)
		self.assertIn("Actor_FindLadderTopExit", ladder_ai)
		self.assertIn("Actor_FindLadderBottomStepOff", ladder_ai)
		self.assertIn("Actor_EmitLadderStepSound", ladder_ai)
		self.assertIn("Actor_IsFriendlyEntity", ladder_ai)
		self.assertIn("AI_HOLD_FRAME", ladder_ai)

		sound_block = extract_function_block(self.actor_source, "Actor_EmitLadderStepSound")
		self.assertIn("EV_LADDER_STEP", sound_block)

		top_exit_block = extract_function_block(self.actor_source, "Actor_FindLadderTopExit")
		self.assertIn("floor_tr.contents & CONTENTS_LADDER", top_exit_block)

		probe_up = extract_function_block(self.actor_source, "Actor_ProbeLadderUp")
		self.assertIn("Actor_ProbeLadderBrush", probe_up)
		self.assertIn("Actor_VerifyLadderVerticalSpan", probe_up)

		probe_down = extract_function_block(self.actor_source, "Actor_ProbeLadderDown")
		self.assertIn("CONTENTS_LADDER", probe_down)
		self.assertIn("Actor_VerifyLadderVerticalSpan", probe_down)

		nearby_block = extract_function_block(self.actor_source, "Actor_FindNearbyLadderEntry")
		self.assertIn("CONTENTS_LADDER", nearby_block)
		self.assertIn("self->absmin[2] - 28.0f", nearby_block)

		blocked_block = extract_function_block(self.actor_source, "MONSTERINFO_BLOCKED(actor_blocked)")
		ladder_idx = blocked_block.index("Actor_TryStartLadder(self, goal, dist)")
		jump_idx = blocked_block.index("Actor_BlockedCheckJump(self, goal, dist)")
		self.assertLess(ladder_idx, jump_idx)

		die_block = extract_function_block(self.actor_source, "DIE(actor_die)")
		self.assertIn("Actor_CancelLadder(self);", die_block)

		cancel_block = extract_function_block(self.actor_source, "void Actor_CancelLadder")
		self.assertIn("self->flags &= ~FL_FLY;", cancel_block)
		self.assertIn("AI_ACTOR_CLIMBING", cancel_block)

		pain_block = extract_function_block(self.actor_source, "PAIN(actor_pain)")
		self.assertIn("Actor_IsOnLadder(self)", pain_block)

		dodge_block = extract_function_block(self.actor_source, "MONSTERINFO_DODGE(actor_dodge)")
		self.assertIn("Actor_IsOnLadder(self)", dodge_block)

		sidestep_block = extract_function_block(self.actor_source, "MONSTERINFO_SIDESTEP(actor_sidestep)")
		self.assertIn("Actor_IsOnLadder(self)", sidestep_block)

		restore_block = extract_function_block(self.actor_source, "Actor_RestoreRenderModels")
		self.assertIn("AI_ACTOR_CLIMBING", restore_block)
		self.assertIn("FL_FLY", restore_block)

		steer_block = extract_function_block(self.ai_source, "Actor_FindClearSteerYaw")
		self.assertIn("CONTENTS_LADDER", steer_block)

		select_goal_block = extract_function_block(self.ai_source, "Actor_SelectFollowGoal")
		self.assertIn("Actor_PickEscortBreadcrumb(self, escort)", select_goal_block)

		move_follow_block = extract_function_block(self.ai_source, "Actor_MoveFollowGoal")
		self.assertIn("Actor_TryStartLadder", move_follow_block)
		self.assertIn("Actor_FindNearbyLadderEntry", move_follow_block)

		walk_block = extract_function_block(self.ai_source, "void ai_walk(edict_t *self, float dist)")
		self.assertIn("Actor_IsOnLadder(self)", walk_block)
		self.assertIn("Actor_TryStartLadder", walk_block)
		self.assertIn("Actor_FindNearbyLadderEntry", walk_block)

		run_block = extract_function_block(self.ai_source, "void ai_run(edict_t *self, float dist)")
		self.assertIn("Actor_TryStartLadder", run_block)
		self.assertIn("Actor_FindNearbyLadderEntry", run_block)

		trail_block = extract_function_block(self.trail_source, "PlayerTrail_Add")
		self.assertIn("PMF_ON_LADDER", trail_block)


if __name__ == "__main__":
	unittest.main()
