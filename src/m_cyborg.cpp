// Copyright (c) ZeniMax Media Inc.
// Licensed under the GNU General Public License 2.0.

#include "g_local.h"
#include "m_flash.h"

namespace
{
	enum
	{
		CYBORG_FRAME_WALK_FIRST = 0,
		CYBORG_FRAME_WALK_LAST = 17,
		CYBORG_FRAME_RUN_FIRST = 18,
		CYBORG_FRAME_RUN_LAST = 23,
		CYBORG_FRAME_ATTACK1_FIRST = 24,
		CYBORG_FRAME_ATTACK1_LAST = 35,
		CYBORG_FRAME_ATTACK_BACKFLIP_FIRST = 36,
		CYBORG_FRAME_ATTACK_BACKFLIP_LAST = 46,
		CYBORG_FRAME_ATTACK2_FIRST = 47,
		CYBORG_FRAME_ATTACK2_LAST = 52,
		CYBORG_FRAME_ATTACK3_FIRST = 53,
		CYBORG_FRAME_ATTACK3_LAST = 58,
		CYBORG_FRAME_MELEE1_FIRST = 59,
		CYBORG_FRAME_MELEE1_LAST = 66,
		CYBORG_FRAME_MELEE2_FIRST = 67,
		CYBORG_FRAME_MELEE2_LAST = 72,
		CYBORG_FRAME_PAIN1_FIRST = 73,
		CYBORG_FRAME_PAIN1_LAST = 78,
		CYBORG_FRAME_PAIN2_FIRST = 79,
		CYBORG_FRAME_PAIN2_LAST = 81,
		CYBORG_FRAME_PAIN2_END = 82,
		CYBORG_FRAME_MOVE_FIRST = 93,
		CYBORG_FRAME_MOVE_LAST = 104,
		CYBORG_FRAME_DEATH1_FIRST = 105,
		CYBORG_FRAME_DEATH1_LAST = 112,
		CYBORG_FRAME_DEATH2_FIRST = 113,
		CYBORG_FRAME_DEATH2_LAST = 118,
		CYBORG_FRAME_DEATH3_FIRST = 119,
		CYBORG_FRAME_DEATH3_LAST = 124,
		CYBORG_FRAME_STAND = 125
	};

	constexpr float MODEL_SCALE = 1.0f;
	constexpr std::initializer_list<gib_def_t> cyborg_gibs = {
		{ 2, "models/objects/gibs/sm_meat/tris.md2" },
		{ "models/objects/gibs/gear/tris.md2", GIB_METALLIC },
		{ 2, "models/monsters/cyborg/gibs/foot.md2", GIB_METALLIC },
		{ "models/monsters/cyborg/gibs/blade.md2", GIB_METALLIC | GIB_UPRIGHT },
		{ "models/monsters/cyborg/gibs/gun.md2", GIB_METALLIC | GIB_UPRIGHT },
		{ "models/monsters/cyborg/gibs/pelvis.md2", GIB_METALLIC },
		{ "models/monsters/cyborg/gibs/chest.md2" },
		{ "models/monsters/cyborg/gibs/head.md2", GIB_HEAD }
	};

	constexpr gtime_t CYBORG_PAIN_COOLDOWN = 3_sec;
	constexpr gtime_t CYBORG_BACKFLIP_TIMEOUT = 3_sec;
	constexpr int CYBORG_DEATOM_DAMAGE = 50;
	constexpr int CYBORG_DEATOM_SPEED = 600;
	constexpr int CYBORG_MELEE_DAMAGE_MIN = 10;
	constexpr int CYBORG_MELEE_DAMAGE_MAX = 15;
	constexpr int CYBORG_MELEE_KICK = 100;
	constexpr int CYBORG_COLLISION_DAMAGE_MIN = 40;
	constexpr int CYBORG_COLLISION_DAMAGE_MAX = 50;
	constexpr float CYBORG_COLLISION_SPEED = 400.0f;
	constexpr float CYBORG_RANGE_MIN = 100.0f;
	constexpr float CYBORG_RANGE_SKIP_CHANCE = 0.2f;
	constexpr monster_muzzleflash_id_t CYBORG_MZ_LEFT = MZ2_CYBORG_DEATOM_LEFT;
	constexpr monster_muzzleflash_id_t CYBORG_MZ_RIGHT = MZ2_CYBORG_DEATOM_RIGHT;

	cached_soundindex sound_attack1;
	cached_soundindex sound_attack2;
	cached_soundindex sound_attack3;
	cached_soundindex sound_death;
	cached_soundindex sound_idle;
	cached_soundindex sound_pain1;
	cached_soundindex sound_pain2;
	cached_soundindex sound_sight;
	cached_soundindex sound_search;
	cached_soundindex sound_step1;
	cached_soundindex sound_step2;
	cached_soundindex sound_step3;
	cached_soundindex sound_thud;
}

