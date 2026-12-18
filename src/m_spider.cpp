// Copyright (c) ZeniMax Media Inc.
// Licensed under the GNU General Public License 2.0.

#include "g_local.h"
#include "m_flash.h"

namespace
{
	constexpr float MODEL_SCALE = 1.0f;
	constexpr std::initializer_list<gib_def_t> spider_gibs = {
		{ 2, "models/objects/gibs/sm_meat/tris.md2" },
		{ 2, "models/objects/gibs/sm_metal/tris.md2", GIB_METALLIC },
		{ 4, "models/monsters/spider/gibs/leg.md2", GIB_METALLIC | GIB_UPRIGHT },
		{ "models/monsters/spider/gibs/pelvis.md2", GIB_METALLIC },
		{ "models/monsters/spider/gibs/larm.md2", GIB_METALLIC | GIB_UPRIGHT },
		{ "models/monsters/spider/gibs/rarm.md2", GIB_METALLIC | GIB_UPRIGHT },
		{ "models/monsters/spider/gibs/chest.md2" },
		{ "models/monsters/spider/gibs/head.md2", GIB_HEAD }
	};

	constexpr int SPIDER_FRAME_STAND_START = 0;
	constexpr int SPIDER_FRAME_STAND_END = 54;
	constexpr int SPIDER_FRAME_WALK_START = 55;
	constexpr int SPIDER_FRAME_WALK_END = 64;
	constexpr int SPIDER_FRAME_RUN1_START = 65;
	constexpr int SPIDER_FRAME_RUN1_END = 74;
	constexpr int SPIDER_FRAME_RUN2_START = 75;
	constexpr int SPIDER_FRAME_RUN2_END = 80;
	constexpr int SPIDER_FRAME_ATTACK_LEFT_START = 81;
	constexpr int SPIDER_FRAME_ATTACK_LEFT_END = 85;
	constexpr int SPIDER_FRAME_ATTACK_RIGHT_START = 86;
	constexpr int SPIDER_FRAME_ATTACK_RIGHT_END = 90;
	constexpr int SPIDER_FRAME_ATTACK_DUAL_START = 91;
	constexpr int SPIDER_FRAME_ATTACK_DUAL_END = 98;
	constexpr int SPIDER_FRAME_MELEE_PRIMARY_START = 99;
	constexpr int SPIDER_FRAME_MELEE_PRIMARY_END = 103;
	constexpr int SPIDER_FRAME_MELEE_SECONDARY_START = 104;
	constexpr int SPIDER_FRAME_MELEE_SECONDARY_END = 110;
	constexpr int SPIDER_FRAME_PAIN1_START = 111;
	constexpr int SPIDER_FRAME_PAIN1_END = 116;
	constexpr int SPIDER_FRAME_PAIN2_START = 117;
	constexpr int SPIDER_FRAME_PAIN2_END = 124;
	constexpr int SPIDER_FRAME_DEATH1_START = 125;
	constexpr int SPIDER_FRAME_DEATH1_END = 144;
	constexpr int SPIDER_FRAME_DEATH2_START = 145;
	constexpr int SPIDER_FRAME_DEATH2_END = 164;

	constexpr int SPIDER_ROCKET_DAMAGE = 50;
	constexpr int SPIDER_ROCKET_SPEED = 500;
	constexpr int SPIDER_MELEE_KICK = 300;
	constexpr int SPIDER_CHARGE_DAMAGE_BASE = 40;
	constexpr int SPIDER_CHARGE_DAMAGE_MAX = 50;
	constexpr float SPIDER_CHARGE_IMPACT_SPEED = 400.0f;
	constexpr float SPIDER_CHARGE_SPEED = 500.0f;
	constexpr float SPIDER_CHARGE_Z_SPEED = 250.0f;
	constexpr float SPIDER_ATTACK_MIN_RANGE = 112.0f;
	constexpr spawnflags_t SPAWNFLAG_SPIDER_CORPSE = SPAWNFLAG_MONSTER_CORPSE;

	constexpr monster_muzzleflash_id_t SPIDER_MZ_LEFT = MZ2_SPIDER_ROCKET_LEFT;
	constexpr monster_muzzleflash_id_t SPIDER_MZ_RIGHT = MZ2_SPIDER_ROCKET_RIGHT;

