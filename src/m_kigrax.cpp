// Copyright (c) ZeniMax Media Inc.
// Licensed under the GNU General Public License 2.0.

#include "g_local.h"
#include "m_flash.h"

namespace
{
	enum
	{
		KIGRAX_FRAME_STAND_FIRST = 0,
		KIGRAX_FRAME_STAND_LAST = 27,
		KIGRAX_FRAME_SCAN_FIRST = 28,
		KIGRAX_FRAME_SCAN_LAST = 48,
		KIGRAX_FRAME_SETTLE_FIRST = 49,
		KIGRAX_FRAME_SETTLE_LAST = 60,
		KIGRAX_FRAME_WALK1_FIRST = 61,
		KIGRAX_FRAME_WALK1_LAST = 82,
		KIGRAX_FRAME_WALK2_FIRST = 83,
		KIGRAX_FRAME_WALK2_LAST = 104,
		KIGRAX_FRAME_SIGHT_FIRST = 105,
		KIGRAX_FRAME_SIGHT_LAST = 121,
		KIGRAX_FRAME_RUN_FIRST = 122,
		KIGRAX_FRAME_RUN_LAST = 138,
		KIGRAX_FRAME_PAIN_FIRST = 139,
		KIGRAX_FRAME_PAIN_LAST = 149,
		KIGRAX_FRAME_DEATH_FIRST = 150,
		KIGRAX_FRAME_DEATH_LAST = 168,
		KIGRAX_FRAME_MELEE1_FIRST = 169,
		KIGRAX_FRAME_MELEE1_LAST = 183,
		KIGRAX_FRAME_MELEE2_FIRST = 184,
		KIGRAX_FRAME_MELEE2_LAST = 194,
		KIGRAX_FRAME_ATTACK_FIRST = 195,
		KIGRAX_FRAME_ATTACK_LAST = 204
	};

	constexpr float MODEL_SCALE = 1.0f;
	constexpr std::initializer_list<gib_def_t> kigrax_debris = {
		{ "models/monsters/kigrax/gibs/lclaw.md2", GIB_METALLIC },
		{ "models/monsters/kigrax/gibs/rclaw.md2", GIB_METALLIC },
		{ "models/monsters/kigrax/gibs/lshell.md2", GIB_METALLIC | GIB_UPRIGHT },
		{ "models/monsters/kigrax/gibs/rshell.md2", GIB_METALLIC | GIB_UPRIGHT }
	};
	constexpr std::initializer_list<gib_def_t> kigrax_gibs = {
		{ 2, "models/objects/gibs/sm_meat/tris.md2" },
		{ "models/monsters/kigrax/gibs/core.md2" },
		{ "models/monsters/kigrax/gibs/head.md2", GIB_HEAD }
	};

	constexpr float KIGRAX_STAND_SELECT_CHANCE = 0.3f;
	constexpr float KIGRAX_SEARCH_SOUND_CHANCE = 0.5f;
	constexpr float KIGRAX_MELEE_SKIP_CHANCE = 0.1f;
	constexpr float KIGRAX_MELEE_PRIMARY_CHANCE = 0.7f;
	constexpr gtime_t KIGRAX_PAIN_COOLDOWN = 3_sec;
	constexpr int KIGRAX_YAW_SPEED = 20;
	constexpr int KIGRAX_MELEE_KICK = 100;
	constexpr int KIGRAX_PLASMA_DAMAGE = 10;
	constexpr int KIGRAX_PLASMA_SPEED = 1000;
	constexpr monster_muzzleflash_id_t KIGRAX_PLASMA_FLASH = MZ2_KIGRAX_PLASMA;

	cached_soundindex sound_pain;
	cached_soundindex sound_death;
	cached_soundindex sound_sight;
	cached_soundindex sound_search1;
	cached_soundindex sound_search2;
	cached_soundindex sound_attack;
	cached_soundindex sound_idle;
	cached_soundindex sound_plasma_fire;
}