static void cyborg_footstep(edict_t *self);
static void cyborg_fire_right(edict_t *self);
static void cyborg_fire_left(edict_t *self);
static void cyborg_fire_both(edict_t *self);
static void cyborg_attack_start(edict_t *self);
static void cyborg_attack_end(edict_t *self);
static void cyborg_prone_down(edict_t *self);
static void cyborg_prone_up(edict_t *self);
static void cyborg_hit_left(edict_t *self);
static void cyborg_hit_right(edict_t *self);
static void cyborg_hit_alt(edict_t *self);
static void cyborg_dead(edict_t *self);
static void cyborg_shrink(edict_t *self);
static bool cyborg_check_range(edict_t *self);
static void cyborg_touch(edict_t *self, edict_t *other, const trace_t &tr, bool other_touching_self);
static void cyborg_jump_up(edict_t *self);
static void cyborg_jump_down(edict_t *self);
static void cyborg_jump_wait_land(edict_t *self);
static void cyborg_jump_thud(edict_t *self);

void cyborg_stand(edict_t *self);
void cyborg_run(edict_t *self);
bool cyborg_sidestep(edict_t *self);
bool cyborg_blocked(edict_t *self, float dist);

mframe_t cyborg_frames_stand[] = {
	{ ai_stand }
};
MMOVE_T(cyborg_move_stand) = { CYBORG_FRAME_STAND, CYBORG_FRAME_STAND, cyborg_frames_stand, nullptr };

mframe_t cyborg_frames_idle[] = {
	{ ai_stand }
};
MMOVE_T(cyborg_move_idle) = { CYBORG_FRAME_STAND, CYBORG_FRAME_STAND, cyborg_frames_idle, cyborg_stand };

mframe_t cyborg_frames_walk[] = {
	{ ai_walk, 12 },
	{ ai_walk, 2 },
	{ ai_walk, 2 },
	{ ai_walk, 2 },
	{ ai_walk, 5 },
	{ ai_walk, 5 },
	{ ai_walk, 6 },
	{ ai_walk, 8 },
	{ ai_walk, 13 },
	{ ai_walk, 12 },
	{ ai_walk, 2 },
	{ ai_walk, 2 },
	{ ai_walk, 2 },
	{ ai_walk, 5 },
	{ ai_walk, 5 },
	{ ai_walk, 6 },
	{ ai_walk, 8 },
	{ ai_walk, 13 }
};
MMOVE_T(cyborg_move_walk) = { CYBORG_FRAME_WALK_FIRST, CYBORG_FRAME_WALK_LAST, cyborg_frames_walk, nullptr };

mframe_t cyborg_frames_run[] = {
	{ ai_run, 6 },
	{ ai_run, 23, cyborg_footstep },
	{ ai_run, 8 },
	{ ai_run, 6, cyborg_footstep },
	{ ai_run, 23 },
	{ ai_run, 8 }
};
MMOVE_T(cyborg_move_run) = { CYBORG_FRAME_RUN_FIRST, CYBORG_FRAME_RUN_LAST, cyborg_frames_run, nullptr };

mframe_t cyborg_frames_jump_up[] = {
	{ ai_move, -4 },
	{ ai_move, 0, cyborg_jump_up },
	{ ai_move, 0, cyborg_jump_wait_land },
	{ ai_move },
	{ ai_move, 0, cyborg_jump_thud },
	{ ai_move }
};
MMOVE_T(cyborg_move_jump_up) = { CYBORG_FRAME_RUN_FIRST, CYBORG_FRAME_RUN_LAST, cyborg_frames_jump_up, cyborg_run };

mframe_t cyborg_frames_jump_down[] = {
	{ ai_move },
	{ ai_move, 0, cyborg_jump_down },
	{ ai_move, 0, cyborg_jump_wait_land },
	{ ai_move },
	{ ai_move, 0, cyborg_jump_thud },
	{ ai_move }
};
MMOVE_T(cyborg_move_jump_down) = { CYBORG_FRAME_RUN_FIRST, CYBORG_FRAME_RUN_LAST, cyborg_frames_jump_down, cyborg_run };

mframe_t cyborg_frames_attack1[] = {
	{ ai_charge, 4 },
	{ ai_charge, 4 },
	{ ai_charge, 5 },
	{ ai_charge, 7 },
	{ ai_charge, 7 },
	{ ai_charge, 9, cyborg_fire_right },
	{ ai_charge, 4 },
	{ ai_charge, 4 },
	{ ai_charge, 5 },
	{ ai_charge, 7 },
	{ ai_charge, 7 },
	{ ai_charge, 9, cyborg_fire_left }
};
MMOVE_T(cyborg_move_attack1) = { CYBORG_FRAME_ATTACK1_FIRST, CYBORG_FRAME_ATTACK1_LAST, cyborg_frames_attack1, cyborg_run };

mframe_t cyborg_frames_attack_backflip[] = {
	{ ai_charge, 0 },
	{ ai_charge, -17 },
	{ ai_charge, -15, cyborg_attack_start },
	{ ai_charge, -15 },
	{ ai_charge, -15 },
	{ ai_charge, -15 },
	{ ai_charge, -15 },
	{ ai_charge, -15, cyborg_attack_end },
	{ ai_charge, 0, cyborg_fire_both },
	{ ai_charge, 3 },
	{ ai_charge, 0 }
};
MMOVE_T(cyborg_move_attack_backflip) = { CYBORG_FRAME_ATTACK_BACKFLIP_FIRST, CYBORG_FRAME_ATTACK_BACKFLIP_LAST, cyborg_frames_attack_backflip, cyborg_run };