	cached_soundindex sound_step;
	cached_soundindex sound_pain1;
	cached_soundindex sound_pain2;
	cached_soundindex sound_death;
	cached_soundindex sound_sight;
	cached_soundindex sound_search;
	cached_soundindex sound_idle;
	cached_soundindex sound_melee1;
	cached_soundindex sound_melee2;
	cached_soundindex sound_melee3;
}

void spider_idle(edict_t *self);
void spider_search(edict_t *self);
void spider_sight(edict_t *self, edict_t *other);
void spider_melee_swing(edict_t *self);
void spider_stand(edict_t *self);
void spider_walk(edict_t *self);
void spider_charge_start(edict_t *self);
void spider_charge_end(edict_t *self);
void spider_run(edict_t *self);
void spider_melee_hit(edict_t *self);
void spider_melee(edict_t *self);
void spider_rocket_left(edict_t *self);
void spider_rocket_right(edict_t *self);
void spider_attack(edict_t *self);
void spider_dead(edict_t *self);
bool spider_checkattack(edict_t *self);
bool spider_blocked(edict_t *self, float dist);
void spider_charge_touch(edict_t *self, edict_t *other, const trace_t &tr, bool other_touching_self);
static void spider_jump_up(edict_t *self);
static void spider_jump_down(edict_t *self);
static void spider_jump_wait_land(edict_t *self);
static void spider_jump_thud(edict_t *self);
static void spider_footstep(edict_t *self);
static void spider_shrink(edict_t *self);

mframe_t spider_frames_stand[] = {
	{ ai_stand }, { ai_stand }, { ai_stand }, { ai_stand }, { ai_stand },
	{ ai_stand }, { ai_stand }, { ai_stand }, { ai_stand }, { ai_stand },
	{ ai_stand }, { ai_stand }, { ai_stand }, { ai_stand }, { ai_stand },
	{ ai_stand }, { ai_stand }, { ai_stand }, { ai_stand }, { ai_stand },
	{ ai_stand }, { ai_stand }, { ai_stand }, { ai_stand }, { ai_stand },
	{ ai_stand }, { ai_stand }, { ai_stand }, { ai_stand }, { ai_stand },
	{ ai_stand }, { ai_stand }, { ai_stand }, { ai_stand }, { ai_stand },
	{ ai_stand }, { ai_stand }, { ai_stand }, { ai_stand }, { ai_stand },
	{ ai_stand }, { ai_stand }, { ai_stand }, { ai_stand }, { ai_stand },
	{ ai_stand }, { ai_stand }, { ai_stand }, { ai_stand }, { ai_stand },
	{ ai_stand }, { ai_stand }, { ai_stand }, { ai_stand }, { ai_stand }
};
MMOVE_T(spider_move_stand) = { SPIDER_FRAME_STAND_START, SPIDER_FRAME_STAND_END, spider_frames_stand, nullptr };

mframe_t spider_frames_walk[] = {
	{ ai_walk, 0.0f }, { ai_walk, 4.0f }, { ai_walk, 6.0f, spider_footstep }, { ai_walk, 4.0f }, { ai_walk, 2.0f },
	{ ai_walk, 0.0f }, { ai_walk, 4.0f }, { ai_walk, 6.0f, spider_footstep }, { ai_walk, 4.0f }, { ai_walk, 2.0f }
};
MMOVE_T(spider_move_walk) = { SPIDER_FRAME_WALK_START, SPIDER_FRAME_WALK_END, spider_frames_walk, nullptr };

mframe_t spider_frames_run1[] = {
	{ ai_charge, 0.0f }, { ai_charge, 0.0f }, { ai_charge, 0.0f, spider_charge_start }, { ai_charge, 0.0f }, { ai_charge, 0.0f },
	{ ai_charge, 0.0f }, { ai_charge, 0.0f }, { ai_charge, 0.0f, spider_charge_end }, { ai_charge, 0.0f }, { ai_charge, 0.0f }
};
MMOVE_T(spider_move_run1) = { SPIDER_FRAME_RUN1_START, SPIDER_FRAME_RUN1_END, spider_frames_run1, spider_run };

mframe_t spider_frames_run2[] = {
	{ ai_run, 16.0f }, { ai_run, 16.0f, spider_footstep }, { ai_run, 16.0f },
	{ ai_run, 16.0f }, { ai_run, 16.0f, spider_footstep }, { ai_run, 16.0f }
};
MMOVE_T(spider_move_run2) = { SPIDER_FRAME_RUN2_START, SPIDER_FRAME_RUN2_END, spider_frames_run2, nullptr };