static void kigrax_dead(edict_t *self);
static void kigrax_dying_check(edict_t *self);
static void kigrax_explode(edict_t *self);
static void kigrax_strike1(edict_t *self);
static void kigrax_strike2(edict_t *self);
static void kigrax_fire_plasma(edict_t *self);
static void kigrax_set_fly_parameters(edict_t *self, bool melee);
static void kigrax_ai_stand(edict_t *self, float dist);
void kigrax_touch(edict_t *ent, edict_t *other, const trace_t &tr, bool other_touching_self);
void kigrax_stand(edict_t *self);
void kigrax_idle(edict_t *self);
void kigrax_run(edict_t *self);
void kigrax_melee(edict_t *self);
bool kigrax_checkattack(edict_t *self);

mframe_t kigrax_frames_stand[] = {
	{ kigrax_ai_stand },
	{ kigrax_ai_stand },
	{ kigrax_ai_stand },
	{ kigrax_ai_stand },
	{ kigrax_ai_stand },
	{ kigrax_ai_stand },
	{ kigrax_ai_stand },
	{ kigrax_ai_stand },
	{ kigrax_ai_stand },
	{ kigrax_ai_stand },
	{ kigrax_ai_stand },
	{ kigrax_ai_stand },
	{ kigrax_ai_stand },
	{ kigrax_ai_stand },
	{ kigrax_ai_stand },
	{ kigrax_ai_stand },
	{ kigrax_ai_stand },
	{ kigrax_ai_stand },
	{ kigrax_ai_stand },
	{ kigrax_ai_stand },
	{ kigrax_ai_stand },
	{ kigrax_ai_stand },
	{ kigrax_ai_stand },
	{ kigrax_ai_stand },
	{ kigrax_ai_stand },
	{ kigrax_ai_stand },
	{ kigrax_ai_stand },
	{ kigrax_ai_stand }
};
MMOVE_T(kigrax_move_stand) = { KIGRAX_FRAME_STAND_FIRST, KIGRAX_FRAME_STAND_LAST, kigrax_frames_stand, nullptr };

mframe_t kigrax_frames_scan[] = {
	{ ai_stand },
	{ ai_stand },
	{ ai_stand },
	{ ai_stand },
	{ ai_stand },
	{ ai_stand },
	{ ai_stand },
	{ ai_stand },
	{ ai_stand },
	{ ai_stand },
	{ ai_stand },
	{ ai_stand },
	{ ai_stand },
	{ ai_stand },
	{ ai_stand },
	{ ai_stand },
	{ ai_stand },
	{ ai_stand },
	{ ai_stand },
	{ ai_stand },
	{ ai_stand }
};
MMOVE_T(kigrax_move_scan) = { KIGRAX_FRAME_SCAN_FIRST, KIGRAX_FRAME_SCAN_LAST, kigrax_frames_scan, kigrax_stand };

mframe_t kigrax_frames_settle[] = {
	{ ai_stand },
	{ ai_stand },
	{ ai_stand },
	{ ai_stand },
	{ ai_stand },
	{ ai_stand },
	{ ai_stand },
	{ ai_stand },
	{ ai_stand },
	{ ai_stand },
	{ ai_stand },
	{ ai_stand }
};
MMOVE_T(kigrax_move_settle) = { KIGRAX_FRAME_SETTLE_FIRST, KIGRAX_FRAME_SETTLE_LAST, kigrax_frames_settle, kigrax_stand };

mframe_t kigrax_frames_walk1[] = {
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 }
};
MMOVE_T(kigrax_move_walk1) = { KIGRAX_FRAME_WALK1_FIRST, KIGRAX_FRAME_WALK1_LAST, kigrax_frames_walk1, nullptr };

mframe_t kigrax_frames_walk2[] = {
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 },
	{ ai_walk, 4 }
};
MMOVE_T(kigrax_move_walk2) = { KIGRAX_FRAME_WALK2_FIRST, KIGRAX_FRAME_WALK2_LAST, kigrax_frames_walk2, nullptr };

mframe_t kigrax_frames_sight[] = {
	{ ai_run, 10 },
	{ ai_run, 10 },
	{ ai_run, 10 },
	{ ai_run, 10 },
	{ ai_run, 10 },
	{ ai_run, 10 },
	{ ai_run, 10 },
	{ ai_run, 10 },
	{ ai_run, 10 },
	{ ai_run, 10 },
	{ ai_run, 10 },
	{ ai_run, 10 },
	{ ai_run, 10 },
	{ ai_run, 10 },
	{ ai_run, 10 },
	{ ai_run, 10 },
	{ ai_run, 10 }
};
MMOVE_T(kigrax_move_sight) = { KIGRAX_FRAME_SIGHT_FIRST, KIGRAX_FRAME_SIGHT_LAST, kigrax_frames_sight, kigrax_run };