mframe_t cyborg_frames_attack2[] = {
	{ ai_charge, 0 },
	{ ai_charge, 0, cyborg_fire_right },
	{ ai_charge, 0 },
	{ ai_charge, 0 },
	{ ai_charge, 0 },
	{ ai_charge, 0 }
};
MMOVE_T(cyborg_move_attack2) = { CYBORG_FRAME_ATTACK2_FIRST, CYBORG_FRAME_ATTACK2_LAST, cyborg_frames_attack2, cyborg_run };

mframe_t cyborg_frames_attack3[] = {
	{ ai_charge, 0 },
	{ ai_charge, 0, cyborg_fire_left },
	{ ai_charge, 0 },
	{ ai_charge, 0 },
	{ ai_charge, 0 },
	{ ai_charge, 0 }
};
MMOVE_T(cyborg_move_attack3) = { CYBORG_FRAME_ATTACK3_FIRST, CYBORG_FRAME_ATTACK3_LAST, cyborg_frames_attack3, cyborg_run };

mframe_t cyborg_frames_melee1[] = {
	{ ai_charge, 8 },
	{ ai_charge, 10 },
	{ ai_charge, 0, cyborg_hit_right },
	{ ai_charge, 0 },
	{ ai_charge, -5, cyborg_hit_alt },
	{ ai_charge, -5 },
	{ ai_charge, -5 },
	{ ai_charge, -5 }
};
MMOVE_T(cyborg_move_melee1) = { CYBORG_FRAME_MELEE1_FIRST, CYBORG_FRAME_MELEE1_LAST, cyborg_frames_melee1, cyborg_run };

mframe_t cyborg_frames_melee2[] = {
	{ ai_charge, 6 },
	{ ai_charge, 6 },
	{ ai_charge, 6 },
	{ ai_charge, -3, cyborg_hit_left },
	{ ai_charge, -3 },
	{ ai_charge, -10 }
};
MMOVE_T(cyborg_move_melee2) = { CYBORG_FRAME_MELEE2_FIRST, CYBORG_FRAME_MELEE2_LAST, cyborg_frames_melee2, cyborg_run };

mframe_t cyborg_frames_pain1[] = {
	{ ai_move, -16 },
	{ ai_move, -4 },
	{ ai_move, 0 },
	{ ai_move, 0 },
	{ ai_move, 0 },
	{ ai_move, 0 }
};
MMOVE_T(cyborg_move_pain1) = { CYBORG_FRAME_PAIN1_FIRST, CYBORG_FRAME_PAIN1_LAST, cyborg_frames_pain1, cyborg_run };

mframe_t cyborg_frames_pain2[] = {
	{ ai_move, -11 },
	{ ai_move, -8 },
	{ ai_move, 4, cyborg_prone_down }
};
MMOVE_T(cyborg_move_pain2) = { CYBORG_FRAME_PAIN2_FIRST, CYBORG_FRAME_PAIN2_LAST, cyborg_frames_pain2, cyborg_run };

mframe_t cyborg_frames_pain2_end[] = {
	{ ai_move, 0 }
};
MMOVE_T(cyborg_move_pain2_end) = { CYBORG_FRAME_PAIN2_END, CYBORG_FRAME_PAIN2_END, cyborg_frames_pain2_end, cyborg_run };

mframe_t cyborg_frames_move[] = {
	{ ai_move, 8 },
	{ ai_move, 7 },
	{ ai_move, 3 },
	{ ai_move, 0 },
	{ ai_move, -2 },
	{ ai_move, -3 },
	{ ai_charge, 2, cyborg_prone_up },
	{ ai_charge, 5 },
	{ ai_charge, 16 },
	{ ai_charge, 0 },
	{ ai_charge, 0 },
	{ ai_charge, 0 }
};
MMOVE_T(cyborg_move_move) = { CYBORG_FRAME_MOVE_FIRST, CYBORG_FRAME_MOVE_LAST, cyborg_frames_move, cyborg_run };

mframe_t cyborg_frames_death1[] = {
	{ ai_move, -2 },
	{ ai_move, 0 },
	{ ai_move, -3 },
	{ ai_move, 0 },
	{ ai_move, -1, cyborg_shrink },
	{ ai_move, -2 },
	{ ai_move, -3 },
	{ ai_move, -2 }
};
MMOVE_T(cyborg_move_death1) = { CYBORG_FRAME_DEATH1_FIRST, CYBORG_FRAME_DEATH1_LAST, cyborg_frames_death1, cyborg_dead };

mframe_t cyborg_frames_death2[] = {
	{ ai_move, -6 },
	{ ai_move, -4 },
	{ ai_move, -2, cyborg_shrink },
	{ ai_move, 0 },
	{ ai_move, 0 },
	{ ai_move, 0 }
};
MMOVE_T(cyborg_move_death2) = { CYBORG_FRAME_DEATH2_FIRST, CYBORG_FRAME_DEATH2_LAST, cyborg_frames_death2, cyborg_dead };