mframe_t spider_frames_jump_up[] = {
	{ ai_move, -4.0f },
	{ ai_move, 0.0f, spider_jump_up },
	{ ai_move },
	{ ai_move },
	{ ai_move, 0.0f, spider_jump_wait_land },
	{ ai_move },
	{ ai_move, 0.0f, spider_jump_thud },
	{ ai_move }
};
MMOVE_T(spider_move_jump_up) = { SPIDER_FRAME_RUN1_START + 1, SPIDER_FRAME_RUN1_START + 8, spider_frames_jump_up, spider_run };

mframe_t spider_frames_jump_down[] = {
	{ ai_move },
	{ ai_move, 0.0f, spider_jump_down },
	{ ai_move },
	{ ai_move },
	{ ai_move, 0.0f, spider_jump_wait_land },
	{ ai_move },
	{ ai_move, 0.0f, spider_jump_thud },
	{ ai_move }
};
MMOVE_T(spider_move_jump_down) = { SPIDER_FRAME_RUN1_START + 1, SPIDER_FRAME_RUN1_START + 8, spider_frames_jump_down, spider_run };

mframe_t spider_frames_attack_left[] = {
	{ ai_charge, 0.0f }, { ai_charge, 0.0f }, { ai_charge, 0.0f, spider_rocket_left }, { ai_charge, 0.0f }, { ai_charge, 0.0f }
};
MMOVE_T(spider_move_attack_left) = { SPIDER_FRAME_ATTACK_LEFT_START, SPIDER_FRAME_ATTACK_LEFT_END, spider_frames_attack_left, spider_run };

mframe_t spider_frames_attack_right[] = {
	{ ai_charge, 0.0f }, { ai_charge, 0.0f }, { ai_charge, 0.0f, spider_rocket_right }, { ai_charge, 0.0f }, { ai_charge, 0.0f }
};
MMOVE_T(spider_move_attack_right) = { SPIDER_FRAME_ATTACK_RIGHT_START, SPIDER_FRAME_ATTACK_RIGHT_END, spider_frames_attack_right, spider_run };

mframe_t spider_frames_attack_dual[] = {
	{ ai_charge, 0.0f }, { ai_charge, 0.0f, spider_rocket_left }, { ai_charge, 0.0f }, { ai_charge, 0.0f },
	{ ai_charge, 0.0f }, { ai_charge, 0.0f, spider_rocket_right }, { ai_charge, 0.0f }, { ai_charge, 0.0f }
};
MMOVE_T(spider_move_attack_dual) = { SPIDER_FRAME_ATTACK_DUAL_START, SPIDER_FRAME_ATTACK_DUAL_END, spider_frames_attack_dual, spider_run };

mframe_t spider_frames_melee_primary[] = {
	{ ai_charge, 0.0f }, { ai_charge, 0.0f }, { ai_charge, 0.0f }, { ai_charge, 0.0f, spider_melee_swing }, { ai_charge, 0.0f, spider_melee_hit }
};
MMOVE_T(spider_move_melee_primary) = { SPIDER_FRAME_MELEE_PRIMARY_START, SPIDER_FRAME_MELEE_PRIMARY_END, spider_frames_melee_primary, spider_run };

mframe_t spider_frames_melee_secondary[] = {
	{ ai_charge, 0.0f }, { ai_charge, 0.0f }, { ai_charge, 0.0f }, { ai_charge, 0.0f },
	{ ai_charge, 0.0f, spider_melee_swing }, { ai_charge, 0.0f, spider_melee_hit }, { ai_charge, 0.0f, spider_melee_hit }
};
MMOVE_T(spider_move_melee_secondary) = { SPIDER_FRAME_MELEE_SECONDARY_START, SPIDER_FRAME_MELEE_SECONDARY_END, spider_frames_melee_secondary, spider_run };

mframe_t spider_frames_pain1[] = {
	{ ai_move }, { ai_move }, { ai_move }, { ai_move }, { ai_move }, { ai_move }
};
MMOVE_T(spider_move_pain1) = { SPIDER_FRAME_PAIN1_START, SPIDER_FRAME_PAIN1_END, spider_frames_pain1, spider_run };

mframe_t spider_frames_pain2[] = {
	{ ai_move, -16.0f }, { ai_move, -32.0f }, { ai_move, -8.0f }, { ai_move, 0.0f },
	{ ai_move, 0.0f }, { ai_move, 0.0f }, { ai_move, 0.0f }, { ai_move, 0.0f }
};
MMOVE_T(spider_move_pain2) = { SPIDER_FRAME_PAIN2_START, SPIDER_FRAME_PAIN2_END, spider_frames_pain2, spider_run };

