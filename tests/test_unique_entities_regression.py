import re
from pathlib import Path
import unittest


REPO_ROOT = Path(__file__).resolve().parent.parent
SRC = REPO_ROOT / "src"
MAPS_OBL = SRC / "maps" / "obl"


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


class UniqueEntitiesRegressionTest(unittest.TestCase):
	@classmethod
	def setUpClass(cls) -> None:
		cls.camera_src = (SRC / "g_camera.cpp").read_text(encoding="utf-8")
		cls.client_src = (SRC / "p_client.cpp").read_text(encoding="utf-8")
		cls.misc_src = (SRC / "g_misc.cpp").read_text(encoding="utf-8")
		cls.utils_src = (SRC / "g_utils.cpp").read_text(encoding="utf-8")
		cls.local_h = (SRC / "g_local.h").read_text(encoding="utf-8")
		cls.rtrain_src = (SRC / "g_rtrain.cpp").read_text(encoding="utf-8")
		cls.func_src = (SRC / "g_func.cpp").read_text(encoding="utf-8")
		cls.spawn_src = (SRC / "g_spawn.cpp").read_text(encoding="utf-8")
		cls.target_src = (SRC / "g_target.cpp").read_text(encoding="utf-8")
		cls.weapon_src = (SRC / "g_weapon.cpp").read_text(encoding="utf-8")
		cls.actor_src = (SRC / "m_actor.cpp").read_text(encoding="utf-8")
		cls.monster_src = (SRC / "g_monster.cpp").read_text(encoding="utf-8")
		cls.ai_src = (SRC / "g_ai.cpp").read_text(encoding="utf-8")

	def test_camera_wait_minus_one_orphan_cleanup_and_first_frame_aim(self) -> None:
		think = extract_function_block(self.camera_src, "THINK(Camera_Think)")
		self.assertIn("self->wait == CAMERA_PATH_STOPPED && level.time > self->timestamp && !Camera_HasAttachedClients(self)", think)
		self.assertIn("if (self->wait == CAMERA_PATH_STOPPED)", think)
		self.assertIn("self->groundentity = nullptr;", think)
		self.assertIn("if (!self->inuse || self->count == 0)", think)

		activate = extract_function_block(self.camera_src, "Camera_Activate")
		self.assertIn("Camera_UpdateAim(self, self->enemy->velocity * 0.1f);", activate)

		sp_cam = extract_function_block(self.camera_src, "SP_misc_camera")
		self.assertIn("Camera_NormalizeWait(self->wait)", sp_cam)

	def test_camera_path_fires_pathtarget_and_guards_reentrancy_and_freed_nodes(self) -> None:
		move_step = extract_function_block(self.camera_src, "Camera_MoveStep")
		self.assertIn("!self->movetarget->inuse", move_step)
		self.assertIn("self->groundentity = nullptr;", move_step)
		self.assertIn("max(self->delay, 0.0f)", move_step)
		self.assertIn("if (current && current->inuse && current->pathtarget)", move_step)
		self.assertIn("current->target = current->pathtarget;", move_step)
		self.assertIn("G_UseTargets(current, self);", move_step)
		self.assertIn("if (current->inuse)", move_step)

		run_steps = extract_function_block(self.camera_src, "Camera_RunReadySteps")
		self.assertIn("self->inuse &&", run_steps)
		self.assertIn("self->count != 0 &&", run_steps)
		self.assertIn("if (!self->inuse || self->count == 0)", run_steps)

		target_think = extract_function_block(self.camera_src, "THINK(Camera_TargetThink)")
		self.assertIn("!self->movetarget || !self->movetarget->inuse", target_think)
		self.assertIn("if (!self->inuse || self->count == 0)", target_think)

		# Verify barrack1.map actually uses pathtarget on the cutting-laser path_corner t16.
		barrack1 = (MAPS_OBL / "barrack1.map").read_text(encoding="utf-8", errors="ignore")
		self.assertIn('"targetname" "t16"', barrack1)
		self.assertIn('"pathtarget" "l"', barrack1)

	def test_trigger_misc_camera_enable_deatomizer_and_active_retarget(self) -> None:
		self.assertIn("USE(TriggerCamera_Enable)", self.camera_src)
		enable = extract_function_block(self.camera_src, "USE(TriggerCamera_Enable)")
		self.assertIn("self->solid = SOLID_TRIGGER;", enable)
		self.assertIn("self->use = TriggerCamera_Use;", enable)

		sp_trig = extract_function_block(self.camera_src, "SP_trigger_misc_camera")
		self.assertIn("self->use = TriggerCamera_Enable;", sp_trig)
		self.assertNotIn("self->use = trigger_enable;", sp_trig)

		fire = extract_function_block(self.camera_src, "TriggerCamera_Fire")
		self.assertIn("Camera_IsCameraClass(camera)", fire)
		self.assertIn("Camera_NormalizeWait(self->wait)", fire)
		self.assertIn("camera->enemy = G_PickTarget(camera->target);", fire)
		self.assertIn("Camera_UpdateAim(camera, camera->enemy->velocity * 0.1f);", fire)
		self.assertIn("Camera_AttachEligibleClients(camera);", fire)
		self.assertIn("camera->nextthink = level.time + FRAME_TIME_S;", fire)

		is_cam = extract_function_block(self.camera_src, "Camera_IsCameraClass")
		self.assertIn('"misc_camera"', is_cam)
		self.assertIn('"misc_deatomizer_control"', is_cam)

	def test_remote_view_spectator_rtdu_free_and_loadgame_safety(self) -> None:
		teardown = extract_function_block(self.camera_src, "DummyBody_Teardown")
		self.assertIn("if (!player->client->resp.spectator && !level.intermissiontime)", teardown)

		rv_end = extract_function_block(self.camera_src, "RemoteView_End")
		self.assertIn("ent->client->remote_view_entity == ent->client->rtdu_turret", rv_end)
		self.assertIn("ent->client->rtdu_turret->timestamp = 0_ms;", rv_end)

		client_begin = extract_function_block(self.client_src, "void ClientBegin")
		self.assertIn("ent->client->remote_view_active ? ent->client->v_angle : ent->client->ps.viewangles", client_begin)

		free_edict = extract_function_block(self.utils_src, "THINK(G_FreeEdict)")
		self.assertIn('"misc_camera"', free_edict)
		self.assertIn('"misc_deatomizer_control"', free_edict)
		self.assertIn("RemoteView_DetachController(player, ed);", free_edict)

	def test_screenfader_cleanup_color_normalization_and_target_safety(self) -> None:
		self.assertIn("void G_ScreenFade_Remove(edict_t *ent);", self.local_h)
		free_edict = extract_function_block(self.utils_src, "THINK(G_FreeEdict)")
		self.assertIn('"misc_screenfader"', free_edict)
		self.assertIn("G_ScreenFade_Remove(ed);", free_edict)

		parse_color = extract_function_block(self.misc_src, "ScreenFader_ParseColor")
		self.assertIn("std::isfinite", parse_color)
		self.assertIn("r > 1.0f || g > 1.0f || b > 1.0f", parse_color)
		self.assertIn("/= 255.0f;", parse_color)

		finish = extract_function_block(self.misc_src, "ScreenFader_Finish")
		self.assertIn("self->activator && self->activator->inuse", finish)
		self.assertIn("saved_delay = self->delay;", finish)
		self.assertIn("self->delay = 0.0f;", finish)
		self.assertIn("if (self->inuse)", finish)

		use_fn = extract_function_block(self.misc_src, "USE(misc_screenfader_use)")
		self.assertIn("ScreenFader_RemoveActive(self);", use_fn)

		add_blend = extract_function_block(self.misc_src, "void G_ScreenFade_AddBlend")
		self.assertIn('"misc_screenfader"', add_blend)

		sp_fader = extract_function_block(self.misc_src, "SP_misc_screenfader")
		self.assertIn("start_from_message", sp_fader)
		self.assertIn("self->message = nullptr;", sp_fader)
		self.assertIn("self->delay <= 0.0f && self->wait <= 0.0f", sp_fader)
		self.assertIn("self->nextthink = level.time + FRAME_TIME_S;", sp_fader)

		# Verify harvester2.map uses 0..255 screenfader RGB values.
		harvester2 = (MAPS_OBL / "harvester2.map").read_text(encoding="utf-8", errors="ignore")
		self.assertIn('"255 0 0 1"', harvester2)

	def test_rotate_train_self_loop_inplace_rotation_sync_wrap_and_stop_safety(self) -> None:
		wrap = extract_function_block(self.rtrain_src, "RotateTrain_WrapAngle")
		self.assertIn("fmodf(angle, 360.0f)", wrap)
		self.assertNotIn("static_cast<int>(angle)", wrap)

		move_done = extract_function_block(self.rtrain_src, "THINK(RotateTrain_MoveDone)")
		self.assertIn("self->s.angles = self->moveinfo.end_angles;", move_done)
		self.assertIn("if (self->moveinfo.endfunc)", move_done)

		move_final = extract_function_block(self.rtrain_src, "THINK(RotateTrain_MoveFinal)")
		self.assertIn("has_angle_delta", move_final)
		self.assertIn("self->moveinfo.remaining_distance <= 0.0f && !has_angle_delta", move_final)

		move_begin = extract_function_block(self.rtrain_src, "THINK(RotateTrain_MoveBegin)")
		self.assertIn("if (self->moveinfo.remaining_distance > 0.0f)", move_begin)
		self.assertIn("self->duration > 0.0f", move_begin)
		self.assertIn("angle_delta.length() / speed", move_begin)

		move_calc = extract_function_block(self.rtrain_src, "RotateTrain_MoveCalc")
		self.assertIn("self->duration > 0.0f && self->moveinfo.remaining_distance > 0.0f", move_calc)
		self.assertIn("bool resuming = false", move_calc)

		train_next = extract_function_block(self.rtrain_src, "THINK(rotate_train_next)")
		self.assertIn("if (ent == self->target_ent)", train_next)
		self.assertIn("RotateTrain_Stop(self, true);", train_next)

		train_wait = extract_function_block(self.rtrain_src, "MOVEINFO_ENDFUNC(rotate_train_wait)")
		self.assertIn("self->target_ent && self->target_ent->inuse && self->target_ent->pathtarget", train_wait)
		self.assertIn("self->target_ent = nullptr;", train_wait)
		self.assertIn("RotateTrain_Stop(self, true);", train_wait)

		train_use = extract_function_block(self.rtrain_src, "USE(rotate_train_use)")
		self.assertIn("RotateTrain_Stop(self, true);", train_use)
		self.assertIn("self->target_ent && self->target_ent->inuse", train_use)

		train_resume = extract_function_block(self.rtrain_src, "rotate_train_resume")
		self.assertIn("!self->target_ent || !self->target_ent->inuse", train_resume)
		self.assertIn("self->s.sound = self->moveinfo.sound_middle;", train_resume)
		self.assertIn("rotate_train_wait, true);", train_resume)

		# Verify w5.map has the self-targeting path_corner t259 -> t259 that previously stack-overflowed.
		w5 = (MAPS_OBL / "w5.map").read_text(encoding="utf-8", errors="ignore")
		self.assertIn('"targetname" "t259"', w5)
		self.assertIn('"target" "t259"', w5)

	def test_func_rotating_duration_speed_sync_sound_and_stale_think_cleanup(self) -> None:
		sp_rot = extract_function_block(self.func_src, "SP_func_rotating")
		self.assertIn("ent->moveinfo.speed = ent->duration > 0.f ? dist / ent->duration : fabsf(ent->speed);", sp_rot)
		self.assertIn("ent->speed = ent->moveinfo.speed;", sp_rot)
		self.assertIn("!st.was_key_specified(\"accel\") || ent->accel <= 0.f", sp_rot)
		self.assertIn("!st.was_key_specified(\"decel\") || ent->decel <= 0.f", sp_rot)

		decel = extract_function_block(self.func_src, "THINK(rotating_decel)")
		self.assertIn("self->think = nullptr;", decel)
		self.assertIn("self->nextthink = 0_ms;", decel)

		rot_done = extract_function_block(self.func_src, "MOVEINFO_ENDFUNC(rotating_done)")
		self.assertIn("self->s.sound = 0;", rot_done)
		self.assertIn("self->s.angles = self->moveinfo.end_angles;", rot_done)

		rot_use = extract_function_block(self.func_src, "USE(rotating_use)")
		self.assertGreaterEqual(rot_use.count("self->s.sound = self->moveinfo.sound_middle;"), 2)
		self.assertGreaterEqual(rot_use.count("self->think = nullptr;"), 2)
		self.assertGreaterEqual(rot_use.count("self->nextthink = 0_ms;"), 2)

	def test_targets_spawn_fields_explosive_and_map_ordnance_safety(self) -> None:
		self.assertIn("FIELD_AUTO(dmg_radius),", self.spawn_src)
		self.assertIn("FIELD_AUTO(radius_dmg),", self.spawn_src)

		spawner = extract_function_block(self.target_src, "USE(use_target_spawner)")
		self.assertIn("if (!ent->inuse)", spawner)

		railgun = extract_function_block(self.target_src, "SP_target_railgun")
		self.assertIn("if (self->dmg <= 0)", railgun)

		rocket = extract_function_block(self.target_src, "SP_target_rocket")
		self.assertIn("if (self->dmg <= 0)", rocket)
		self.assertIn("if (self->speed <= 0.0f)", rocket)
		self.assertIn("if (self->dmg_radius > 0.0f)", rocket)
		self.assertIn("self->delay = 120.0f;", rocket)
		self.assertIn("if (self->count <= 0)", rocket)

		explosive = extract_function_block(self.misc_src, "SP_func_explosive")
		self.assertIn("if (self->dmg < 0)", explosive)
		self.assertIn("if (self->count <= 0)", explosive)
		self.assertIn("if (self->wait <= 0.0f)", explosive)

		sp_detpack = extract_function_block(self.weapon_src, "SP_detpack")
		self.assertNotIn("G_FreeEdict(self);", sp_detpack)
		self.assertIn("self->owner = nullptr;", sp_detpack)
		self.assertIn("self->touch = detpack_touch;", sp_detpack)
		self.assertIn("gi.linkentity(self);", sp_detpack)

		sp_mine = extract_function_block(self.weapon_src, "SP_mine")
		self.assertNotIn("G_FreeEdict(self);", sp_mine)
		self.assertNotIn("fire_proximity_mine(", sp_mine)
		self.assertIn("self->owner = nullptr;", sp_mine)
		self.assertIn("self->touch = proximity_mine_touch;", sp_mine)
		self.assertIn("gi.linkentity(self);", sp_mine)

	def test_misc_actor_and_target_actor_trigger_spawn_death_and_safety_guards(self) -> None:
		sp_actor = extract_function_block(self.actor_src, "SP_misc_actor")
		trig_idx = sp_actor.find("if (!self->spawnflags.has(SPAWNFLAG_MONSTER_TRIGGER_SPAWN))")
		use_idx = sp_actor.rfind("self->use = actor_use;")
		self.assertNotEqual(-1, trig_idx)
		self.assertLess(trig_idx, use_idx)

		actor_use = extract_function_block(self.actor_src, "USE(actor_use)")
		self.assertIn("if (!self || !self->inuse || self->health <= 0 || self->deadflag)", actor_use)
		self.assertIn("Actor_CancelLadder(self);", actor_use)
		self.assertGreaterEqual(actor_use.count("if (self->monsterinfo.aiflags & AI_SPAWNED_ALIVE)"), 2)

		start_go = extract_function_block(self.monster_src, "void monster_start_go")
		self.assertIn("self->spawnflags.has(32_spawnflag)", start_go)
		self.assertIn("AI_ACTOR_PATH_IDLE | AI_ACTOR_FOLLOW | AI_ACTOR_DEFENSIVE_FIRE", start_go)

		touch = extract_function_block(self.actor_src, "TOUCH(target_actor_touch)")
		self.assertIn("if (!other || !other->inuse || other->health <= 0 || other->deadflag)", touch)
		self.assertIn("other->enemy == other || !other->enemy->inuse", touch)
		self.assertIn("savemessage = self->message;", touch)
		self.assertIn("self->message = nullptr;", touch)
		self.assertIn("if (!self->inuse || !other->inuse || other->health <= 0 || other->deadflag)", touch)
		self.assertIn("other->monsterinfo.stand", touch)

		sp_ta = extract_function_block(self.actor_src, "SP_target_actor")
		self.assertIn("if (self->speed <= 0.0f)", sp_ta)

		door_check = extract_function_block(self.actor_src, "Actor_BlockedCheckDoor")
		self.assertIn("if (!door || !door->inuse)", door_check)
		self.assertIn("if (!self->inuse || !door->inuse)", door_check)

		plat_check = extract_function_block(self.actor_src, "Actor_BlockedCheckPlat")
		self.assertIn("if (plat && plat->inuse && plat->use)", plat_check)

		sanitize = extract_function_block(self.ai_src, "Actor_SanitizeEnemy")
		self.assertIn("Actor_IsFriendlyEntity(self->enemy)", sanitize)


if __name__ == "__main__":
	unittest.main()