mframe_t kigrax_frames_run[] = {
	{ ai_run, 15 },
	{ ai_run, 15 },
	{ ai_run, 15 },
	{ ai_run, 15 },
	{ ai_run, 15 },
	{ ai_run, 15 },
	{ ai_run, 15 },
	{ ai_run, 15 },
	{ ai_run, 15 },
	{ ai_run, 15 },
	{ ai_run, 15 },
	{ ai_run, 15 },
	{ ai_run, 15 },
	{ ai_run, 15 },
	{ ai_run, 15 },
	{ ai_run, 15 },
	{ ai_run, 15 }
};
MMOVE_T(kigrax_move_run) = { KIGRAX_FRAME_RUN_FIRST, KIGRAX_FRAME_RUN_LAST, kigrax_frames_run, nullptr };

mframe_t kigrax_frames_pain[] = {
	{ ai_move },
	{ ai_move },
	{ ai_move },
	{ ai_move },
	{ ai_move },
	{ ai_move },
	{ ai_move },
	{ ai_move },
	{ ai_move },
	{ ai_move },
	{ ai_move }
};
MMOVE_T(kigrax_move_pain) = { KIGRAX_FRAME_PAIN_FIRST, KIGRAX_FRAME_PAIN_LAST, kigrax_frames_pain, kigrax_run };

mframe_t kigrax_frames_death[] = {
	{ nullptr },
	{ nullptr },
	{ nullptr },
	{ nullptr },
	{ nullptr },
	{ nullptr },
	{ nullptr },
	{ nullptr },
	{ nullptr },
	{ nullptr },
	{ nullptr },
	{ nullptr },
	{ nullptr },
	{ nullptr, 0, kigrax_dead },
	{ nullptr, 0, kigrax_dying_check },
	{ nullptr, 0, kigrax_dying_check },
	{ nullptr, 0, kigrax_dying_check },
	{ nullptr, 0, kigrax_dying_check },
	{ nullptr, 0, kigrax_dying_check }
};
MMOVE_T(kigrax_move_death) = { KIGRAX_FRAME_DEATH_FIRST, KIGRAX_FRAME_DEATH_LAST, kigrax_frames_death, kigrax_explode };

mframe_t kigrax_frames_melee1[] = {
	{ ai_charge, 8 },
	{ ai_charge, 8 },
	{ ai_charge, 8 },
	{ ai_charge, 8 },
	{ ai_charge, 8 },
	{ ai_charge, 8 },
	{ ai_charge, 10 },
	{ ai_charge, 10, kigrax_strike1 },
	{ ai_charge, 8 },
	{ ai_charge, 8 },
	{ ai_charge, 10 },
	{ ai_charge, 10, kigrax_strike1 },
	{ ai_charge, 8 },
	{ ai_charge, 8 },
	{ ai_charge, 8 }
};
MMOVE_T(kigrax_move_melee1) = { KIGRAX_FRAME_MELEE1_FIRST, KIGRAX_FRAME_MELEE1_LAST, kigrax_frames_melee1, kigrax_melee };

mframe_t kigrax_frames_melee2[] = {
	{ ai_charge, 8 },
	{ ai_charge, 8 },
	{ ai_charge, 6 },
	{ ai_charge, 6 },
	{ ai_charge, 8 },
	{ ai_charge, 12 },
	{ ai_charge, 12, kigrax_strike2 },
	{ ai_charge, 8 },
	{ ai_charge, 8 },
	{ ai_charge, 8 },
	{ ai_charge, 8 }
};
MMOVE_T(kigrax_move_melee2) = { KIGRAX_FRAME_MELEE2_FIRST, KIGRAX_FRAME_MELEE2_LAST, kigrax_frames_melee2, kigrax_melee };