mframe_t spider_frames_death1[] = {
	{ ai_move, -8.0f }, { ai_move, -4.0f }, { ai_move, -2.0f }, { ai_move, 0.0f }, { ai_move, 0.0f },
	{ ai_move, -2.0f }, { ai_move, -6.0f }, { ai_move, -4.0f }, { ai_move, 0.0f }, { ai_move, 4.0f },
	{ ai_move, 6.0f }, { ai_move, 4.0f }, { ai_move, 0.0f }, { ai_move, 0.0f }, { ai_move, 0.0f },
	{ ai_move, 0.0f }, { ai_move, 0.0f, spider_shrink }, { ai_move, 0.0f }, { ai_move, 0.0f }, { ai_move, 0.0f }
};
MMOVE_T(spider_move_death1) = { SPIDER_FRAME_DEATH1_START, SPIDER_FRAME_DEATH1_END, spider_frames_death1, spider_dead };

mframe_t spider_frames_death2[] = {
	{ ai_move, -24.0f }, { ai_move, -22.0f }, { ai_move, -20.0f }, { ai_move, -18.0f }, { ai_move, -16.0f },
	{ ai_move, -16.0f }, { ai_move, -16.0f }, { ai_move, -16.0f }, { ai_move, -16.0f }, { ai_move, -4.0f },
	{ ai_move, -12.0f }, { ai_move, -8.0f }, { ai_move, 0.0f, spider_shrink }, { ai_move, 0.0f }, { ai_move, 0.0f },
	{ ai_move, 0.0f }, { ai_move, 0.0f }, { ai_move, 0.0f }, { ai_move, 0.0f }, { ai_move, 0.0f }
};
MMOVE_T(spider_move_death2) = { SPIDER_FRAME_DEATH2_START, SPIDER_FRAME_DEATH2_END, spider_frames_death2, spider_dead };

MONSTERINFO_IDLE(spider_idle) (edict_t *self) -> void
{
	gi.sound(self, CHAN_VOICE, sound_idle, 1.0f, ATTN_IDLE, 0.0f);
}

MONSTERINFO_SEARCH(spider_search) (edict_t *self) -> void
{
	gi.sound(self, CHAN_VOICE, sound_search, 1.0f, ATTN_NORM, 0.0f);
}

MONSTERINFO_SIGHT(spider_sight) (edict_t *self, edict_t *other) -> void
{
	(void) other;

	gi.sound(self, CHAN_VOICE, sound_sight, 1.0f, ATTN_NORM, 0.0f);
}

void spider_melee_swing(edict_t *self)
{
	gi.sound(self, CHAN_WEAPON, sound_melee1, 1.0f, ATTN_NORM, 0.0f);
}

MONSTERINFO_STAND(spider_stand) (edict_t *self) -> void
{
	M_SetAnimation(self, &spider_move_stand);
}

MONSTERINFO_WALK(spider_walk) (edict_t *self) -> void
{
	M_SetAnimation(self, &spider_move_walk);
}

static void spider_clear_leap(edict_t *self)
{
	self->monsterinfo.aiflags &= ~AI_DUCKED;
	self->touch = nullptr;
	self->style = 0;
}

static bool spider_can_leap(edict_t *self)
{
	if (!self->groundentity || !self->enemy || !self->enemy->inuse || self->enemy->health <= 0)
		return false;

	if (!visible(self, self->enemy) || !infront(self, self->enemy))
		return false;

	if (self->absmin[2] + 96.0f < self->enemy->absmin[2])
		return false;

	vec3_t delta = self->enemy->s.origin - self->s.origin;
	delta[2] = 0.0f;
	float dist = delta.length();
	if (dist < 140.0f || dist > 360.0f)
		return false;

	vec3_t forward;
	AngleVectors(self->s.angles, forward, nullptr, nullptr);
	vec3_t probe_end = self->s.origin + (forward * 96.0f) + vec3_t { 0.0f, 0.0f, 16.0f };
	trace_t tr = gi.trace(self->s.origin + vec3_t { 0.0f, 0.0f, 16.0f }, self->mins, self->maxs, probe_end, self, MASK_MONSTERSOLID);
	return tr.fraction >= 0.75f || tr.ent == self->enemy;
}

