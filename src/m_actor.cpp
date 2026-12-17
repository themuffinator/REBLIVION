// Copyright (c) ZeniMax Media Inc.
// Licensed under the GNU General Public License 2.0.
// g_actor.c

#include "g_local.h"
#include "m_flash.h"

constexpr const char *actor_names[] = {
	"Hellrot",
	"Tokay",
	"Killme",
	"Disruptor",
	"Adrianator",
	"Rambear",
	"Titus",
	"Bitterman"
};

static const char *Actor_FallbackName(edict_t *self)
{
	if (!self || self < g_edicts)
		return actor_names[0];

	return actor_names[(self - g_edicts) % q_countof(actor_names)];
}

constexpr gtime_t ACTOR_IDLE_PAUSE = gtime_t::from_sec(100000000.0);
constexpr float MODEL_SCALE = 1.0f;
constexpr int32_t ACTOR_PLAYER_SKIN_SLOT = MAX_CLIENTS - 4;
constexpr const char *ACTOR_PLAYER_SKIN = "actor\\male/grunt";
constexpr const char *ACTOR_PLAYER_WEAPON_MODEL = "players/male/w_machinegun.md2";
constexpr spawnflags_t ACTOR_DOOR_FLAG_NOMONSTER = 8_spawnflag;

static cached_soundindex sound_pain100_1;
static cached_soundindex sound_pain100_2;
static cached_soundindex sound_pain75_1;
static cached_soundindex sound_pain75_2;
static cached_soundindex sound_pain50_1;
static cached_soundindex sound_pain50_2;
static cached_soundindex sound_pain25_1;
static cached_soundindex sound_pain25_2;
static cached_soundindex sound_death1;
static cached_soundindex sound_death2;
static cached_soundindex sound_death3;
static cached_soundindex sound_death4;
static cached_soundindex sound_jump;
static cached_soundindex sound_gib;

enum
{
	ACTOR_FRAME_STAND_FIRST = 0,
	ACTOR_FRAME_STAND_LAST = 39,
	ACTOR_FRAME_WALK_FIRST = 40,
	ACTOR_FRAME_WALK_LAST = 45,
	ACTOR_FRAME_RUN_FIRST = 40,
	ACTOR_FRAME_RUN_LAST = 45,
	ACTOR_FRAME_ATTACK_FIRST = 46,
	ACTOR_FRAME_ATTACK_LAST = 53,
	ACTOR_FRAME_PAIN1_FIRST = 54,
	ACTOR_FRAME_PAIN1_LAST = 57,
	ACTOR_FRAME_PAIN2_FIRST = 58,
	ACTOR_FRAME_PAIN2_LAST = 61,
	ACTOR_FRAME_PAIN3_FIRST = 62,
	ACTOR_FRAME_PAIN3_LAST = 65,
	ACTOR_FRAME_JUMP_FIRST = 66,
	ACTOR_FRAME_JUMP_LAST = 71,
	ACTOR_FRAME_FLIPOFF_FIRST = 72,
	ACTOR_FRAME_FLIPOFF_LAST = 83,
	ACTOR_FRAME_TAUNT_FIRST = 95,
	ACTOR_FRAME_TAUNT_LAST = 95,
	ACTOR_FRAME_DEATH1_FIRST = 178,
	ACTOR_FRAME_DEATH1_LAST = 183,
	ACTOR_FRAME_DEATH2_FIRST = 184,
	ACTOR_FRAME_DEATH2_LAST = 189,
	ACTOR_FRAME_DEATH3_FIRST = 190,
	ACTOR_FRAME_DEATH3_LAST = 197
};

constexpr spawnflags_t SPAWNFLAG_ACTOR_CORPSE = SPAWNFLAG_MONSTER_CORPSE;
constexpr spawnflags_t SPAWNFLAG_ACTOR_START_ON = 32_spawnflag;
constexpr spawnflags_t SPAWNFLAG_ACTOR_WIMPY = 64_spawnflag;

static void Actor_PrecacheSounds()
{
	sound_pain100_1.assign("player/male/pain100_1.wav");
	sound_pain100_2.assign("player/male/pain100_2.wav");
	sound_pain75_1.assign("player/male/pain75_1.wav");
	sound_pain75_2.assign("player/male/pain75_2.wav");
	sound_pain50_1.assign("player/male/pain50_1.wav");
	sound_pain50_2.assign("player/male/pain50_2.wav");
	sound_pain25_1.assign("player/male/pain25_1.wav");
	sound_pain25_2.assign("player/male/pain25_2.wav");
	sound_death1.assign("player/male/death1.wav");
	sound_death2.assign("player/male/death2.wav");
	sound_death3.assign("player/male/death3.wav");
	sound_death4.assign("player/male/death4.wav");
	sound_jump.assign("player/male/jump1.wav");
	sound_gib.assign("misc/udeath.wav");
}

static uint8_t Actor_ResolveMachinegunVwepIndex()
{
	gitem_t *weapon = GetItemByIndex(IT_WEAPON_MACHINEGUN);
	if (!weapon || !weapon->vwep_model)
		return 0;

	if (!weapon->vwep_index)
		weapon->vwep_index = gi.modelindex(weapon->vwep_model);

	if (!level.vwep_offset || !weapon->vwep_index || weapon->vwep_index < level.vwep_offset)
		return 0;

	int32_t encoded = weapon->vwep_index - level.vwep_offset + 1;
	if (encoded <= 0 || encoded > 255)
		return 0;

	return static_cast<uint8_t>(encoded);
}

static void Actor_SetupRenderModel(edict_t *self, bool has_weapon = true)
{
	// Route actors through a dedicated fake player-skin slot using canonical Q2RE
	// MODELINDEX_PLAYER + packed player_skinnum_t VWep encoding so carried weapons
	// render reliably in both enhanced MD5 and classic MD2 modes and across clients.
	player_skinnum_t packed {};
	packed.client_num = ACTOR_PLAYER_SKIN_SLOT;
	packed.viewheight = 22;

	self->s.modelindex = MODELINDEX_PLAYER;
	gi.configstring(CS_PLAYERSKINS + ACTOR_PLAYER_SKIN_SLOT, ACTOR_PLAYER_SKIN);

	if (!has_weapon)
	{
		self->s.modelindex2 = 0;
		packed.vwep_index = 0;
		self->s.skinnum = packed.skinnum;
		return;
	}

	uint8_t vwep_index = Actor_ResolveMachinegunVwepIndex();
	if (vwep_index)
	{
		self->s.modelindex2 = MODELINDEX_PLAYER;
		packed.vwep_index = vwep_index;
	}
	else
	{
		self->s.modelindex2 = gi.modelindex(ACTOR_PLAYER_WEAPON_MODEL);
		packed.vwep_index = 0;
	}

	self->s.skinnum = packed.skinnum;
}