mframe_t kigrax_frames_attack[] = {
	{ ai_charge },
	{ ai_charge },
	{ ai_charge },
	{ ai_charge, 0, kigrax_fire_plasma },
	{ ai_charge },
	{ ai_charge },
	{ ai_charge },
	{ ai_charge },
	{ ai_charge },
	{ ai_charge }
};
MMOVE_T(kigrax_move_attack) = { KIGRAX_FRAME_ATTACK_FIRST, KIGRAX_FRAME_ATTACK_LAST, kigrax_frames_attack, kigrax_run };

static void kigrax_set_fly_parameters(edict_t *self, bool melee)
{
	if (melee)
	{
		self->monsterinfo.fly_pinned = false;
		self->monsterinfo.fly_thrusters = true;
		self->monsterinfo.fly_position_time = 0_sec;
		self->monsterinfo.fly_acceleration = 20.0f;
		self->monsterinfo.fly_speed = 210.0f;
		self->monsterinfo.fly_min_distance = 0.0f;
		self->monsterinfo.fly_max_distance = 16.0f;
	}
	else
	{
		self->monsterinfo.fly_thrusters = false;
		self->monsterinfo.fly_acceleration = 18.0f;
		self->monsterinfo.fly_speed = 160.0f;
		self->monsterinfo.fly_min_distance = 80.0f;
		self->monsterinfo.fly_max_distance = 240.0f;
	}
}

TOUCH(kigrax_touch) (edict_t *ent, edict_t *other, const trace_t &tr, bool other_touching_self) -> void
{
	(void) other_touching_self;

	if ((other->monsterinfo.aiflags & AI_ALTERNATE_FLY) && (other->flags & FL_FLY) &&
		(ent->monsterinfo.duck_wait_time < level.time))
	{
		ent->monsterinfo.duck_wait_time = level.time + 1_sec;
		ent->monsterinfo.fly_thrusters = false;

		vec3_t dir = (ent->s.origin - other->s.origin).normalized();
		ent->velocity = dir * 350.0f;

		gi.WriteByte(svc_temp_entity);
		gi.WriteByte(TE_SPLASH);
		gi.WriteByte(24);
		gi.WritePosition(tr.endpos);
		gi.WriteDir(dir);
		gi.WriteByte(SPLASH_SPARKS);
		gi.multicast(tr.endpos, MULTICAST_PVS, false);
	}
}

static void kigrax_ai_stand(edict_t *self, float dist)
{
	if (self->monsterinfo.aiflags & AI_STAND_GROUND)
	{
		self->velocity = vec3_origin;
		const monster_ai_flags_t saved_fly = self->monsterinfo.aiflags & AI_ALTERNATE_FLY;
		self->monsterinfo.aiflags &= ~AI_ALTERNATE_FLY;
		ai_stand(self, dist);
		self->monsterinfo.aiflags |= saved_fly;
		return;
	}

	ai_stand(self, dist);
}

MONSTERINFO_STAND(kigrax_stand) (edict_t *self) -> void
{
	kigrax_set_fly_parameters(self, false);

	if (self->monsterinfo.aiflags & AI_STAND_GROUND)
	{
		M_SetAnimation(self, &kigrax_move_stand);
		return;
	}

	if (self->monsterinfo.active_move == &kigrax_move_walk1 ||
		self->monsterinfo.active_move == &kigrax_move_walk2 ||
		self->monsterinfo.active_move == &kigrax_move_run ||
		self->monsterinfo.active_move == &kigrax_move_sight)
	{
		M_SetAnimation(self, &kigrax_move_settle);
		return;
	}

	M_SetAnimation(self, frandom() <= KIGRAX_STAND_SELECT_CHANCE ? &kigrax_move_scan : &kigrax_move_stand);
}

MONSTERINFO_IDLE(kigrax_idle) (edict_t *self) -> void
{
	kigrax_stand(self);
}

MONSTERINFO_WALK(kigrax_walk) (edict_t *self) -> void
{
	if (g_debug_monster_paths->integer)
		gi.Com_Print("walking...\n");

	kigrax_set_fly_parameters(self, false);
	self->monsterinfo.fly_speed = 90.0f;
	M_SetAnimation(self, frandom() < KIGRAX_STAND_SELECT_CHANCE ? &kigrax_move_walk2 : &kigrax_move_walk1);
}