TOUCH(spider_charge_touch) (edict_t *self, edict_t *other, const trace_t &tr, bool other_touching_self) -> void
{
	(void) tr;
	(void) other_touching_self;

	if (self->health <= 0)
	{
		spider_clear_leap(self);
		return;
	}

	if (self->style == 1 && other->takedamage && self->velocity.length() > SPIDER_CHARGE_IMPACT_SPEED)
	{
		vec3_t dir = self->velocity;
		dir.normalize();

		vec3_t point = self->s.origin + (dir * self->maxs[0]);
		int damage = irandom(SPIDER_CHARGE_DAMAGE_BASE, SPIDER_CHARGE_DAMAGE_MAX);
		T_Damage(other, self, self, self->velocity, point, dir, damage, damage, DAMAGE_NONE, MOD_UNKNOWN);
		self->style = 0;
	}

	if (!M_CheckBottom(self))
	{
		if (self->groundentity)
		{
			self->monsterinfo.nextframe = SPIDER_FRAME_RUN1_START + 1;
			self->touch = nullptr;
		}
		return;
	}

	self->touch = nullptr;
}

void spider_charge_start(edict_t *self)
{
	vec3_t forward;

	gi.sound(self, CHAN_VOICE, sound_sight, 1.0f, ATTN_NORM, 0.0f);

	AngleVectors(self->s.angles, forward, nullptr, nullptr);
	self->s.origin[2] += 1.0f;
	self->velocity = forward * SPIDER_CHARGE_SPEED;
	self->velocity[2] = SPIDER_CHARGE_Z_SPEED;
	self->groundentity = nullptr;
	self->monsterinfo.aiflags |= AI_DUCKED;
	self->style = 1;
	self->touch = spider_charge_touch;
	self->monsterinfo.attack_finished = level.time + 3_sec;
	self->timestamp = max(self->timestamp, level.time + random_time(3_sec, 5_sec));
}

void spider_charge_end(edict_t *self)
{
	monster_jump_finished(self);

	if (self->groundentity)
	{
		gi.sound(self, CHAN_WEAPON, sound_step, 1.0f, ATTN_NORM, 0.0f);
		self->monsterinfo.attack_finished = 0_ms;
		spider_clear_leap(self);

		if (self->enemy && self->enemy->inuse && self->enemy->health > 0 &&
			range_to(self, self->enemy) <= RANGE_MELEE * 2.0f)
		{
			spider_melee(self);
		}
		return;
	}

	if (level.time > self->monsterinfo.attack_finished)
	{
		self->monsterinfo.attack_finished = 0_ms;
		spider_clear_leap(self);
	}
	else
	{
		self->monsterinfo.nextframe = SPIDER_FRAME_RUN1_START + 7;
	}
}

MONSTERINFO_RUN(spider_run) (edict_t *self) -> void
{
	if (self->groundentity)
		spider_clear_leap(self);

	if (self->monsterinfo.aiflags & AI_STAND_GROUND)
	{
		M_SetAnimation(self, &spider_move_stand);
		return;
	}

	M_SetAnimation(self, &spider_move_run2);
}

static void spider_footstep(edict_t *self)
{
	if (!self->groundentity)
		return;

	float vol = (self->monsterinfo.active_move == &spider_move_walk) ? 0.5f : 0.7f;
	gi.sound(self, CHAN_BODY, sound_step, vol, ATTN_NORM, 0.0f);
}

static void spider_jump_up(edict_t *self)
{
	vec3_t forward, up;
	AngleVectors(self->s.angles, forward, nullptr, up);
	self->s.origin[2] += 1.0f;
	self->groundentity = nullptr;
	self->velocity += (forward * 200.0f) + (up * 450.0f);
}

static void spider_jump_down(edict_t *self)
{
	vec3_t forward, up;
	AngleVectors(self->s.angles, forward, nullptr, up);
	self->s.origin[2] += 1.0f;
	self->groundentity = nullptr;
	self->velocity += (forward * 100.0f) + (up * 300.0f);
}

static void spider_jump_wait_land(edict_t *self)
{
	if (!monster_jump_finished(self) && self->groundentity == nullptr)
		self->monsterinfo.nextframe = self->s.frame;
	else
		self->monsterinfo.nextframe = self->s.frame + 1;
}

static void spider_jump_thud(edict_t *self)
{
	if (self->groundentity)
		gi.sound(self, CHAN_BODY, sound_step, 1.0f, ATTN_NORM, 0.0f);
}