mframe_t cyborg_frames_death3[] = {
	{ ai_move, 8 },
	{ ai_move, 4 },
	{ ai_move, 2 },
	{ ai_move, 1 },
	{ ai_move, 0, cyborg_shrink },
	{ ai_move, 0 }
};
MMOVE_T(cyborg_move_death3) = { CYBORG_FRAME_DEATH3_FIRST, CYBORG_FRAME_DEATH3_LAST, cyborg_frames_death3, cyborg_dead };

static void cyborg_footstep(edict_t *self)
{
	switch (irandom(0, 3))
	{
	case 0:
		gi.sound(self, CHAN_BODY, sound_step1, 1.0f, ATTN_NORM, 0.0f);
		return;
	case 1:
		gi.sound(self, CHAN_BODY, sound_step2, 1.0f, ATTN_NORM, 0.0f);
		return;
	default:
		gi.sound(self, CHAN_BODY, sound_step3, 1.0f, ATTN_NORM, 0.0f);
		return;
	}
}

MONSTERINFO_IDLE(cyborg_idle) (edict_t *self) -> void
{
	M_SetAnimation(self, &cyborg_move_idle);
	gi.sound(self, CHAN_VOICE, sound_idle, 1.0f, ATTN_IDLE, 0.0f);
}

MONSTERINFO_SEARCH(cyborg_search) (edict_t *self) -> void
{
	gi.sound(self, CHAN_VOICE, sound_search, 1.0f, ATTN_NORM, 0.0f);
}

MONSTERINFO_SIGHT(cyborg_sight) (edict_t *self, edict_t *other) -> void
{
	(void) other;
	gi.sound(self, CHAN_VOICE, sound_sight, 1.0f, ATTN_NORM, 0.0f);
}

MONSTERINFO_STAND(cyborg_stand) (edict_t *self) -> void
{
	M_SetAnimation(self, &cyborg_move_stand);
}

MONSTERINFO_WALK(cyborg_walk) (edict_t *self) -> void
{
	M_SetAnimation(self, &cyborg_move_walk);
}

static void cyborg_clear_backflip(edict_t *self)
{
	self->monsterinfo.aiflags &= ~AI_DUCKED;
	self->touch = nullptr;
	self->style = 0;
}

static void cyborg_prone_down(edict_t *self)
{
	self->monsterinfo.aiflags |= AI_DUCKED;
	self->maxs[2] = -8.0f;
	self->monsterinfo.duck_wait_time = level.time + random_time(500_ms, 900_ms);
	gi.linkentity(self);
}

static void cyborg_prone_up(edict_t *self)
{
	self->monsterinfo.aiflags &= ~AI_DUCKED;
	self->maxs[2] = self->monsterinfo.base_height ? self->monsterinfo.base_height : 27.0f;
	self->monsterinfo.duck_wait_time = 0_ms;
	gi.linkentity(self);
}

static bool cyborg_can_backflip(edict_t *self)
{
	if (!self->groundentity || (self->monsterinfo.aiflags & AI_STAND_GROUND))
		return false;

	vec3_t forward;
	AngleVectors(self->s.angles, forward, nullptr, nullptr);
	vec3_t back_end = self->s.origin - (forward * 96.0f);
	trace_t back_tr = gi.trace(self->s.origin, self->mins, self->maxs, back_end, self, MASK_MONSTERSOLID);
	if (back_tr.startsolid || back_tr.allsolid || back_tr.fraction < 0.7f)
		return false;

	vec3_t floor_end = back_tr.endpos - vec3_t { 0.0f, 0.0f, 80.0f };
	trace_t floor_tr = gi.trace(back_tr.endpos, self->mins, self->maxs, floor_end, self, MASK_MONSTERSOLID | MASK_WATER);
	if (floor_tr.fraction == 1.0f || floor_tr.startsolid || floor_tr.plane.normal[2] < 0.7f)
		return false;

	if (floor_tr.contents & (CONTENTS_LAVA | CONTENTS_SLIME))
		return false;

	return true;
}

MONSTERINFO_RUN(cyborg_run) (edict_t *self) -> void
{
	if (self->monsterinfo.active_move == &cyborg_move_pain2)
	{
		if (self->maxs[2] > 0.0f)
			cyborg_prone_down(self);
		M_SetAnimation(self, &cyborg_move_pain2_end);
		return;
	}

	if (self->monsterinfo.active_move == &cyborg_move_pain2_end)
	{
		if (level.time >= self->monsterinfo.duck_wait_time)
			M_SetAnimation(self, &cyborg_move_move);
		return;
	}

	if (self->groundentity)
		cyborg_clear_backflip(self);
	if (self->maxs[2] < 0.0f)
		cyborg_prone_up(self);

	if (self->monsterinfo.aiflags & AI_STAND_GROUND)
		M_SetAnimation(self, &cyborg_move_stand);
	else
		M_SetAnimation(self, &cyborg_move_run);
}