MONSTERINFO_RUN(kigrax_run) (edict_t *self) -> void
{
	if (g_debug_monster_paths->integer)
		gi.Com_Print("running...\n");

	kigrax_set_fly_parameters(self, false);
	self->monsterinfo.fly_pinned = false;

	if (self->monsterinfo.aiflags & AI_STAND_GROUND)
	{
		M_SetAnimation(self, &kigrax_move_stand);
		return;
	}

	M_SetAnimation(self, &kigrax_move_run);
}

MONSTERINFO_SEARCH(kigrax_search) (edict_t *self) -> void
{
	gi.sound(self, CHAN_VOICE, frandom() < KIGRAX_SEARCH_SOUND_CHANCE ? sound_search1 : sound_search2, 1, ATTN_NORM, 0);
}

MONSTERINFO_SIGHT(kigrax_sight) (edict_t *self, edict_t *other) -> void
{
	(void) other;

	gi.sound(self, CHAN_VOICE, sound_sight, 1, ATTN_NORM, 0);
	kigrax_set_fly_parameters(self, false);

	if (!(self->monsterinfo.aiflags & AI_STAND_GROUND))
		M_SetAnimation(self, &kigrax_move_sight);
}

MONSTERINFO_ATTACK(kigrax_attack) (edict_t *self) -> void
{
	if (self->enemy && self->enemy->inuse && visible(self, self->enemy) &&
		!(self->monsterinfo.aiflags & AI_STAND_GROUND) &&
		self->monsterinfo.melee_debounce_time <= level.time)
	{
		float range = range_to(self, self->enemy);
		if (range <= 200.0f && frandom() > (range / 200.0f) * 0.45f)
		{
			self->monsterinfo.attack_state = AS_STRAIGHT;
			kigrax_set_fly_parameters(self, true);
			M_SetAnimation(self, frandom() < KIGRAX_MELEE_PRIMARY_CHANCE ? &kigrax_move_melee1 : &kigrax_move_melee2);
			return;
		}
	}

	if (!M_CheckClearShot(self, monster_flash_offset[KIGRAX_PLASMA_FLASH]))
		return;

	kigrax_set_fly_parameters(self, false);
	M_SetAnimation(self, &kigrax_move_attack);

	if (!self->monsterinfo.fly_pinned && brandom() && self->enemy && visible(self, self->enemy))
	{
		self->monsterinfo.fly_pinned = true;
		self->monsterinfo.fly_position_time = level.time + 1.1_sec;
		self->monsterinfo.fly_ideal_position = self->s.origin + (self->velocity * frandom());
	}
}

MONSTERINFO_CHECKATTACK(kigrax_checkattack) (edict_t *self) -> bool
{
	if (!self->enemy || !self->enemy->inuse)
		return false;

	if (!M_CheckAttack_Base(self, 0.7f, 0.4f, 0.25f, 0.08f, 0.0f, 1.0f))
		return false;

	if (self->monsterinfo.attack_state == AS_MISSILE &&
		!M_CheckClearShot(self, monster_flash_offset[KIGRAX_PLASMA_FLASH]))
	{
		self->monsterinfo.attack_state = AS_STRAIGHT;
		return false;
	}

	return true;
}

MONSTERINFO_MELEE(kigrax_melee) (edict_t *self) -> void
{
	if (!self->enemy || !self->enemy->inuse || self->enemy->health <= 0)
	{
		kigrax_set_fly_parameters(self, false);
		M_SetAnimation(self, &kigrax_move_run);
		return;
	}

	if (range_to(self, self->enemy) > RANGE_MELEE ||
		self->monsterinfo.melee_debounce_time > level.time ||
		frandom() < KIGRAX_MELEE_SKIP_CHANCE)
	{
		kigrax_set_fly_parameters(self, false);
		M_SetAnimation(self, &kigrax_move_run);
		return;
	}

	kigrax_set_fly_parameters(self, true);
	M_SetAnimation(self, frandom() < KIGRAX_MELEE_PRIMARY_CHANCE ? &kigrax_move_melee1 : &kigrax_move_melee2);
}