static void spider_jump_updown(edict_t *self, blocked_jump_result_t result)
{
	if (!self->enemy)
		return;

	if (result == blocked_jump_result_t::JUMP_JUMP_UP)
		M_SetAnimation(self, &spider_move_jump_up);
	else
		M_SetAnimation(self, &spider_move_jump_down);
}

MONSTERINFO_BLOCKED(spider_blocked) (edict_t *self, float dist) -> bool
{
	if (!self->groundentity || (self->monsterinfo.aiflags & AI_DUCKED))
		return false;

	if (auto result = blocked_checkjump(self, dist); result != blocked_jump_result_t::NO_JUMP)
	{
		if (result != blocked_jump_result_t::JUMP_TURN)
			spider_jump_updown(self, result);
		return true;
	}

	if (blocked_checkplat(self, dist))
		return true;

	return false;
}

void spider_melee_hit(edict_t *self)
{
	if (!self->enemy || !self->enemy->inuse)
		return;

	int damage = irandom(20, 25);

	if (fire_hit(self, { MELEE_DISTANCE, self->mins[0], -4.0f }, damage, SPIDER_MELEE_KICK))
	{
		gi.sound(self, CHAN_AUTO, sound_melee2, 1.0f, ATTN_NORM, 0.0f);
		return;
	}

	gi.sound(self, CHAN_AUTO, sound_melee3, 1.0f, ATTN_NORM, 0.0f);
}

MONSTERINFO_MELEE(spider_melee) (edict_t *self) -> void
{
	if (g_debug_monster_paths->integer)
		gi.Com_Print("spider_melee\n");

	if (frandom() < 0.5f)
		M_SetAnimation(self, &spider_move_melee_primary);
	else
		M_SetAnimation(self, &spider_move_melee_secondary);
}

void spider_rocket_left(edict_t *self)
{
	if (self->enemy && self->enemy->inuse && !M_CheckClearShot(self, monster_flash_offset[SPIDER_MZ_LEFT]))
		return;

	vec3_t forward, right;
	AngleVectors(self->s.angles, forward, right, nullptr);

	vec3_t start = M_ProjectFlashSource(self, monster_flash_offset[SPIDER_MZ_LEFT], forward, right);
	vec3_t dir;

	if (self->enemy && self->enemy->inuse && visible(self, self->enemy))
	{
		if (frandom() < 0.2f + (skill->integer * 0.15f))
		{
			PredictAim(self, self->enemy, start, SPIDER_ROCKET_SPEED, true, 0.0f, &dir, &self->pos1);
		}
		else
		{
			self->pos1 = self->enemy->s.origin;
			self->pos1[2] += self->enemy->viewheight;
			dir = (self->pos1 - start).normalized();
		}
	}
	else
	{
		dir = (self->pos1 - start).normalized();
	}

	monster_fire_rocket(self, start, dir, SPIDER_ROCKET_DAMAGE, SPIDER_ROCKET_SPEED, MZ2_CHICK_ROCKET_1);
}

void spider_rocket_right(edict_t *self)
{
	if (self->enemy && self->enemy->inuse && !M_CheckClearShot(self, monster_flash_offset[SPIDER_MZ_RIGHT]))
		return;

	vec3_t forward, right;
	AngleVectors(self->s.angles, forward, right, nullptr);

	vec3_t start = M_ProjectFlashSource(self, monster_flash_offset[SPIDER_MZ_RIGHT], forward, right);
	vec3_t dir;

	if (self->enemy && self->enemy->inuse && visible(self, self->enemy))
	{
		if (frandom() < 0.2f + (skill->integer * 0.15f))
		{
			PredictAim(self, self->enemy, start, SPIDER_ROCKET_SPEED, true, 0.0f, &dir, &self->pos1);
		}
		else
		{
			self->pos1 = self->enemy->s.origin;
			self->pos1[2] += self->enemy->viewheight;
			dir = (self->pos1 - start).normalized();
		}
	}
	else
	{
		dir = (self->pos1 - start).normalized();
	}

	monster_fire_rocket(self, start, dir, SPIDER_ROCKET_DAMAGE, SPIDER_ROCKET_SPEED, MZ2_CHICK_ROCKET_1);
}