static void cyborg_fire_right(edict_t *self)
{
	if (!self->enemy || !self->enemy->inuse)
		return;

	if (!M_CheckClearShot(self, monster_flash_offset[CYBORG_MZ_RIGHT]))
		return;

	vec3_t forward, right;
	AngleVectors(self->s.angles, forward, right, nullptr);

	vec3_t start = M_ProjectFlashSource(self, monster_flash_offset[CYBORG_MZ_RIGHT], forward, right);
	vec3_t dir;

	if (frandom() < 0.25f + (skill->integer * 0.15f))
	{
		PredictAim(self, self->enemy, start, CYBORG_DEATOM_SPEED, true, 0.0f, &dir, nullptr);
	}
	else
	{
		vec3_t target = self->enemy->s.origin;
		target[2] += self->enemy->viewheight;
		dir = target - start;
	}

	monster_fire_deatom(self, start, dir, CYBORG_DEATOM_DAMAGE, CYBORG_DEATOM_SPEED, CYBORG_MZ_RIGHT);
}

static void cyborg_fire_left(edict_t *self)
{
	if (!self->enemy || !self->enemy->inuse)
		return;

	if (!M_CheckClearShot(self, monster_flash_offset[CYBORG_MZ_LEFT]))
		return;

	vec3_t forward, right;
	AngleVectors(self->s.angles, forward, right, nullptr);

	vec3_t start = M_ProjectFlashSource(self, monster_flash_offset[CYBORG_MZ_LEFT], forward, right);
	vec3_t dir;

	if (frandom() < 0.25f + (skill->integer * 0.15f))
	{
		PredictAim(self, self->enemy, start, CYBORG_DEATOM_SPEED, true, 0.0f, &dir, nullptr);
	}
	else
	{
		vec3_t target = self->enemy->s.origin;
		target[2] += self->enemy->viewheight;
		dir = target - start;
	}

	monster_fire_deatom(self, start, dir, CYBORG_DEATOM_DAMAGE, CYBORG_DEATOM_SPEED, CYBORG_MZ_LEFT);
}

static void cyborg_fire_both(edict_t *self)
{
	cyborg_fire_left(self);
	cyborg_fire_right(self);
}

static void cyborg_attack_start(edict_t *self)
{
	vec3_t forward;

	gi.sound(self, CHAN_VOICE, sound_sight, 1.0f, ATTN_NORM, 0.0f);

	AngleVectors(self->s.angles, forward, nullptr, nullptr);
	self->s.origin[2] += 1.0f;
	self->velocity = forward * -100.0f;
	self->velocity[2] = 250.0f;
	self->groundentity = nullptr;
	self->monsterinfo.aiflags |= AI_DUCKED;
	self->style = 1;
	self->touch = cyborg_touch;
	self->monsterinfo.attack_finished = level.time + CYBORG_BACKFLIP_TIMEOUT;
	self->timestamp = max(self->timestamp, level.time + random_time(4_sec, 6_sec));
}

static void cyborg_attack_end(edict_t *self)
{
	monster_jump_finished(self);

	if (self->groundentity)
	{
		gi.sound(self, CHAN_WEAPON, sound_thud, 1.0f, ATTN_NORM, 0.0f);
		self->monsterinfo.attack_finished = level.time + random_time(1.0_sec, 1.5_sec);
		cyborg_clear_backflip(self);
		return;
	}

	if (level.time > self->monsterinfo.attack_finished)
	{
		cyborg_clear_backflip(self);
		self->monsterinfo.attack_finished = 0_ms;
	}
	else
	{
		self->monsterinfo.nextframe = CYBORG_FRAME_ATTACK_BACKFLIP_FIRST + 7;
	}
}

TOUCH(cyborg_touch) (edict_t *self, edict_t *other, const trace_t &tr, bool other_touching_self) -> void
{
	(void) tr;
	(void) other_touching_self;

	if (self->health <= 0)
	{
		cyborg_clear_backflip(self);
		return;
	}

	if (self->style == 1 && other->takedamage && self->velocity.length() > CYBORG_COLLISION_SPEED)
	{
		vec3_t dir = self->velocity;
		dir.normalize();

		vec3_t point = self->s.origin + (dir * self->maxs[0]);
		int damage = irandom(CYBORG_COLLISION_DAMAGE_MIN, CYBORG_COLLISION_DAMAGE_MAX);
		T_Damage(other, self, self, self->velocity, point, dir, damage, damage, DAMAGE_NONE, MOD_UNKNOWN);
		self->style = 0;
	}

	if (!M_CheckBottom(self) && !self->groundentity)
		return;

	self->touch = nullptr;
}

static void cyborg_hit_left(edict_t *self)
{
	if (!self->enemy || !self->enemy->inuse)
		return;

	if (fire_hit(self, { MELEE_DISTANCE, self->mins[0], 8.0f }, irandom(CYBORG_MELEE_DAMAGE_MIN, CYBORG_MELEE_DAMAGE_MAX), CYBORG_MELEE_KICK))
		gi.sound(self, CHAN_WEAPON, sound_attack2, 1.0f, ATTN_NORM, 0.0f);
	else
		gi.sound(self, CHAN_WEAPON, sound_attack1, 1.0f, ATTN_NORM, 0.0f);
}