static void Actor_ClearWeaponModel(edict_t *self)
{
	player_skinnum_t packed {};
	packed.skinnum = self->s.skinnum;
	packed.client_num = ACTOR_PLAYER_SKIN_SLOT;
	packed.vwep_index = 0;
	self->s.modelindex2 = 0;
	self->s.skinnum = packed.skinnum;
}

void Actor_RestoreRenderModels()
{
	for (uint32_t i = 0; i < globals.num_edicts; i++)
	{
		edict_t *ent = &g_edicts[i];
		if (!ent->inuse || !ent->classname || strcmp(ent->classname, "misc_actor") != 0)
			continue;

		// Skip gibbed head entities that no longer use the player model.
		if (ent->s.modelindex != MODELINDEX_PLAYER)
			continue;

		bool alive = !ent->deadflag && ent->health > 0 && !(ent->svflags & SVF_DEADMONSTER);
		Actor_SetupRenderModel(ent, alive);
	}
}

mframe_t actor_frames_stand[] = {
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
MMOVE_T(actor_move_stand) = { ACTOR_FRAME_STAND_FIRST, ACTOR_FRAME_STAND_LAST, actor_frames_stand, nullptr };

MONSTERINFO_STAND(actor_stand) (edict_t *self) -> void
{
	M_SetAnimation(self, &actor_move_stand);

	// randomize on startup
	if (level.time < 1_sec)
		self->s.frame = irandom(self->monsterinfo.active_move->firstframe, self->monsterinfo.active_move->lastframe + 1);
}

mframe_t actor_frames_walk[] = {
	{ ai_walk, 16 },
	{ ai_walk, 20, monster_footstep },
	{ ai_walk, 20 },
	{ ai_walk, 16 },
	{ ai_walk, 22, monster_footstep },
	{ ai_walk, 20 }
};
MMOVE_T(actor_move_walk) = { ACTOR_FRAME_WALK_FIRST, ACTOR_FRAME_WALK_LAST, actor_frames_walk, nullptr };

MONSTERINFO_WALK(actor_walk) (edict_t *self) -> void
{
	M_SetAnimation(self, &actor_move_walk);
}

mframe_t actor_frames_run[] = {
	{ ai_run, 26 },
	{ ai_run, 30, monster_footstep },
	{ ai_run, 30 },
	{ ai_run, 26 },
	{ ai_run, 32, monster_footstep },
	{ ai_run, 30 }
};
MMOVE_T(actor_move_run) = { ACTOR_FRAME_RUN_FIRST, ACTOR_FRAME_RUN_LAST, actor_frames_run, nullptr };

MONSTERINFO_RUN(actor_run) (edict_t *self) -> void
{
	if ((level.time < self->pain_debounce_time) && !self->enemy)
	{
		if (self->movetarget)
			actor_walk(self);
		else
			actor_stand(self);
		return;
	}

	if (self->monsterinfo.aiflags & AI_STAND_GROUND)
	{
		actor_stand(self);
		return;
	}

	M_SetAnimation(self, &actor_move_run);
}

static void actor_jump_wait_land(edict_t *self)
{
	if (self->groundentity == nullptr)
	{
		self->monsterinfo.nextframe = self->s.frame;

		if (monster_jump_finished(self))
			self->monsterinfo.nextframe = self->s.frame + 1;
	}
	else
	{
		monster_footstep(self);
		self->monsterinfo.nextframe = self->s.frame + 1;
	}
}

static void actor_jump_finished(edict_t *self)
{
	if (self->enemy && self->enemy->inuse)
	{
		actor_run(self);
		return;
	}

	if ((self->monsterinfo.aiflags & AI_ACTOR_FOLLOW) && self->goalentity)
	{
		actor_walk(self);
		return;
	}

	if (self->movetarget && self->movetarget->inuse)
	{
		actor_walk(self);
		return;
	}

	actor_stand(self);
}

mframe_t actor_frames_jump[] = {
	{ ai_move },
	{ ai_move },
	{ ai_move },
	{ ai_move, 0, actor_jump_wait_land },
	{ ai_move },
	{ ai_move }
};
MMOVE_T(actor_move_jump) = { ACTOR_FRAME_JUMP_FIRST, ACTOR_FRAME_JUMP_LAST, actor_frames_jump, actor_jump_finished };

static void Actor_LaunchJump(edict_t *self, const vec3_t &forward, float fwd_speed, float up_speed)
{
	monster_done_dodge(self);

	self->velocity[0] = forward[0] * fwd_speed;
	self->velocity[1] = forward[1] * fwd_speed;
	self->velocity[2] = up_speed;
	self->groundentity = nullptr;
	self->monsterinfo.jump_time = level.time + 2.5_sec;

	if (sound_jump)
		gi.sound(self, CHAN_VOICE, sound_jump, 1, ATTN_NORM, 0);
	else
		gi.sound(self, CHAN_VOICE, gi.soundindex("player/male/jump1.wav"), 1, ATTN_NORM, 0);

	M_SetAnimation(self, &actor_move_jump, true);
}

mframe_t actor_frames_pain1[] = {
	{ ai_move, -5 },
	{ ai_move, 4 },
	{ ai_move, 1 },
	{ ai_move, 1 }
};
MMOVE_T(actor_move_pain1) = { ACTOR_FRAME_PAIN1_FIRST, ACTOR_FRAME_PAIN1_LAST, actor_frames_pain1, actor_run };

mframe_t actor_frames_pain2[] = {
	{ ai_move, -4 },
	{ ai_move },
	{ ai_move, 4 },
	{ ai_move }
};
MMOVE_T(actor_move_pain2) = { ACTOR_FRAME_PAIN2_FIRST, ACTOR_FRAME_PAIN2_LAST, actor_frames_pain2, actor_run };

mframe_t actor_frames_pain3[] = {
	{ ai_move, -1 },
	{ ai_move, -1 },
	{ ai_move, 1 },
	{ ai_move, 0 }
};
MMOVE_T(actor_move_pain3) = { ACTOR_FRAME_PAIN3_FIRST, ACTOR_FRAME_PAIN3_LAST, actor_frames_pain3, actor_run };

mframe_t actor_frames_flipoff[] = {
	{ ai_turn },
	{ ai_turn },
	{ ai_turn },
	{ ai_turn },
	{ ai_turn },
	{ ai_turn },
	{ ai_turn },
	{ ai_turn },
	{ ai_turn },
	{ ai_turn },
	{ ai_turn },
	{ ai_turn }
};
MMOVE_T(actor_move_flipoff) = { ACTOR_FRAME_FLIPOFF_FIRST, ACTOR_FRAME_FLIPOFF_LAST, actor_frames_flipoff, actor_run };

mframe_t actor_frames_taunt[] = {
	{ ai_turn }
};
MMOVE_T(actor_move_taunt) = { ACTOR_FRAME_TAUNT_FIRST, ACTOR_FRAME_TAUNT_LAST, actor_frames_taunt, actor_run };

const char *messages[] = {
	"Watch it",
	"#$@*&",
	"Idiot"
};

static void Actor_PlayPainSound(edict_t *self)
{
	int32_t r = brandom() ? 1 : 0;
	int32_t snd = 0;

	if (self->health < 25)
		snd = r ? sound_pain25_2 : sound_pain25_1;
	else if (self->health < 50)
		snd = r ? sound_pain50_2 : sound_pain50_1;
	else if (self->health < 75)
		snd = r ? sound_pain75_2 : sound_pain75_1;
	else
		snd = r ? sound_pain100_2 : sound_pain100_1;

	if (snd)
		gi.sound(self, CHAN_VOICE, snd, 1, ATTN_NORM, 0);
}

PAIN(actor_pain) (edict_t *self, edict_t *other, float kick, int damage, const mod_t &mod) -> void
{
	int n;

	Actor_SanitizeEnemy(self);

	if (level.time < self->pain_debounce_time)
		return;

	self->pain_debounce_time = level.time + 3_sec;
	Actor_PlayPainSound(self);

	if (self->monsterinfo.active_move == &actor_move_jump)
		return;

	// Don't let light chip damage stun-lock a marine out of an active firing burst.
	if (self->s.frame >= ACTOR_FRAME_ATTACK_FIRST && self->s.frame <= ACTOR_FRAME_ATTACK_LAST &&
		damage < 15 && frandom() < 0.7f)
		return;

	if ((other && other->client) && !(self->monsterinfo.aiflags & AI_ACTOR_FRIENDLY) && (frandom() < 0.4f))
	{
		vec3_t		v;
		const char *name;

		v = other->s.origin - self->s.origin;
		self->ideal_yaw = vectoyaw(v);
		if (frandom() < 0.5f)
			M_SetAnimation(self, &actor_move_flipoff);
		else
			M_SetAnimation(self, &actor_move_taunt);
		name = Actor_FallbackName(self);
		gi.Client_Print(other, PRINT_CHAT, G_Fmt("{}: {}!\n", name, random_element(messages)).data());
		return;
	}

	n = irandom(3);
	if (n == 0)
		M_SetAnimation(self, &actor_move_pain1);
	else if (n == 1)
		M_SetAnimation(self, &actor_move_pain2);
	else
		M_SetAnimation(self, &actor_move_pain3);
}

static vec3_t Actor_ComputeAimTarget(edict_t *self)
{
	vec3_t target;

	if (self->enemy->health > 0)
	{
		vec3_t center = (self->enemy->absmin + self->enemy->absmax) * 0.5f;
		target = center + (self->enemy->velocity * 0.05f);
		target[2] += self->enemy->size[2] * 0.1f;
	}
	else
	{
		target = self->enemy->absmin;
		target[2] += (self->enemy->size[2] / 2) + 1;
	}

	return target;
}

static bool Actor_TryFireMachineGun(edict_t *self)
{
	vec3_t start, target;
	vec3_t forward, right;

	if (Actor_SanitizeEnemy(self) && !self->enemy)
		return false;

	AngleVectors(self->s.angles, forward, right, nullptr);
	start = M_ProjectFlashSource(self, monster_flash_offset[MZ2_ACTOR_MACHINEGUN_1], forward, right);
	if (self->enemy)
	{
		target = Actor_ComputeAimTarget(self);
		edict_t *blocker = nullptr;
		if (Actor_EvaluateShot(self, start, target, &blocker) != actor_shot_status_t::CLEAR)
		{
			self->monsterinfo.aiflags &= ~AI_HOLD_FRAME;
			if (!(self->monsterinfo.aiflags & AI_STAND_GROUND))
			{
				if (Actor_ChooseFlankDirection(self, target, blocker))
					self->monsterinfo.attack_state = AS_SLIDING;
				else
					self->monsterinfo.attack_state = AS_STRAIGHT;
			}
			return false;
		}
		forward = target - start;
		forward.normalize();
	}
	else
	{
		AngleVectors(self->s.angles, forward, nullptr, nullptr);
		target = start + (forward * 512.0f);
		if (Actor_EvaluateShot(self, start, target) == actor_shot_status_t::BLOCKED_FRIENDLY)
		{
			self->monsterinfo.aiflags &= ~AI_HOLD_FRAME;
			return false;
		}
	}
	monster_fire_bullet(self, start, forward, 3, 4, 220, 320, MZ2_ACTOR_MACHINEGUN_1);
	return true;
}

void actorMachineGun(edict_t *self)
{
	if (Actor_SanitizeEnemy(self) && !self->enemy)
		return;

	Actor_TryFireMachineGun(self);
}

static void Actor_EnterIdlePath(edict_t *self)
{
	self->monsterinfo.aiflags |= AI_ACTOR_PATH_IDLE;
	self->monsterinfo.aiflags &= ~(AI_ACTOR_FOLLOW | AI_ACTOR_DEFENSIVE_FIRE);
}

static void Actor_LeaveIdlePath(edict_t *self)
{
	self->monsterinfo.aiflags &= ~(AI_ACTOR_PATH_IDLE | AI_ACTOR_FOLLOW | AI_ACTOR_DEFENSIVE_FIRE);
	self->target_ent = nullptr;
}

static void Actor_QueueNodePause(edict_t *self, float wait)
{
	self->timestamp = wait > 0.0f ? level.time + gtime_t::from_sec(wait) : 0_ms;
}

bool Actor_ResumeScriptedPath(edict_t *self)
{
	if (!self || !self->inuse || !self->classname || strcmp(self->classname, "misc_actor") != 0)
		return false;

	self->monsterinfo.aiflags &= ~(AI_ACTOR_SHOOT_ONCE | AI_ACTOR_TEMP_HOLD | AI_BRUTAL | AI_ACTOR_DEFENSIVE_FIRE);
	self->monsterinfo.aiflags &= ~AI_STAND_GROUND;

	if (!self->movetarget || !self->movetarget->inuse)
	{
		self->timestamp = 0_ms;
		return false;
	}

	Actor_LeaveIdlePath(self);
	self->goalentity = self->movetarget;

	if (self->timestamp > level.time)
	{
		self->monsterinfo.pausetime = self->timestamp;
		self->monsterinfo.stand(self);
	}
	else
	{
		self->timestamp = 0_ms;
		self->monsterinfo.pausetime = 0_ms;
		self->monsterinfo.walk(self);
	}

	return true;
}

void actor_dead(edict_t *self)
{
	self->mins = { -16, -16, -24 };
	self->maxs = { 16, 16, -8 };
	self->movetype = MOVETYPE_TOSS;
	self->svflags |= SVF_DEADMONSTER;
	self->nextthink = 0_ms;
	gi.linkentity(self);
}

mframe_t actor_frames_death1[] = {
	{ ai_move },
	{ ai_move },
	{ ai_move, -13 },
	{ ai_move, 1 },
	{ ai_move, 14 },
	{ ai_move, 1 }
};
MMOVE_T(actor_move_death1) = { ACTOR_FRAME_DEATH1_FIRST, ACTOR_FRAME_DEATH1_LAST, actor_frames_death1, actor_dead };

mframe_t actor_frames_death2[] = {
	{ ai_move },
	{ ai_move, -6 },
	{ ai_move, -5 },
	{ ai_move, 1 },
	{ ai_move, 1 },
	{ ai_move }
};
MMOVE_T(actor_move_death2) = { ACTOR_FRAME_DEATH2_FIRST, ACTOR_FRAME_DEATH2_LAST, actor_frames_death2, actor_dead };

mframe_t actor_frames_death3[] = {
	{ ai_move },
	{ ai_move, -6 },
	{ ai_move, -5 },
	{ ai_move, 1 },
	{ ai_move, 1 },
	{ ai_move, 1 },
	{ ai_move, 1 },
	{ ai_move }
};
MMOVE_T(actor_move_death3) = { ACTOR_FRAME_DEATH3_FIRST, ACTOR_FRAME_DEATH3_LAST, actor_frames_death3, actor_dead };

DIE(actor_die) (edict_t *self, edict_t *inflictor, edict_t *attacker, int damage, const vec3_t &point, const mod_t &mod) -> void
{
	// check for gib
	if (self->health <= self->gib_health)
	{
		Actor_ClearWeaponModel(self);
		if (sound_gib)
			gi.sound(self, CHAN_VOICE, sound_gib, 1, ATTN_NORM, 0);
		ThrowGibs(self, damage, {
			{ 2, "models/objects/gibs/bone/tris.md2" },
			{ 4, "models/objects/gibs/sm_meat/tris.md2" },
			{ "models/objects/gibs/head2/tris.md2", GIB_HEAD }
		});
		self->deadflag = true;
		return;
	}

	if (self->deadflag)
		return;

	// regular death
	self->deadflag = true;
	self->takedamage = true;
	self->s.modelindex2 = 0;
	Actor_ClearWeaponModel(self);

	static const cached_soundindex *death_sounds[] = {
		&sound_death1,
		&sound_death2,
		&sound_death3,
		&sound_death4
	};
	int32_t death_snd = *random_element(death_sounds);
	if (death_snd)
		gi.sound(self, CHAN_VOICE, death_snd, 1, ATTN_NORM, 0);

	int n = irandom(3);
	if (n == 0)
		M_SetAnimation(self, &actor_move_death1);
	else if (n == 1)
		M_SetAnimation(self, &actor_move_death2);
	else
		M_SetAnimation(self, &actor_move_death3);
}

static void actor_attack_finished(edict_t *self);

void actor_fire(edict_t *self)
{
	if (Actor_SanitizeEnemy(self) && !self->enemy)
	{
		self->monsterinfo.aiflags &= ~AI_HOLD_FRAME;
		actor_attack_finished(self);
		return;
	}

	if (!self->enemy || !self->enemy->inuse ||
		(!(self->monsterinfo.aiflags & AI_BRUTAL) && self->enemy->health <= 0) ||
		!visible(self, self->enemy))
	{
		self->monsterinfo.aiflags &= ~AI_HOLD_FRAME;
		actor_attack_finished(self);
		return;
	}

	if (!Actor_TryFireMachineGun(self))
	{
		self->monsterinfo.aiflags &= ~AI_HOLD_FRAME;
		if (!(self->monsterinfo.aiflags & AI_STAND_GROUND))
			actor_run(self);
		return;
	}

	if (level.time >= self->monsterinfo.pausetime)
	{
		self->monsterinfo.aiflags &= ~AI_HOLD_FRAME;
		// Keep recoil crisp (~200ms) instead of idling through 7 dead post-burst frames.
		self->monsterinfo.nextframe = ACTOR_FRAME_ATTACK_LAST - 1;
	}
	else
		self->monsterinfo.aiflags |= AI_HOLD_FRAME;
}

static void actor_attack_finished(edict_t *self)
{
	self->monsterinfo.aiflags &= ~AI_HOLD_FRAME;

	if (self->monsterinfo.aiflags & AI_ACTOR_SHOOT_ONCE)
	{
		self->enemy = nullptr;
		self->oldenemy = nullptr;
		self->monsterinfo.last_player_enemy = nullptr;

		if (Actor_ResumeScriptedPath(self))
			return;
	}

	bool enemy_active = self->enemy && self->enemy->inuse &&
		(self->enemy->health > 0 || (self->monsterinfo.aiflags & AI_BRUTAL));

	if (enemy_active)
		self->monsterinfo.attack_finished = level.time + random_time(250_ms, 550_ms);

	if ((self->monsterinfo.aiflags & AI_ACTOR_DEFENSIVE_FIRE) && enemy_active)
	{
		actor_run(self);
		return;
	}

	if (enemy_active && !(self->monsterinfo.aiflags & AI_STAND_GROUND))
	{
		actor_run(self);
		return;
	}

	if (!enemy_active && !(self->monsterinfo.aiflags & AI_ACTOR_PATH_IDLE) && Actor_ResumeScriptedPath(self))
		return;

	actor_stand(self);
}

mframe_t actor_frames_attack[] = {
	{ ai_charge, -2, actor_fire },
	{ ai_charge, -2 },
	{ ai_charge },
	{ ai_charge },
	{ ai_charge },
	{ ai_charge },
	{ ai_charge, 3 },
	{ ai_charge, 2 }
};
MMOVE_T(actor_move_attack) = { ACTOR_FRAME_ATTACK_FIRST, ACTOR_FRAME_ATTACK_LAST, actor_frames_attack, actor_attack_finished };

MONSTERINFO_ATTACK(actor_attack) (edict_t *self) -> void
{
	M_SetAnimation(self, &actor_move_attack);
	if (self->monsterinfo.aiflags & AI_ACTOR_SHOOT_ONCE)
		self->monsterinfo.pausetime = level.time + 200_ms;
	else
		self->monsterinfo.pausetime = level.time + gtime_t::from_ms(100 * (6 + irandom(9)));
}

MONSTERINFO_CHECKATTACK(actor_checkattack) (edict_t *self) -> bool
{
	if (Actor_SanitizeEnemy(self) && !self->enemy)
		return false;

	if (!self->enemy || !self->enemy->inuse)
		return false;

	vec3_t forward, right;
	AngleVectors(vec3_t { self->s.angles[0], self->ideal_yaw, 0.f }, forward, right, nullptr);
	vec3_t start = M_ProjectFlashSource(self, monster_flash_offset[MZ2_ACTOR_MACHINEGUN_1], forward, right);
	vec3_t target = Actor_ComputeAimTarget(self);

	edict_t *blocker = nullptr;
	if (Actor_EvaluateShot(self, start, target, &blocker) != actor_shot_status_t::CLEAR)
	{
		if (self->monsterinfo.aiflags & AI_STAND_GROUND)
			self->monsterinfo.attack_state = AS_STRAIGHT;
		else if (Actor_ChooseFlankDirection(self, target, blocker))
			self->monsterinfo.attack_state = AS_SLIDING;
		else
			self->monsterinfo.attack_state = AS_STRAIGHT;
		return false;
	}

	if ((self->monsterinfo.aiflags & AI_STAND_GROUND) &&
		!M_CheckClearShot(self, monster_flash_offset[MZ2_ACTOR_MACHINEGUN_1]))
	{
		self->monsterinfo.attack_state = AS_STRAIGHT;
		return false;
	}

	if (self->monsterinfo.aiflags & AI_ACTOR_SHOOT_ONCE)
	{
		if (level.time < self->monsterinfo.attack_finished)
			return false;

		if (!M_CheckClearShot(self, monster_flash_offset[MZ2_ACTOR_MACHINEGUN_1]))
			return false;

		self->monsterinfo.attack_state = AS_MISSILE;
		self->monsterinfo.attack_finished = level.time;
		return true;
	}

	return M_CheckAttack_Base(self, 0.85f, 0.85f, 0.7f, 0.45f, 0.18f, 1.0f);
}

static bool Actor_BlockedCheckDoor(edict_t *self, float dist)
{
	vec3_t forward;
	AngleVectors(vec3_t { 0.f, self->ideal_yaw, 0.f }, forward, nullptr, nullptr);
	vec3_t probe_end = self->s.origin + (forward * max(dist + 24.f, 44.f));

	trace_t tr = gi.trace(self->s.origin, self->mins, self->maxs, probe_end, self, MASK_MONSTERSOLID);
	if (tr.fraction == 1.0f || !tr.ent || !tr.ent->inuse || !tr.ent->classname)
		return false;

	if (Actor_IsLockedDoor(tr.ent))
		return Actor_OnBlockedByLockedDoor(self, tr.ent);

	if (!Actor_CanOpenDoor(tr.ent))
		return false;

	edict_t *door = tr.ent->teammaster ? tr.ent->teammaster : tr.ent;

	// If the door is already sliding open, wait briefly (capped at 2s so a jammed door cannot freeze us).
	if (door->moveinfo.state == STATE_UP)
	{
		if (self->monsterinfo.fire_wait <= 0_ms || level.time > self->monsterinfo.fire_wait + 3_sec)
			self->monsterinfo.fire_wait = level.time;
		if (level.time < self->monsterinfo.fire_wait + 2_sec)
			return true;

		return Actor_OnBlockedByLockedDoor(self, door);
	}

	// Open unlocked touch-triggered doors directly when closed or closing, with debounce and state verification.
	if (door->use && (door->moveinfo.state == STATE_BOTTOM || door->moveinfo.state == STATE_DOWN))
	{
		if (self->monsterinfo.next_duck_time <= level.time)
		{
			self->monsterinfo.next_duck_time = level.time + 500_ms;
			door->use(door, self, self);
		}

		if (door->moveinfo.state == STATE_UP)
		{
			self->monsterinfo.fire_wait = level.time;
			return true;
		}

		// The door refused to open despite being triggered — treat it as locked so we don't loop on it.
		return Actor_OnBlockedByLockedDoor(self, door);
	}

	return false;
}

static bool Actor_BlockedCheckPlat(edict_t *self, edict_t *goal, float dist)
{
	if (!goal || !goal->inuse)
		return false;

	int32_t goal_pos = 0;
	if (goal->absmin[2] >= self->absmax[2])
		goal_pos = 1;
	else if (goal->absmax[2] <= self->absmin[2])
		goal_pos = -1;

	if (goal_pos == 0)
		return false;

	edict_t *plat = nullptr;
	if (self->groundentity && self->groundentity != world &&
		self->groundentity->classname && !strncmp(self->groundentity->classname, "func_plat", 9))
	{
		plat = self->groundentity;
	}

	if (!plat)
	{
		vec3_t forward;
		AngleVectors(self->s.angles, forward, nullptr, nullptr);
		vec3_t pt1 = self->s.origin + (forward * max(dist, 24.f));
		vec3_t pt2 = pt1;
		pt2[2] -= 384.f;

		trace_t tr = gi.traceline(pt1, pt2, self, MASK_MONSTERSOLID);
		if (tr.fraction < 1.f && !tr.allsolid && !tr.startsolid &&
			tr.ent && tr.ent->classname && !strncmp(tr.ent->classname, "func_plat", 9))
		{
			plat = tr.ent;
		}
	}

	if (plat && plat->use)
	{
		if (goal_pos == 1)
		{
			if ((self->groundentity == plat && plat->moveinfo.state == STATE_BOTTOM) ||
				(self->groundentity != plat && plat->moveinfo.state == STATE_TOP))
			{
				plat->use(plat, self, self);
				return true;
			}
			if (self->groundentity == plat && plat->moveinfo.state == STATE_UP)
				return true;
		}
		else if (goal_pos == -1)
		{
			if ((self->groundentity == plat && plat->moveinfo.state == STATE_TOP) ||
				(self->groundentity != plat && plat->moveinfo.state == STATE_BOTTOM))
			{
				plat->use(plat, self, self);
				return true;
			}
			if (self->groundentity == plat && plat->moveinfo.state == STATE_DOWN)
				return true;
		}
	}

	return false;
}

static bool Actor_LandingIsSafe(edict_t *self, const vec3_t &landing)
{
	water_level_t waterlevel;
	contents_t watertype;
	M_CatagorizePosition(self, landing, waterlevel, watertype);

	if (watertype & (CONTENTS_LAVA | CONTENTS_SLIME))
		return false;
	if (waterlevel > WATER_WAIST)
		return false;

	return true;
}

static bool Actor_BlockedCheckJump(edict_t *self, edict_t *goal, float dist)
{
	if (!self->monsterinfo.can_jump || !self->groundentity || !goal || !goal->inuse)
		return false;

	if (self->monsterinfo.jump_time > level.time)
		return false;

	if (self->monsterinfo.active_move == &actor_move_jump)
		return true;

	vec3_t to_goal = goal->s.origin - self->s.origin;
	to_goal[2] = 0.f;
	if (to_goal.lengthSquared() < 16.f * 16.f)
		return false;

	float goal_yaw = vectoyaw(to_goal);
	vec3_t forward;
	AngleVectors(vec3_t { 0.f, goal_yaw, 0.f }, forward, nullptr, nullptr);

	float dz = goal->absmin[2] - self->absmin[2];

	// 1. Step/jump up onto a higher ledge within jump_height.
	if (dz > STEPSIZE && self->monsterinfo.jump_height > 0.f)
	{
		vec3_t up_start = self->s.origin + vec3_t { 0.f, 0.f, self->monsterinfo.jump_height + 4.f };
		trace_t head_tr = gi.trace(self->s.origin, self->mins, self->maxs, up_start, self, MASK_MONSTERSOLID);
		if (!head_tr.startsolid && head_tr.fraction >= 0.7f)
		{
			vec3_t fwd_end = head_tr.endpos + (forward * 48.f);
			trace_t fwd_tr = gi.trace(head_tr.endpos, self->mins, self->maxs, fwd_end, self, MASK_MONSTERSOLID);
			if (!fwd_tr.startsolid && !fwd_tr.allsolid && fwd_tr.fraction >= 0.6f)
			{
				vec3_t down_end = fwd_tr.endpos - vec3_t { 0.f, 0.f, self->monsterinfo.jump_height + 12.f };
				trace_t floor_tr = gi.trace(fwd_tr.endpos, self->mins, self->maxs, down_end, self, MASK_MONSTERSOLID | MASK_WATER);
				float lift = floor_tr.endpos[2] - self->s.origin[2];
				if (floor_tr.fraction < 1.f && !floor_tr.startsolid &&
					floor_tr.plane.normal[2] >= 0.7f &&
					lift > STEPSIZE && lift <= self->monsterinfo.jump_height &&
					Actor_LandingIsSafe(self, floor_tr.endpos))
				{
					self->ideal_yaw = self->s.angles[YAW] = goal_yaw;
					Actor_LaunchJump(self, forward, 200.f, 280.f);
					return true;
				}
			}
		}
	}

	// 2. Drop safely down a ledge toward a lower goal within drop_height.
	if (dz < -STEPSIZE && self->monsterinfo.drop_height > 0.f)
	{
		vec3_t ledge_pt = self->s.origin + (forward * 48.f);
		trace_t clear_tr = gi.trace(self->s.origin, self->mins, self->maxs, ledge_pt, self, MASK_MONSTERSOLID);
		if (clear_tr.fraction == 1.f && !clear_tr.startsolid && !clear_tr.allsolid)
		{
			vec3_t drop_end = ledge_pt;
			drop_end[2] -= self->monsterinfo.drop_height;

			trace_t floor_tr = gi.trace(ledge_pt, self->mins, self->maxs, drop_end, self, MASK_MONSTERSOLID | MASK_WATER);
			float drop = self->s.origin[2] - floor_tr.endpos[2];
			if (floor_tr.fraction < 1.f && !floor_tr.startsolid &&
				floor_tr.plane.normal[2] >= 0.7f &&
				drop >= 24.f && drop <= self->monsterinfo.drop_height &&
				(goal->s.origin[2] - floor_tr.endpos[2]) <= 48.f &&
				Actor_LandingIsSafe(self, floor_tr.endpos))
			{
				self->ideal_yaw = self->s.angles[YAW] = goal_yaw;
				Actor_LaunchJump(self, forward, 180.f, 120.f);
				return true;
			}
		}
	}

	// 3. Leap across a short gap at roughly the same elevation.
	if (fabsf(dz) <= 48.f && self->monsterinfo.jump_height > 0.f)
	{
		vec3_t near_pt = self->s.origin + (forward * 36.f);
		trace_t near_tr = gi.trace(self->s.origin, self->mins, self->maxs, near_pt, self, MASK_MONSTERSOLID);
		if (near_tr.fraction == 1.f)
		{
			vec3_t near_down = near_pt - vec3_t { 0.f, 0.f, 40.f };
			trace_t gap_tr = gi.trace(near_pt, self->mins, self->maxs, near_down, self, MASK_MONSTERSOLID);
			if (gap_tr.fraction == 1.f)
			{
				vec3_t far_pt = self->s.origin + (forward * 104.f) + vec3_t { 0.f, 0.f, 24.f };
				trace_t arc_tr = gi.trace(self->s.origin + vec3_t { 0.f, 0.f, 24.f }, self->mins, self->maxs, far_pt, self, MASK_MONSTERSOLID);
				if (arc_tr.fraction == 1.f && !arc_tr.startsolid)
				{
					vec3_t far_down = far_pt - vec3_t { 0.f, 0.f, 80.f };
					trace_t land_tr = gi.trace(far_pt, self->mins, self->maxs, far_down, self, MASK_MONSTERSOLID | MASK_WATER);
					if (land_tr.fraction < 1.f && !land_tr.startsolid &&
						land_tr.plane.normal[2] >= 0.7f &&
						Actor_LandingIsSafe(self, land_tr.endpos))
					{
						self->ideal_yaw = self->s.angles[YAW] = goal_yaw;
						Actor_LaunchJump(self, forward, 240.f, 250.f);
						return true;
					}
				}
			}
		}
	}

	(void) dist;
	return false;
}

MONSTERINFO_BLOCKED(actor_blocked) (edict_t *self, float dist) -> bool
{
	if (Actor_BlockedCheckDoor(self, dist))
		return true;

	edict_t *goal = self->enemy ? self->enemy : self->goalentity;

	if (Actor_BlockedCheckPlat(self, goal, dist))
		return true;

	if (Actor_BlockedCheckJump(self, goal, dist))
		return true;

	return false;
}

MONSTERINFO_SIDESTEP(actor_sidestep) (edict_t *self) -> bool
{
	if (self->monsterinfo.active_move == &actor_move_jump)
		return false;

	if (self->monsterinfo.aiflags & AI_STAND_GROUND)
		return false;

	if (self->monsterinfo.active_move == &actor_move_attack)
		self->monsterinfo.aiflags &= ~AI_HOLD_FRAME;

	return true;
}

MONSTERINFO_DODGE(actor_dodge) (edict_t *self, edict_t *attacker, gtime_t eta, trace_t *tr, bool gravity) -> void
{
	if (self->health < 1 || self->deadflag)
		return;

	if (self->monsterinfo.active_move == &actor_move_jump)
		return;

	// Never treat players or fellow friendly actors as enemies when dodging their shots.
	if (attacker && attacker->inuse && !Actor_IsFriendlyEntity(attacker) && !self->enemy)
		Actor_ReactToDamage(self, attacker, attacker);

	if ((self->monsterinfo.aiflags & AI_STAND_GROUND) || (self->monsterinfo.aiflags & AI_DODGING))
		return;

	if (eta < FRAME_TIME_MS || eta > 2_sec || level.time < self->monsterinfo.dodge_time)
		return;

	if (gravity && frandom() > 0.65f)
		return;

	if (tr)
	{
		vec3_t right;
		AngleVectors(self->s.angles, nullptr, right, nullptr);
		vec3_t diff = tr->endpos - self->s.origin;
		self->monsterinfo.lefty = right.dot(diff) >= 0.f;
	}
	else
	{
		self->monsterinfo.lefty = brandom();
	}

	self->monsterinfo.dodge_time = level.time + random_time(0.7_sec, 1.5_sec);

	if (actor_sidestep(self))
	{
		self->monsterinfo.aiflags |= AI_DODGING;
		self->monsterinfo.attack_state = AS_SLIDING;

		// If currently idle-standing, take an immediate evasive sidestep.
		if (!self->enemy)
		{
			float side_yaw = self->s.angles[YAW] + (self->monsterinfo.lefty ? 90.f : -90.f);
			if (!M_walkmove(self, side_yaw, 24.f))
				M_walkmove(self, self->s.angles[YAW] + (self->monsterinfo.lefty ? -90.f : 90.f), 24.f);
			monster_done_dodge(self);
		}
	}
}

USE(actor_use) (edict_t *self, edict_t *other, edict_t *activator) -> void
{
	vec3_t v;

	self->timestamp = 0_ms;
	self->monsterinfo.aiflags &= ~(AI_ACTOR_SHOOT_ONCE | AI_ACTOR_TEMP_HOLD | AI_BRUTAL | AI_ACTOR_DEFENSIVE_FIRE);
	self->monsterinfo.aiflags &= ~AI_STAND_GROUND;
	self->target_ent = nullptr;

	if (!self->target || !*self->target)
	{
		self->target = nullptr;
		Actor_EnterIdlePath(self);
		self->monsterinfo.pausetime = ACTOR_IDLE_PAUSE;
		self->monsterinfo.stand(self);
		return;
	}

	self->goalentity = self->movetarget = G_PickTarget(self->target);
	if ((!self->movetarget) || (strcmp(self->movetarget->classname, "target_actor") != 0))
	{
		self->target = nullptr;
		Actor_EnterIdlePath(self);
		self->monsterinfo.pausetime = ACTOR_IDLE_PAUSE;
		self->monsterinfo.stand(self);
		return;
	}

	v = self->goalentity->s.origin - self->s.origin;
	self->ideal_yaw = self->s.angles[YAW] = vectoyaw(v);
	Actor_LeaveIdlePath(self);
	self->monsterinfo.walk(self);

	// START_ON actors are pre-used before monster_start_go() runs; keep the route target
	// long enough for the startup think to seed the initial path cleanly.
	if (self->monsterinfo.aiflags & AI_SPAWNED_ALIVE)
		self->target = nullptr;
}

void Actor_OnTriggeredSpawn(edict_t *self)
{
	if (!self || !self->inuse)
		return;

	self->enemy = nullptr;
	self->use = actor_use;

	if (self->spawnflags.has(SPAWNFLAG_ACTOR_START_ON) && self->target && *self->target)
		self->use(self, world, world);
	else if (!self->movetarget)
		Actor_EnterIdlePath(self);
}

/*QUAKED misc_actor (1 .5 0) (-16 -16 -24) (16 16 32) Ambush Trigger_Spawn Sight Corpse x START_ON WIMPY
START_ON		actor immediately begins its scripted path
WIMPY		clear the good-guy pathing behavior used by retail Oblivion actors
 */

void SP_misc_actor(edict_t *self)
{
	static const int corpse_frames[] = {
		ACTOR_FRAME_DEATH1_LAST,
		ACTOR_FRAME_DEATH2_LAST,
		ACTOR_FRAME_DEATH3_LAST
	};

	if ( !M_AllowSpawn( self ) ) {
		G_FreeEdict(self);
		return;
	}

	if (!self->targetname)
	{
		self->targetname = "Yo Mama";
		self->spawnflags |= SPAWNFLAG_ACTOR_START_ON;
	}

	Actor_PrecacheSounds();

	self->movetype = MOVETYPE_STEP;
	self->solid = SOLID_BBOX;
	self->model = "players/male/tris.md2";
	self->mins = { -16, -16, -24 };
	self->maxs = { 16, 16, 32 };

	if (!self->health)
		self->health = 100;
	self->gib_health = -80;
	self->mass = 200;

	if (self->spawnflags.has(SPAWNFLAG_ACTOR_CORPSE))
	{
		Actor_SetupRenderModel(self, false);
		self->s.frame = corpse_frames[irandom(q_countof(corpse_frames))];
		self->health = -1;
		self->deadflag = true;
		self->mins = { -16, -16, -24 };
		self->maxs = { 16, 16, -8 };
		self->svflags |= SVF_DEADMONSTER;
		self->nextthink = 0_ms;
		gi.linkentity(self);
		return;
	}

	Actor_SetupRenderModel(self, true);

	self->pain = actor_pain;
	self->die = actor_die;
	self->use = actor_use;
	self->yaw_speed = 40;

	self->monsterinfo.stand = actor_stand;
	self->monsterinfo.walk = actor_walk;
	self->monsterinfo.run = actor_run;
	self->monsterinfo.attack = actor_attack;
	self->monsterinfo.melee = nullptr;
	self->monsterinfo.sight = nullptr;
	self->monsterinfo.checkattack = actor_checkattack;
	self->monsterinfo.blocked = actor_blocked;
	self->monsterinfo.dodge = actor_dodge;
	self->monsterinfo.sidestep = actor_sidestep;
	self->monsterinfo.can_jump = true;
	self->monsterinfo.jump_height = 52;
	self->monsterinfo.drop_height = 192;
	self->monsterinfo.combat_style = COMBAT_RANGED;
	self->monsterinfo.setskin = nullptr;

	if (!self->target)
		Actor_EnterIdlePath(self);

	if (!self->spawnflags.has(SPAWNFLAG_ACTOR_WIMPY))
		self->monsterinfo.aiflags |= AI_ACTOR_FRIENDLY;

	self->monsterinfo.aiflags |= AI_GOOD_GUY;

	gi.linkentity(self);

	M_SetAnimation(self, &actor_move_stand);
	self->monsterinfo.scale = MODEL_SCALE;

	walkmonster_start(self);

	// walkmonster_start rewires use to monster_use; scripted actors keep actor_use.
	self->use = actor_use;

	if (self->spawnflags.has(SPAWNFLAG_ACTOR_START_ON) && !self->spawnflags.has(SPAWNFLAG_MONSTER_TRIGGER_SPAWN))
		self->use(self, world, world);
}

/*QUAKED target_actor (.5 .3 0) (-8 -8 -8) (8 8 8) JUMP SHOOT ATTACK x HOLD BRUTAL
JUMP			jump in set direction upon reaching this target
SHOOT			take a single shot at the pathtarget
ATTACK			attack pathtarget until it or actor is dead

"target"		next target_actor
"pathtarget"	target of any action to be taken at this point
"wait"			amount of time actor should pause at this point
"message"		actor will "say" this to the player

for JUMP only:
"speed"			speed thrown forward (default 200)
"height"		speed thrown upwards (default 200)
*/

constexpr spawnflags_t SPAWNFLAG_TARGET_ACTOR_JUMP = 1_spawnflag;
constexpr spawnflags_t SPAWNFLAG_TARGET_ACTOR_SHOOT = 2_spawnflag;
constexpr spawnflags_t SPAWNFLAG_TARGET_ACTOR_ATTACK = 4_spawnflag;
constexpr spawnflags_t SPAWNFLAG_TARGET_ACTOR_HOLD = 16_spawnflag;
constexpr spawnflags_t SPAWNFLAG_TARGET_ACTOR_BRUTAL = 32_spawnflag;

TOUCH(target_actor_touch) (edict_t *self, edict_t *other, const trace_t &tr, bool other_touching_self) -> void
{
	vec3_t v;

	if (other->movetarget != self)
		return;

	if (other->enemy)
		return;

	other->goalentity = other->movetarget = nullptr;
	Actor_QueueNodePause(other, self->wait);

	if (self->message)
	{
		edict_t *ent;

		for (uint32_t n = 1; n <= game.maxclients; n++)
		{
			ent = &g_edicts[n];
			if (!ent->inuse || !ent->client)
				continue;
			gi.Client_Print(ent, PRINT_CHAT, G_Fmt("{}: {}\n", Actor_FallbackName(other), self->message).data());
		}
	}

	if (self->spawnflags.has(SPAWNFLAG_TARGET_ACTOR_JUMP)) // jump
	{
		other->velocity[0] = self->movedir[0] * self->speed;
		other->velocity[1] = self->movedir[1] * self->speed;

		if (other->groundentity)
		{
			other->groundentity = nullptr;
			other->velocity[2] = self->movedir[2];
			other->monsterinfo.jump_time = level.time + 2.5_sec;
			gi.sound(other, CHAN_VOICE, gi.soundindex("player/male/jump1.wav"), 1, ATTN_NORM, 0);
			M_SetAnimation(other, &actor_move_jump, true);
		}
	}

	if (self->spawnflags.has(SPAWNFLAG_TARGET_ACTOR_SHOOT) || self->spawnflags.has(SPAWNFLAG_TARGET_ACTOR_ATTACK))
	{
		other->enemy = self->pathtarget ? G_PickTarget(self->pathtarget) : nullptr;
		if (other->enemy)
		{
			other->goalentity = other->enemy;
			other->monsterinfo.aiflags &= ~(AI_ACTOR_SHOOT_ONCE | AI_ACTOR_TEMP_HOLD | AI_BRUTAL | AI_ACTOR_DEFENSIVE_FIRE);
			if (self->spawnflags.has(SPAWNFLAG_TARGET_ACTOR_SHOOT))
				other->monsterinfo.aiflags |= AI_ACTOR_SHOOT_ONCE;
			if (self->spawnflags.has(SPAWNFLAG_TARGET_ACTOR_BRUTAL))
				other->monsterinfo.aiflags |= AI_BRUTAL;

			if (self->spawnflags.has(SPAWNFLAG_TARGET_ACTOR_HOLD) || self->spawnflags.has(SPAWNFLAG_TARGET_ACTOR_SHOOT))
			{
				other->monsterinfo.aiflags |= AI_ACTOR_TEMP_HOLD;
				other->monsterinfo.aiflags |= AI_STAND_GROUND;
				actor_stand(other);
			}
			else
			{
				actor_run(other);
			}
		}
	}

	if (self->pathtarget)
	{
		const char *savetarget;

		savetarget = self->target;
		self->target = self->pathtarget;
		G_UseTargets(self, other);
		self->target = savetarget;
	}

	other->movetarget = self->target ? G_PickTarget(self->target) : nullptr;

	if (!other->goalentity)
		other->goalentity = other->movetarget;

	if (!other->movetarget && !other->enemy)
	{
		other->timestamp = 0_ms;
		other->monsterinfo.pausetime = level.time + ACTOR_IDLE_PAUSE;
		if (other->monsterinfo.active_move != &actor_move_jump)
			other->monsterinfo.stand(other);
		Actor_EnterIdlePath(other);
		return;
	}

	if (other->movetarget)
	{
		Actor_LeaveIdlePath(other);

		if (other->movetarget == other->goalentity)
		{
			v = other->movetarget->s.origin - other->s.origin;
			other->ideal_yaw = vectoyaw(v);
		}
	}

	if (!other->enemy && other->timestamp > level.time)
	{
		other->monsterinfo.pausetime = other->timestamp;
		if (other->monsterinfo.active_move != &actor_move_jump)
			other->monsterinfo.stand(other);
	}
}

void SP_target_actor(edict_t *self)
{
	if (!self->targetname)
		gi.Com_PrintFmt("{}: no targetname\n", *self);

	self->solid = SOLID_TRIGGER;
	self->touch = target_actor_touch;
	self->mins = { -8, -8, -8 };
	self->maxs = { 8, 8, 8 };
	self->svflags = SVF_NOCLIENT;

	if (self->spawnflags.has(SPAWNFLAG_TARGET_ACTOR_JUMP))
	{
		if (!self->speed)
			self->speed = 200;
		if (!st.height)
			st.height = 200;
		if (self->s.angles[YAW] == 0)
			self->s.angles[YAW] = 360;
		G_SetMovedir(self->s.angles, self->movedir);
		self->movedir[2] = (float) st.height;
	}

	gi.linkentity(self);
}