MONSTERINFO_ATTACK(spider_attack) (edict_t *self) -> void
{
	if (!self->enemy || !self->enemy->inuse)
		return;

	if (self->style == 2)
	{
		self->style = 0;
		if (!(self->monsterinfo.aiflags & AI_STAND_GROUND) &&
			level.time >= self->timestamp &&
			spider_can_leap(self))
		{
			self->timestamp = level.time + random_time(3_sec, 5_sec);
			M_SetAnimation(self, &spider_move_run1);
			return;
		}
	}

	if ((self->s.origin - self->enemy->s.origin).length() <= SPIDER_ATTACK_MIN_RANGE)
		return;

	bool clear_left = M_CheckClearShot(self, monster_flash_offset[SPIDER_MZ_LEFT]);
	bool clear_right = M_CheckClearShot(self, monster_flash_offset[SPIDER_MZ_RIGHT]);
	if (!clear_left && !clear_right)
		return;

	self->pos1 = self->enemy->s.origin;
	self->pos1[2] += self->enemy->viewheight;

	if (clear_left && !clear_right)
	{
		M_SetAnimation(self, &spider_move_attack_left);
		return;
	}

	if (clear_right && !clear_left)
	{
		M_SetAnimation(self, &spider_move_attack_right);
		return;
	}

	float r = frandom();

	if (r < 0.33f)
		M_SetAnimation(self, &spider_move_attack_left);
	else if (r < 0.66f)
		M_SetAnimation(self, &spider_move_attack_right);
	else
		M_SetAnimation(self, &spider_move_attack_dual);
}

PAIN(spider_pain) (edict_t *self, edict_t *other, float kick, int damage, const mod_t &mod) -> void
{
	(void) other;
	(void) kick;

	if (level.time < self->pain_debounce_time)
		return;

	self->pain_debounce_time = level.time + 3_sec;

	int32_t sound_id = (frandom() >= 0.5f) ? (int32_t) sound_pain2 : (int32_t) sound_pain1;
	gi.sound(self, CHAN_VOICE, sound_id, 1.0f, ATTN_NORM, 0.0f);

	if (!M_ShouldReactToPain(self, mod))
		return;

	if (!self->groundentity)
		return;

	spider_clear_leap(self);

	if (damage < 10)
	{
		if (frandom() < 0.2f)
			M_SetAnimation(self, &spider_move_pain1);
		return;
	}

	if (damage < 50)
	{
		if (frandom() < 0.5f)
			M_SetAnimation(self, frandom() < 0.5f ? &spider_move_pain1 : &spider_move_pain2);
		return;
	}

	M_SetAnimation(self, &spider_move_pain2);
}

static void spider_shrink(edict_t *self)
{
	self->maxs[2] = 0.0f;
	self->svflags |= SVF_DEADMONSTER;
	gi.linkentity(self);
	gi.sound(self, CHAN_BODY, sound_step, 1.0f, ATTN_NORM, 0.0f);
}

void spider_dead(edict_t *self)
{
	self->mins = { -32.0f, -32.0f, -30.0f };
	self->maxs = { 32.0f, 32.0f, 0.0f };
	monster_dead(self);
}

DIE(spider_die) (edict_t *self, edict_t *inflictor, edict_t *attacker, int damage, const vec3_t &point, const mod_t &mod) -> void
{
	(void) inflictor;
	(void) attacker;
	(void) point;

	spider_clear_leap(self);

	if (M_CheckGib(self, mod))
	{
		gi.sound(self, CHAN_VOICE, gi.soundindex("misc/udeath.wav"), 1.0f, ATTN_NORM, 0.0f);
		ThrowGibs(self, damage, spider_gibs);
		self->deadflag = true;
		return;
	}

	if (self->deadflag)
		return;

	gi.sound(self, CHAN_VOICE, sound_death, 1.0f, ATTN_NORM, 0.0f);
	self->deadflag = true;
	self->takedamage = true;

	if (frandom() < 0.5f)
		M_SetAnimation(self, &spider_move_death1);
	else
		M_SetAnimation(self, &spider_move_death2);
}