static void cyborg_hit_right(edict_t *self)
{
	if (!self->enemy || !self->enemy->inuse)
		return;

	if (fire_hit(self, { MELEE_DISTANCE, self->maxs[0], 8.0f }, irandom(CYBORG_MELEE_DAMAGE_MIN, CYBORG_MELEE_DAMAGE_MAX), CYBORG_MELEE_KICK))
		gi.sound(self, CHAN_WEAPON, sound_attack2, 1.0f, ATTN_NORM, 0.0f);
	else
		gi.sound(self, CHAN_WEAPON, sound_attack1, 1.0f, ATTN_NORM, 0.0f);
}

static void cyborg_hit_alt(edict_t *self)
{
	if (!self->enemy || !self->enemy->inuse)
		return;

	if (fire_hit(self, { MELEE_DISTANCE, self->maxs[0], 8.0f }, irandom(CYBORG_MELEE_DAMAGE_MIN, CYBORG_MELEE_DAMAGE_MAX), CYBORG_MELEE_KICK))
		gi.sound(self, CHAN_WEAPON, sound_attack3, 1.0f, ATTN_NORM, 0.0f);
	else
		gi.sound(self, CHAN_WEAPON, sound_attack1, 1.0f, ATTN_NORM, 0.0f);
}

MONSTERINFO_ATTACK(cyborg_attack) (edict_t *self) -> void
{
	bool clear_left = M_CheckClearShot(self, monster_flash_offset[CYBORG_MZ_LEFT]);
	bool clear_right = M_CheckClearShot(self, monster_flash_offset[CYBORG_MZ_RIGHT]);
	if (!clear_left && !clear_right)
		return;

	if (clear_left && !clear_right)
	{
		M_SetAnimation(self, &cyborg_move_attack3);
		return;
	}

	if (clear_right && !clear_left)
	{
		M_SetAnimation(self, &cyborg_move_attack2);
		return;
	}

	float r = frandom();

	if (r < 0.5f)
		M_SetAnimation(self, &cyborg_move_attack1);
	else if (r < 0.7f)
		M_SetAnimation(self, &cyborg_move_attack3);
	else
		M_SetAnimation(self, &cyborg_move_attack2);
}

MONSTERINFO_MELEE(cyborg_melee) (edict_t *self) -> void
{
	float r = frandom();

	if (r < 0.3f)
		M_SetAnimation(self, &cyborg_move_melee1);
	else if (frandom() < 0.7f || level.time < self->timestamp || !cyborg_can_backflip(self))
		M_SetAnimation(self, &cyborg_move_melee2);
	else
		M_SetAnimation(self, &cyborg_move_attack_backflip);
}

static void cyborg_jump_up(edict_t *self)
{
	vec3_t forward, up;
	AngleVectors(self->s.angles, forward, nullptr, up);
	self->s.origin[2] += 1.0f;
	self->groundentity = nullptr;
	self->velocity += (forward * 200.0f) + (up * 450.0f);
}

static void cyborg_jump_down(edict_t *self)
{
	vec3_t forward, up;
	AngleVectors(self->s.angles, forward, nullptr, up);
	self->s.origin[2] += 1.0f;
	self->groundentity = nullptr;
	self->velocity += (forward * 100.0f) + (up * 300.0f);
}

static void cyborg_jump_wait_land(edict_t *self)
{
	if (!monster_jump_finished(self) && self->groundentity == nullptr)
		self->monsterinfo.nextframe = self->s.frame;
	else
		self->monsterinfo.nextframe = self->s.frame + 1;
}

static void cyborg_jump_thud(edict_t *self)
{
	if (self->groundentity)
		gi.sound(self, CHAN_BODY, sound_thud, 1.0f, ATTN_NORM, 0.0f);
}

static void cyborg_jump_updown(edict_t *self, blocked_jump_result_t result)
{
	if (!self->enemy)
		return;

	if (result == blocked_jump_result_t::JUMP_JUMP_UP)
		M_SetAnimation(self, &cyborg_move_jump_up);
	else
		M_SetAnimation(self, &cyborg_move_jump_down);
}

MONSTERINFO_SIDESTEP(cyborg_sidestep) (edict_t *self) -> bool
{
	if (self->monsterinfo.active_move == &cyborg_move_attack1 ||
		self->monsterinfo.active_move == &cyborg_move_attack2 ||
		self->monsterinfo.active_move == &cyborg_move_attack3 ||
		self->monsterinfo.active_move == &cyborg_move_attack_backflip ||
		self->monsterinfo.active_move == &cyborg_move_pain1 ||
		self->monsterinfo.active_move == &cyborg_move_pain2 ||
		self->monsterinfo.active_move == &cyborg_move_pain2_end ||
		self->monsterinfo.active_move == &cyborg_move_move ||
		self->monsterinfo.active_move == &cyborg_move_melee1 ||
		self->monsterinfo.active_move == &cyborg_move_melee2 ||
		self->monsterinfo.active_move == &cyborg_move_jump_up ||
		self->monsterinfo.active_move == &cyborg_move_jump_down)
	{
		return false;
	}

	if (self->enemy && self->enemy->inuse && visible(self, self->enemy) &&
		range_to(self, self->enemy) <= 260.0f &&
		level.time >= self->timestamp &&
		cyborg_can_backflip(self) &&
		frandom() < 0.25f)
	{
		self->timestamp = level.time + random_time(4_sec, 6_sec);
		M_SetAnimation(self, &cyborg_move_attack_backflip);
		return false;
	}

	if (self->monsterinfo.active_move != &cyborg_move_run)
		M_SetAnimation(self, &cyborg_move_run);

	return true;
}