static void kigrax_strike1(edict_t *self)
{
	if (!self->enemy || !self->enemy->inuse)
		return;

	gi.sound(self, CHAN_WEAPON, sound_attack, 1, ATTN_NORM, 0);
	if (!fire_hit(self, { MELEE_DISTANCE, self->mins[0], 10.f }, irandom(10, 16), KIGRAX_MELEE_KICK))
		self->monsterinfo.melee_debounce_time = level.time + 1_sec;
}

static void kigrax_strike2(edict_t *self)
{
	if (!self->enemy || !self->enemy->inuse)
		return;

	gi.sound(self, CHAN_WEAPON, sound_attack, 1, ATTN_NORM, 0);
	if (!fire_hit(self, { MELEE_DISTANCE, self->mins[0], 10.f }, irandom(20, 40), KIGRAX_MELEE_KICK))
		self->monsterinfo.melee_debounce_time = level.time + 1_sec;
}

static void kigrax_fire_plasma(edict_t *self)
{
	if (!self->enemy || !self->enemy->inuse)
		return;

	if (!M_CheckClearShot(self, monster_flash_offset[KIGRAX_PLASMA_FLASH]))
		return;

	vec3_t forward, right;
	AngleVectors(self->s.angles, forward, right, nullptr);

	vec3_t start = M_ProjectFlashSource(self, monster_flash_offset[KIGRAX_PLASMA_FLASH], forward, right);
	vec3_t dir;

	if (frandom() < 0.25f + (skill->integer * 0.15f))
	{
		PredictAim(self, self->enemy, start, KIGRAX_PLASMA_SPEED, true, 0.0f, &dir, nullptr);
	}
	else
	{
		vec3_t target = self->enemy->s.origin;
		target[2] += self->enemy->viewheight;
		dir = target - start;
	}

	gi.sound(self, CHAN_AUTO, sound_plasma_fire, 1.0f, ATTN_NORM, 0.0f);
	fire_plasma_bolt(self, start, dir, KIGRAX_PLASMA_DAMAGE, KIGRAX_PLASMA_SPEED, 1);
	monster_muzzleflash(self, start, MZ2_TANK_BLASTER_1);
}

PAIN(kigrax_pain) (edict_t *self, edict_t *other, float kick, int damage, const mod_t &mod) -> void
{
	(void) other;
	(void) kick;
	(void) damage;

	if (level.time < self->pain_debounce_time)
		return;

	self->pain_debounce_time = level.time + KIGRAX_PAIN_COOLDOWN;

	gi.sound(self, CHAN_VOICE, sound_pain, 1, ATTN_NORM, 0);

	if (!M_ShouldReactToPain(self, mod))
		return;

	kigrax_set_fly_parameters(self, false);
	M_SetAnimation(self, &kigrax_move_pain);
}

static void kigrax_dead(edict_t *self)
{
	self->flags &= ~FL_FLY;
	self->monsterinfo.aiflags &= ~AI_ALTERNATE_FLY;
	self->touch = nullptr;
	self->mins = { -16, -16, -16 };
	self->maxs = { 16, 16, 0 };
	self->movetype = MOVETYPE_TOSS;
	self->svflags |= SVF_DEADMONSTER;
	self->monsterinfo.engine_sound = 0;
	self->timestamp = level.time + 5_sec;
	gi.linkentity(self);
}

static void kigrax_dying_check(edict_t *self)
{
	if (self->groundentity)
	{
		kigrax_explode(self);
		return;
	}

	if (self->s.frame == KIGRAX_FRAME_DEATH_LAST && level.time < self->timestamp)
		self->monsterinfo.nextframe = KIGRAX_FRAME_DEATH_LAST;
}

static void kigrax_explode(edict_t *self)
{
	// BecomeExplosion1 frees self, so only throw pieces that spawn new edicts.
	ThrowGibs(self, 100, kigrax_debris);
	BecomeExplosion1(self);
}