MONSTERINFO_CHECKATTACK(spider_checkattack) (edict_t *self) -> bool
{
	if (!self->enemy || !self->enemy->inuse)
		return false;

	if (self->enemy->flags & FL_NOVISIBLE)
		return false;

	if (self->enemy->health > 0)
	{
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
	}

	float enemy_range = range_to(self, self->enemy);
	vec3_t temp = self->enemy->s.origin - self->s.origin;
	self->ideal_yaw = vectoyaw(temp);

	if (enemy_range <= RANGE_MELEE)
	{
		self->monsterinfo.attack_state = self->monsterinfo.melee ? AS_MELEE : AS_MISSILE;
		return true;
	}

	if (!self->monsterinfo.attack)
		return false;

	if (level.time < self->monsterinfo.attack_finished)
		return false;

	if (enemy_range > RANGE_MID)
		return false;

	bool can_leap = !(self->monsterinfo.aiflags & AI_STAND_GROUND) &&
		level.time >= self->timestamp &&
		spider_can_leap(self);

	bool can_rocket = (self->s.origin - self->enemy->s.origin).length() > SPIDER_ATTACK_MIN_RANGE &&
		(M_CheckClearShot(self, monster_flash_offset[SPIDER_MZ_LEFT]) ||
			M_CheckClearShot(self, monster_flash_offset[SPIDER_MZ_RIGHT]));

	if (!can_leap && !can_rocket)
		return false;

	if (can_leap && (!can_rocket || frandom() < 0.35f))
	{
		self->style = 2;
		self->monsterinfo.attack_state = AS_MISSILE;
		self->monsterinfo.attack_finished = level.time + random_time(1.5_sec, 2.5_sec);
		return true;
	}

	if (!can_rocket)
		return false;

	float chance = (self->monsterinfo.aiflags & AI_STAND_GROUND) ? 0.4f : 0.8f;
	if (frandom() < chance)
	{
		self->style = 0;
		self->monsterinfo.attack_state = AS_MISSILE;
		self->monsterinfo.attack_finished = level.time + random_time(2_sec);
		return true;
	}

	return false;
}

/*QUAKED monster_spider (1 .5 0) (-32 -32 -35) (32 32 32) Ambush Trigger_Spawn Sight Corpse
 */
void SP_monster_spider(edict_t *self)
{
	if ( !M_AllowSpawn( self ) ) {
		G_FreeEdict( self );
		return;
	}

	sound_melee1.assign("gladiator/melee1.wav");
	sound_melee2.assign("gladiator/melee2.wav");
	sound_melee3.assign("gladiator/melee3.wav");
	sound_step.assign("mutant/thud1.wav");
	gi.soundindex("mutant/mutsght1.wav");
	sound_pain1.assign("gladiator/pain.wav");
	sound_pain2.assign("gladiator/gldpain2.wav");
	sound_death.assign("gladiator/glddeth2.wav");
	sound_idle.assign("gladiator/gldidle1.wav");
	sound_search.assign("gladiator/gldsrch1.wav");
	sound_sight.assign("spider/sight.wav");

	self->movetype = MOVETYPE_STEP;
	self->solid = SOLID_BBOX;
	self->s.modelindex = gi.modelindex("models/monsters/spider/tris.md2");
	PrecacheGibs(spider_gibs);
	self->mins = { -32.0f, -32.0f, -35.0f };
	self->maxs = { 32.0f, 32.0f, 32.0f };

	self->health = 400 * st.health_multiplier;
	self->gib_health = -175;
	self->mass = 400;

	if (self->spawnflags.has(SPAWNFLAG_SPIDER_CORPSE))
	{
		self->s.skinnum |= 1;
		self->health = -1;
		self->deadflag = true;
		self->svflags |= SVF_DEADMONSTER;
		self->movetype = MOVETYPE_TOSS;
		self->mins = { -32.0f, -32.0f, -30.0f };
		self->maxs = { 32.0f, 32.0f, 0.0f };
		self->nextthink = 0_ms;
		gi.linkentity(self);
		return;
	}

	self->pain = spider_pain;
	self->die = spider_die;

	self->monsterinfo.stand = spider_stand;
	self->monsterinfo.setskin = M_SetPainSkin;
	self->monsterinfo.idle = spider_idle;
	self->monsterinfo.search = spider_search;
	self->monsterinfo.walk = spider_walk;
	self->monsterinfo.run = spider_run;
	self->monsterinfo.dodge = nullptr;
	self->monsterinfo.attack = spider_attack;
	self->monsterinfo.melee = spider_melee;
	self->monsterinfo.sight = spider_sight;
	self->monsterinfo.scale = MODEL_SCALE;
	self->monsterinfo.checkattack = spider_checkattack;
	self->monsterinfo.blocked = spider_blocked;
	self->monsterinfo.can_jump = true;
	self->monsterinfo.drop_height = 256;
	self->monsterinfo.jump_height = 68;

	gi.linkentity(self);

	M_SetAnimation(self, &spider_move_stand);
	walkmonster_start(self);
}