MONSTERINFO_BLOCKED(cyborg_blocked) (edict_t *self, float dist) -> bool
{
	if (!self->groundentity || (self->monsterinfo.aiflags & AI_DUCKED))
		return false;

	if (auto result = blocked_checkjump(self, dist); result != blocked_jump_result_t::NO_JUMP)
	{
		if (result != blocked_jump_result_t::JUMP_TURN)
			cyborg_jump_updown(self, result);
		return true;
	}

	if (blocked_checkplat(self, dist))
		return true;

	return false;
}

static bool cyborg_check_range(edict_t *self)
{
	edict_t *enemy = self->enemy;
	if (!enemy)
		return false;

	if (level.time < self->monsterinfo.attack_finished)
		return false;

	if (range_to(self, enemy) > RANGE_MID)
		return false;

	vec3_t delta = self->s.origin - enemy->s.origin;
	delta[2] = 0.0f;

	float dist = delta.length();
	if (!(self->monsterinfo.aiflags & AI_STAND_GROUND) && dist < CYBORG_RANGE_MIN)
		return false;

	if (!M_CheckClearShot(self, monster_flash_offset[CYBORG_MZ_LEFT]) &&
		!M_CheckClearShot(self, monster_flash_offset[CYBORG_MZ_RIGHT]))
		return false;

	if (frandom() < CYBORG_RANGE_SKIP_CHANCE)
		return false;

	return true;
}

MONSTERINFO_CHECKATTACK(cyborg_checkattack) (edict_t *self) -> bool
{
	if (!self->enemy || !self->enemy->inuse || self->enemy->health <= 0)
		return false;

	if (self->enemy->flags & FL_NOVISIBLE)
		return false;

	if (self->enemy->client &&
		self->enemy->client->invisible_time > level.time &&
		self->enemy->client->invisibility_fade_time <= level.time)
	{
		return false;
	}

	vec3_t spot1 = self->s.origin;
	spot1[2] += self->viewheight;

	trace_t tr;
	if (!self->enemy->client || self->enemy->solid)
	{
		vec3_t spot2 = self->enemy->s.origin;
		spot2[2] += self->enemy->viewheight;

		tr = gi.traceline(spot1, spot2, self,
			MASK_SOLID | CONTENTS_MONSTER | CONTENTS_PLAYER | CONTENTS_SLIME | CONTENTS_LAVA);
	}
	else
	{
		tr.ent = world;
		tr.fraction = 0.0f;
	}

	bool player_is_clear = !(self->monsterinfo.aiflags & AI_GOOD_GUY) && (tr.ent->svflags & SVF_PLAYER);
	if (!(self->hackflags & HACKFLAG_ATTACK_PLAYER) && tr.ent != self->enemy && !player_is_clear)
		return false;

	self->ideal_yaw = vectoyaw(self->enemy->s.origin - self->s.origin);

	if (range_to(self, self->enemy) <= RANGE_MELEE)
	{
		self->monsterinfo.attack_state = AS_MELEE;
		return true;
	}

	if (cyborg_check_range(self))
	{
		self->monsterinfo.attack_state = AS_MISSILE;
		return true;
	}

	return false;
}

PAIN(cyborg_pain) (edict_t *self, edict_t *other, float kick, int damage, const mod_t &mod) -> void
{
	(void) other;

	if (level.time < self->pain_debounce_time)
		return;

	self->pain_debounce_time = level.time + CYBORG_PAIN_COOLDOWN;

	const bool heavy_hit = damage >= 30 || kick >= 60.0f;
	const bool play_pain1 = frandom() < 0.33f || !heavy_hit;

	if (play_pain1)
		gi.sound(self, CHAN_VOICE, sound_pain1, 1.0f, ATTN_NORM, 0.0f);
	else
		gi.sound(self, CHAN_VOICE, sound_pain2, 1.0f, ATTN_NORM, 0.0f);

	if (!M_ShouldReactToPain(self, mod))
		return;

	if (!self->groundentity ||
		self->monsterinfo.active_move == &cyborg_move_pain2 ||
		self->monsterinfo.active_move == &cyborg_move_pain2_end ||
		self->monsterinfo.active_move == &cyborg_move_move)
		return;

	cyborg_clear_backflip(self);

	if (play_pain1)
		M_SetAnimation(self, &cyborg_move_pain1);
	else
		M_SetAnimation(self, &cyborg_move_pain2);
}