DIE(kigrax_die) (edict_t *self, edict_t *inflictor, edict_t *attacker, int damage, const vec3_t &point, const mod_t &mod) -> void
{
	(void) inflictor;
	(void) attacker;
	(void) point;

	self->monsterinfo.aiflags &= ~AI_ALTERNATE_FLY;
	self->touch = nullptr;
	kigrax_set_fly_parameters(self, false);

	if (M_CheckGib(self, mod))
	{
		gi.sound(self, CHAN_VOICE, gi.soundindex("misc/udeath.wav"), 1, ATTN_NORM, 0);
		self->monsterinfo.engine_sound = 0;
		ThrowGibs(self, damage, kigrax_debris);
		ThrowGibs(self, damage, kigrax_gibs);
		self->deadflag = true;
		return;
	}

	if (self->deadflag)
		return;

	gi.sound(self, CHAN_VOICE, sound_death, 1, ATTN_NORM, 0);
	self->deadflag = true;
	self->takedamage = true;
	M_SetAnimation(self, &kigrax_move_death);
}

/*QUAKED monster_kigrax (1 .5 0) (-20 -20 -32) (20 20 12) Ambush Trigger_Spawn Sight Corpse
 */
void SP_monster_kigrax(edict_t *self)
{
	if ( !M_AllowSpawn( self ) ) {
		G_FreeEdict( self );
		return;
	}

	sound_pain.assign("hover/hovpain1.wav");
	sound_death.assign("hover/hovdeth1.wav");
	sound_sight.assign("hover/hovsght1.wav");
	sound_search1.assign("hover/hovsrch1.wav");
	sound_search2.assign("hover/hovsrch2.wav");
	sound_attack.assign("chick/chkatck3.wav");
	// Retail referenced kigrax/hov*.wav clips that were never shipped; map to stock hover clips.
	sound_idle.assign("hover/hovidle1.wav");
	sound_plasma_fire.assign("plasma2/fire.wav");
	gi.soundindex("hover/hovatck1.wav");
	gi.modelindex("models/objects/plasma/tris.md2");
	gi.soundindex("plasma2/hit.wav");

	self->movetype = MOVETYPE_STEP;
	self->solid = SOLID_BBOX;
	self->s.modelindex = gi.modelindex("models/monsters/kigrax/tris.md2");
	PrecacheGibs(kigrax_debris);
	PrecacheGibs(kigrax_gibs);
	self->mins = { -20, -20, -32 };
	self->maxs = { 20, 20, 12 };

	self->health = 200 * st.health_multiplier;
	self->gib_health = -100;
	self->mass = 150;
	self->yaw_speed = KIGRAX_YAW_SPEED;
	// Companion visibility/attack traces aim at enemy->origin + viewheight.
	// Keep this within the Kigrax bbox so allies can acquire and shoot it.
	self->viewheight = 12;

	if (self->spawnflags.has(SPAWNFLAG_MONSTER_CORPSE))
	{
		self->s.frame = KIGRAX_FRAME_DEATH_LAST;
		self->s.skinnum |= 1;
		self->health = -1;
		self->deadflag = true;
		self->mins = { -16, -16, -16 };
		self->maxs = { 16, 16, 0 };
		self->movetype = MOVETYPE_TOSS;
		self->svflags |= SVF_DEADMONSTER;
		self->nextthink = 0_ms;
		gi.linkentity(self);
		return;
	}

	self->pain = kigrax_pain;
	self->die = kigrax_die;

	self->monsterinfo.stand = kigrax_stand;
	self->monsterinfo.setskin = M_SetPainSkin;
	self->monsterinfo.idle = kigrax_idle;
	self->monsterinfo.walk = kigrax_walk;
	self->monsterinfo.run = kigrax_run;
	self->monsterinfo.attack = kigrax_attack;
	self->monsterinfo.melee = kigrax_melee;
	self->monsterinfo.sight = kigrax_sight;
	self->monsterinfo.search = kigrax_search;
	self->monsterinfo.checkattack = kigrax_checkattack;
	self->monsterinfo.scale = MODEL_SCALE;
	self->monsterinfo.engine_sound = sound_idle;

	gi.linkentity(self);

	M_SetAnimation(self, &kigrax_move_stand);
	flymonster_start(self);

	self->monsterinfo.aiflags |= AI_ALTERNATE_FLY;
	kigrax_set_fly_parameters(self, false);
	self->touch = kigrax_touch;
}