DIE(cyborg_die) (edict_t *self, edict_t *inflictor, edict_t *attacker, int damage, const vec3_t &point, const mod_t &mod) -> void
{
	(void) inflictor;
	(void) attacker;
	(void) point;

	cyborg_clear_backflip(self);
	if (!self->deadflag && self->maxs[2] < 0.0f)
		cyborg_prone_up(self);

	if (M_CheckGib(self, mod))
	{
		gi.sound(self, CHAN_VOICE, gi.soundindex("misc/udeath.wav"), 1.0f, ATTN_NORM, 0.0f);
		ThrowGibs(self, damage, cyborg_gibs);
		self->deadflag = true;
		return;
	}

	if (self->deadflag)
		return;

	gi.sound(self, CHAN_VOICE, sound_death, 1.0f, ATTN_NORM, 0.0f);
	self->deadflag = true;
	self->takedamage = true;

	float r = frandom();
	if (r < 0.33f)
		M_SetAnimation(self, &cyborg_move_death1);
	else if (r < 0.66f)
		M_SetAnimation(self, &cyborg_move_death2);
	else
		M_SetAnimation(self, &cyborg_move_death3);
}

static void cyborg_shrink(edict_t *self)
{
	self->maxs[2] = -20.0f;
	self->svflags |= SVF_DEADMONSTER;
	gi.linkentity(self);
	gi.sound(self, CHAN_BODY, sound_thud, 1.0f, ATTN_NORM, 0.0f);
}

static void cyborg_dead(edict_t *self)
{
	self->mins = { -32.0f, -32.0f, -38.0f };
	self->maxs = { 32.0f, 32.0f, -20.0f };
	monster_dead(self);
}

/*QUAKED monster_cyborg (1 .5 0) (-16 -16 -38) (16 16 27) Ambush Trigger_Spawn Sight Corpse
 */
void SP_monster_cyborg(edict_t *self)
{
	if (!M_AllowSpawn(self))
	{
		G_FreeEdict(self);
		return;
	}

	// Retail referenced cyborg/* clips that were never shipped; map to the
	// stock mutant/* equivalents they were cloned from and precache deatomizer assets.
	sound_attack1.assign("mutant/mutatck1.wav");
	sound_attack2.assign("mutant/mutatck2.wav");
	sound_attack3.assign("mutant/mutatck3.wav");
	sound_death.assign("mutant/mutdeth1.wav");
	sound_idle.assign("mutant/mutidle1.wav");
	sound_pain1.assign("mutant/mutpain1.wav");
	sound_pain2.assign("mutant/mutpain2.wav");
	sound_sight.assign("mutant/mutsght1.wav");
	sound_search.assign("mutant/mutsrch1.wav");
	sound_step1.assign("mutant/step1.wav");
	sound_step2.assign("mutant/step2.wav");
	sound_step3.assign("mutant/step3.wav");
	sound_thud.assign("mutant/thud1.wav");
	gi.modelindex("models/objects/deatom/tris.md2");
	gi.soundindex("deatom/dfire.wav");
	gi.soundindex("deatom/dfly.wav");
	gi.soundindex("deatom/dimpact.wav");

	self->s.modelindex = gi.modelindex("models/monsters/cyborg/tris.md2");
	PrecacheGibs(cyborg_gibs);
	self->mins = { -16.0f, -16.0f, -38.0f };
	self->maxs = { 16.0f, 16.0f, 27.0f };
	self->movetype = MOVETYPE_STEP;
	self->solid = SOLID_BBOX;

	self->health = 300 * st.health_multiplier;
	self->gib_health = -120;
	self->mass = 300;

	if (self->spawnflags.has(SPAWNFLAG_MONSTER_CORPSE))
	{
		float r = frandom();
		if (r < 0.33f)
			self->s.frame = CYBORG_FRAME_DEATH1_LAST;
		else if (r < 0.66f)
			self->s.frame = CYBORG_FRAME_DEATH2_LAST;
		else
			self->s.frame = CYBORG_FRAME_DEATH3_LAST;
		self->s.skinnum |= 1;
		self->health = -1;
		self->deadflag = true;
		self->mins = { -32.0f, -32.0f, -38.0f };
		self->maxs = { 32.0f, 32.0f, -20.0f };
		self->movetype = MOVETYPE_TOSS;
		self->svflags |= SVF_DEADMONSTER;
		self->nextthink = 0_ms;
		gi.linkentity(self);
		return;
	}

	self->pain = cyborg_pain;
	self->die = cyborg_die;

	self->monsterinfo.stand = cyborg_stand;
	self->monsterinfo.setskin = M_SetPainSkin;
	self->monsterinfo.walk = cyborg_walk;
	self->monsterinfo.run = cyborg_run;
	self->monsterinfo.dodge = M_MonsterDodge;
	self->monsterinfo.sidestep = cyborg_sidestep;
	self->monsterinfo.blocked = cyborg_blocked;
	self->monsterinfo.attack = cyborg_attack;
	self->monsterinfo.melee = cyborg_melee;
	self->monsterinfo.sight = cyborg_sight;
	self->monsterinfo.search = cyborg_search;
	self->monsterinfo.idle = cyborg_idle;
	self->monsterinfo.checkattack = cyborg_checkattack;
	self->monsterinfo.can_jump = true;
	self->monsterinfo.drop_height = 256;
	self->monsterinfo.jump_height = 68;

	gi.linkentity(self);

	M_SetAnimation(self, &cyborg_move_stand);
	self->monsterinfo.scale = MODEL_SCALE;

	walkmonster_start(self);
}
