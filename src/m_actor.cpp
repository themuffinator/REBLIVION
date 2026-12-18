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

constexpr float ACTOR_LADDER_CLIMB_SPEED = 18.0f;       // ~180 u/s smoothly stepped every server tick
constexpr float ACTOR_LADDER_STEP_DIST = 44.0f;         // vertical distance between EV_LADDER_STEP events
constexpr gtime_t ACTOR_LADDER_SOUND_DEBOUNCE = 300_ms; // matches player LADDER_SOUND_TIME
constexpr gtime_t ACTOR_LADDER_REMOUNT_COOLDOWN = 650_ms;
constexpr float ACTOR_LADDER_SEARCH_RADIUS = 384.0f;
constexpr float ACTOR_LADDER_MIN_DZ = 32.0f;
constexpr float ACTOR_LADDER_WAIT_TIMEOUT = 3.5f;

bool Actor_IsOnLadder(const edict_t *self)
{
	return self && self->inuse && (self->monsterinfo.aiflags & AI_ACTOR_CLIMBING);
}

static bool Actor_EntityIsOnLadder(const edict_t *ent)
{
	if (!ent || !ent->inuse)
		return false;

	if (Actor_IsOnLadder(ent))
		return true;

	return ent->client && (ent->client->ps.pmove.pm_flags & PMF_ON_LADDER);
}

void Actor_CancelLadder(edict_t *self)
{
	if (!self || !self->inuse)
		return;

	bool was_climbing = (self->monsterinfo.aiflags & AI_ACTOR_CLIMBING) != 0;
	self->flags &= ~FL_FLY;
	self->monsterinfo.aiflags &= ~(AI_ACTOR_CLIMBING | AI_HOLD_FRAME);
	self->monsterinfo.fly_pinned = false;
	self->monsterinfo.fly_above = false;
	self->monsterinfo.fly_acceleration = 0.0f;
	self->monsterinfo.fly_recovery_time = 0_ms;

	if (was_climbing)
	{
		self->monsterinfo.melee_debounce_time = level.time + ACTOR_LADDER_REMOUNT_COOLDOWN;
		self->velocity = {};
		self->monsterinfo.fly_ideal_position = self->s.origin;
		self->monsterinfo.fly_position_time = level.time;
		self->monsterinfo.move_block_counter = 0;
		M_CheckGround(self, MASK_MONSTERSOLID);
		gi.linkentity(self);
	}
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
		if (!alive && (ent->monsterinfo.aiflags & AI_ACTOR_CLIMBING))
			Actor_CancelLadder(ent);
		else if (!(ent->monsterinfo.aiflags & AI_ACTOR_CLIMBING) && (ent->flags & FL_FLY))
			ent->flags &= ~FL_FLY;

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
	if (Actor_IsOnLadder(self))
		return;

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
	if (Actor_IsOnLadder(self))
		return;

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
	if (Actor_IsOnLadder(self))
		return;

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

	if (self->monsterinfo.active_move == &actor_move_jump || Actor_IsOnLadder(self))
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
	Actor_CancelLadder(self);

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
	if (Actor_IsOnLadder(self))
		return;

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
	if (!door || !door->inuse)
		return false;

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

		if (!self->inuse || !door->inuse)
			return false;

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
	if (self->groundentity && self->groundentity != world && self->groundentity->inuse &&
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
			tr.ent && tr.ent->inuse && tr.ent->classname && !strncmp(tr.ent->classname, "func_plat", 9))
		{
			plat = tr.ent;
		}
	}

	if (plat && plat->inuse && plat->use)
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

struct actor_ladder_hit_t
{
	bool valid = false;
	vec3_t normal = {};
	vec3_t climb_pos = {};
	vec3_t mount_pos = {};
	float climb_dir = 0.0f;
	bool needs_mount_glide = false;
};

static void Actor_EmitLadderStepSound(edict_t *self, bool force = false)
{
	if (!self || !self->inuse)
		return;

	if (!force)
	{
		if (level.time < self->monsterinfo.fly_recovery_time)
			return;
		if (fabsf(self->s.origin[2] - self->monsterinfo.fly_min_distance) < ACTOR_LADDER_STEP_DIST)
			return;
	}

	self->s.event = EV_LADDER_STEP;
	self->monsterinfo.fly_min_distance = self->s.origin[2];
	self->monsterinfo.fly_recovery_time = level.time + ACTOR_LADDER_SOUND_DEBOUNCE;
}

static bool Actor_SanitizeLadderNormal(const vec3_t &plane_normal, const vec3_t &probe_dir, vec3_t &out_normal)
{
	vec3_t n = { plane_normal[0], plane_normal[1], 0.0f };
	if (n.lengthSquared() < 0.25f)
		n = { -probe_dir[0], -probe_dir[1], 0.0f };

	float len = n.length();
	if (len < 0.01f)
		return false;

	out_normal = n / len;
	return true;
}

static bool Actor_ProbeLadderBrush(edict_t *self, const vec3_t &start, const vec3_t &dir, float reach, trace_t &out_tr)
{
	vec3_t end = start + (dir * reach);
	out_tr = gi.trace(start, self->mins, self->maxs, end, self, CONTENTS_LADDER);
	return (out_tr.startsolid || out_tr.fraction < 1.0f) && (out_tr.contents & CONTENTS_LADDER);
}

static bool Actor_ValidateLadderStandoff(edict_t *self, const vec3_t &candidate, const vec3_t &normal, vec3_t &out_pos, bool *blocked_by_ladder_ally = nullptr)
{
	static constexpr float offsets[] = { 0.0f, 2.0f, 5.0f, 10.0f, 16.0f };

	for (float offset : offsets)
	{
		vec3_t pt = candidate + (normal * offset);
		trace_t occ = gi.trace(pt, self->mins, self->maxs, pt, self, MASK_MONSTERSOLID);
		if (occ.startsolid || occ.allsolid)
		{
			if (blocked_by_ladder_ally && occ.ent && Actor_IsFriendlyEntity(occ.ent) && Actor_EntityIsOnLadder(occ.ent))
				*blocked_by_ladder_ally = true;
			continue;
		}

		trace_t ladder_check;
		if (Actor_ProbeLadderBrush(self, pt, -normal, 26.0f, ladder_check))
		{
			out_pos = pt;
			return true;
		}
	}

	return false;
}

static bool Actor_VerifyLadderVerticalSpan(edict_t *self, const vec3_t &climb_pos, const vec3_t &normal, float climb_dir, bool *blocked_by_ladder_ally = nullptr)
{
	float span_step = climb_dir > 0.0f ? 32.0f : -32.0f;
	trace_t vert_tr = gi.trace(climb_pos, self->mins, self->maxs, climb_pos + vec3_t { 0.0f, 0.0f, span_step }, self, MASK_MONSTERSOLID);
	if (vert_tr.startsolid || vert_tr.allsolid)
		return false;

	if (vert_tr.fraction < 0.65f)
	{
		if (blocked_by_ladder_ally && vert_tr.ent && Actor_IsFriendlyEntity(vert_tr.ent) && Actor_EntityIsOnLadder(vert_tr.ent))
			*blocked_by_ladder_ally = true;
		return false;
	}

	vec3_t check_pt = climb_pos + vec3_t { 0.0f, 0.0f, climb_dir > 0.0f ? 24.0f : -24.0f };
	trace_t ladder_tr;
	if (Actor_ProbeLadderBrush(self, check_pt, -normal, 28.0f, ladder_tr))
		return true;

	if (climb_dir < 0.0f)
	{
		vec3_t lower_pt = climb_pos + vec3_t { 0.0f, 0.0f, -40.0f };
		if (Actor_ProbeLadderBrush(self, lower_pt, -normal, 28.0f, ladder_tr))
			return true;
	}

	return false;
}

static bool Actor_FindLadderTopExit(edict_t *self, const vec3_t &normal, const vec3_t &goal_pos, float climb_dir, vec3_t &out_exit)
{
	vec3_t right = { -normal[1], normal[0], 0.0f };
	vec3_t dirs[5];
	int32_t dir_count = 0;

	vec3_t to_goal = goal_pos - self->s.origin;
	to_goal[2] = 0.0f;
	float goal_horiz = to_goal.length();
	if (goal_horiz > 8.0f)
		to_goal /= goal_horiz;
	else
		to_goal = {};

	if (climb_dir > 0.0f)
	{
		dirs[dir_count++] = -normal;
		if (goal_horiz > 8.0f && to_goal.dot(-normal) < 0.92f)
			dirs[dir_count++] = to_goal;
		dirs[dir_count++] = right;
		dirs[dir_count++] = -right;
		dirs[dir_count++] = normal;
	}
	else
	{
		if (goal_horiz > 8.0f)
			dirs[dir_count++] = to_goal;
		dirs[dir_count++] = normal;
		dirs[dir_count++] = right;
		dirs[dir_count++] = -right;
		dirs[dir_count++] = -normal;
	}

	static constexpr float lifts[] = { 0.0f, 14.0f, 28.0f };
	static constexpr float step_dists[] = { 36.0f, 48.0f, 62.0f };

	for (int32_t i = 0; i < dir_count; i++)
	{
		const vec3_t &dir = dirs[i];
		for (float lift : lifts)
		{
			vec3_t up_end = self->s.origin + vec3_t { 0.0f, 0.0f, lift };
			trace_t up_tr = gi.trace(self->s.origin, self->mins, self->maxs, up_end, self, MASK_MONSTERSOLID);
			if (up_tr.startsolid || up_tr.allsolid)
				continue;
			if (lift > 0.0f && up_tr.fraction < 0.75f)
				continue;

			for (float step_d : step_dists)
			{
				vec3_t fwd_end = up_tr.endpos + (dir * step_d);
				trace_t fwd_tr = gi.trace(up_tr.endpos, self->mins, self->maxs, fwd_end, self, MASK_MONSTERSOLID);
				if (fwd_tr.startsolid || fwd_tr.allsolid)
					continue;

				vec3_t moved = fwd_tr.endpos - up_tr.endpos;
				moved[2] = 0.0f;
				if (moved.length() < 22.0f)
					continue;

				vec3_t floor_end = fwd_tr.endpos - vec3_t { 0.0f, 0.0f, 60.0f };
				trace_t floor_tr = gi.trace(fwd_tr.endpos, self->mins, self->maxs, floor_end, self, MASK_MONSTERSOLID | MASK_WATER);
				if (floor_tr.fraction == 1.0f || floor_tr.startsolid || floor_tr.allsolid)
					continue;
				if (floor_tr.plane.normal[2] < 0.7f)
					continue;
				if (floor_tr.contents & CONTENTS_LADDER)
					continue;
				if (!Actor_LandingIsSafe(self, floor_tr.endpos))
					continue;

				float min_floor_z = climb_dir > 0.0f ? (self->s.origin[2] - 32.0f) : (self->s.origin[2] - 28.0f);
				if (floor_tr.endpos[2] < min_floor_z)
					continue;

				// Keep the elevated clearance Z when mantling over protruding top rails; the final touchdown drops onto the floor.
				out_exit = { floor_tr.endpos[0], floor_tr.endpos[1], max(floor_tr.endpos[2], up_tr.endpos[2]) };
				return true;
			}
		}
	}

	return false;
}

static bool Actor_FindLadderBottomStepOff(edict_t *self, const vec3_t &normal, const vec3_t &floor_pos, vec3_t &out_exit)
{
	vec3_t right = { -normal[1], normal[0], 0.0f };
	const vec3_t dirs[] = { normal, right, -right };

	for (const vec3_t &dir : dirs)
	{
		vec3_t step_end = floor_pos + (dir * 22.0f);
		trace_t fwd_tr = gi.trace(floor_pos, self->mins, self->maxs, step_end, self, MASK_MONSTERSOLID);
		if (fwd_tr.startsolid || fwd_tr.allsolid || fwd_tr.fraction < 0.65f)
			continue;

		vec3_t down_end = fwd_tr.endpos - vec3_t { 0.0f, 0.0f, 32.0f };
		trace_t floor_tr = gi.trace(fwd_tr.endpos, self->mins, self->maxs, down_end, self, MASK_MONSTERSOLID | MASK_WATER);
		if (floor_tr.fraction < 1.0f && !floor_tr.startsolid &&
			floor_tr.plane.normal[2] >= 0.7f &&
			!(floor_tr.contents & CONTENTS_LADDER) &&
			Actor_LandingIsSafe(self, floor_tr.endpos))
		{
			out_exit = floor_tr.endpos;
			return true;
		}
	}

	return false;
}

static void Actor_FinishLadderClimb(edict_t *self)
{
	if (!self || !self->inuse)
		return;

	Actor_CancelLadder(self);

	if (self->health <= 0 || self->deadflag)
		return;

	if (self->enemy && self->enemy->inuse)
	{
		actor_run(self);
		return;
	}

	if ((self->monsterinfo.aiflags & AI_ACTOR_FOLLOW) && self->goalentity && self->goalentity->inuse)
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

static vec3_t Actor_ResolveLadderGoalPos(edict_t *self)
{
	if (self->enemy && self->enemy->inuse)
		return self->enemy->s.origin;

	if ((self->monsterinfo.aiflags & AI_ACTOR_FOLLOW) && self->target_ent && self->target_ent->inuse)
	{
		if (self->goalentity && self->goalentity->inuse && self->goalentity != self->target_ent)
		{
			float climb_dir = self->movedir[2];
			float escort_z = self->target_ent->s.origin[2];
			float goal_z = self->goalentity->s.origin[2];
			if ((climb_dir > 0.0f && escort_z > goal_z) || (climb_dir < 0.0f && escort_z < goal_z))
				return self->target_ent->s.origin;
		}
		else
		{
			return self->target_ent->s.origin;
		}
	}

	if (self->goalentity && self->goalentity->inuse)
		return self->goalentity->s.origin;

	return self->pos1;
}

static void ai_actor_ladder(edict_t *self, float dist)
{
	if (!self || !self->inuse || self->health <= 0 || self->deadflag)
	{
		Actor_CancelLadder(self);
		return;
	}

	if (!(self->monsterinfo.aiflags & AI_ACTOR_CLIMBING))
	{
		Actor_FinishLadderClimb(self);
		return;
	}

	self->flags |= FL_FLY;
	self->velocity = {};
	self->groundentity = nullptr;

	float step = dist > 0.0f ? dist : (ACTOR_LADDER_CLIMB_SPEED * self->monsterinfo.scale / max(1.0f, static_cast<float>(gi.tick_rate / 10)));
	vec3_t normal = { self->movedir[0], self->movedir[1], 0.0f };
	if (normal.lengthSquared() < 0.01f)
	{
		Actor_FinishLadderClimb(self);
		return;
	}
	normal.normalize();
	float climb_dir = self->movedir[2] >= 0.0f ? 1.0f : -1.0f;

	vec3_t goal_pos = Actor_ResolveLadderGoalPos(self);
	self->pos1[2] = goal_pos[2];

	// Phase 1 / Phase 3: Smooth mount glide onto shaft OR smooth mantle/step-off dismount onto landing floor.
	if (self->monsterinfo.fly_pinned)
	{
		bool dismounting = self->monsterinfo.fly_above;
		vec3_t to_wp = self->pos2 - self->s.origin;
		float wp_dist = to_wp.length();

		if (dismounting)
		{
			vec3_t exit_horiz = { to_wp[0], to_wp[1], 0.0f };
			if (exit_horiz.lengthSquared() > 4.0f)
				self->ideal_yaw = vectoyaw(exit_horiz);
		}
		else
		{
			self->ideal_yaw = vectoyaw(-normal);
		}
		M_ChangeYaw(self);

		if (wp_dist <= 4.0f)
		{
			trace_t snap_tr = gi.trace(self->s.origin, self->mins, self->maxs, self->pos2, self, MASK_MONSTERSOLID);
			if (!snap_tr.startsolid && !snap_tr.allsolid)
			{
				self->s.origin = snap_tr.endpos;
				gi.linkentity(self);
				G_TouchTriggers(self);
			}

			if (dismounting)
			{
				trace_t drop_tr = gi.trace(self->s.origin, self->mins, self->maxs, self->s.origin - vec3_t { 0.0f, 0.0f, 56.0f }, self, MASK_MONSTERSOLID);
				if (drop_tr.fraction < 1.0f && !drop_tr.startsolid && drop_tr.plane.normal[2] >= 0.7f)
					self->s.origin = drop_tr.endpos;
				Actor_FinishLadderClimb(self);
				return;
			}

			self->monsterinfo.fly_pinned = false;
			self->monsterinfo.fly_above = false;
			self->monsterinfo.fly_acceleration = 0.0f;
			self->monsterinfo.aiflags &= ~AI_HOLD_FRAME;
			Actor_EmitLadderStepSound(self, true);
			return;
		}

		// Lift vertically first whenever a mount/mantle waypoint sits above a top rail/lip.
		vec3_t move_step;
		float glide_speed = step * (dismounting ? 1.25f : 1.15f);
		if (to_wp[2] > 4.0f)
		{
			float dz = min(to_wp[2], glide_speed);
			move_step = { 0.0f, 0.0f, dz };
		}
		else
		{
			move_step = to_wp * min(1.0f, glide_speed / wp_dist);
		}

		trace_t glide_tr = gi.trace(self->s.origin, self->mins, self->maxs, self->s.origin + move_step, self, MASK_MONSTERSOLID);
		if (!glide_tr.startsolid && !glide_tr.allsolid && glide_tr.fraction > 0.1f)
		{
			self->s.origin = glide_tr.endpos;
			self->monsterinfo.fly_acceleration = 0.0f;
			self->monsterinfo.aiflags &= ~AI_HOLD_FRAME;
			gi.linkentity(self);
			G_TouchTriggers(self);
			return;
		}

		// Blocked while gliding: yield politely to allies, or land if we already have solid floor underneath.
		if (glide_tr.ent && Actor_IsFriendlyEntity(glide_tr.ent))
		{
			if (dismounting)
			{
				trace_t floor_tr = gi.trace(self->s.origin, self->mins, self->maxs, self->s.origin - vec3_t { 0.0f, 0.0f, 20.0f }, self, MASK_MONSTERSOLID);
				if (floor_tr.fraction < 1.0f && !floor_tr.startsolid && floor_tr.plane.normal[2] >= 0.7f && !(floor_tr.contents & CONTENTS_LADDER))
				{
					self->s.origin = floor_tr.endpos;
					Actor_FinishLadderClimb(self);
					return;
				}
			}

			self->monsterinfo.aiflags |= AI_HOLD_FRAME;
			self->monsterinfo.fly_acceleration += gi.frame_time_s;
			if (self->monsterinfo.fly_acceleration < 2.5f)
				return;
		}

		Actor_FinishLadderClimb(self);
		return;
	}

	// Phase 2: Active vertical ladder climbing.
	self->ideal_yaw = vectoyaw(-normal);
	M_ChangeYaw(self);

	// Gently stay centered/aligned against the ladder standoff XY while tracking angled/offset rungs.
	trace_t face_tr;
	bool has_chest_ladder = Actor_ProbeLadderBrush(self, self->s.origin + vec3_t { 0.0f, 0.0f, 4.0f }, -normal, 28.0f, face_tr);
	if (has_chest_ladder && !face_tr.startsolid)
	{
		vec3_t refreshed_normal;
		if (Actor_SanitizeLadderNormal(face_tr.plane.normal, -normal, refreshed_normal))
		{
			normal = refreshed_normal;
			self->movedir[0] = normal[0];
			self->movedir[1] = normal[1];
		}

		vec3_t desired_xy = face_tr.endpos + (normal * 2.0f);
		vec3_t horiz_err = { desired_xy[0] - self->s.origin[0], desired_xy[1] - self->s.origin[1], 0.0f };
		float err_len = horiz_err.length();
		if (err_len > 1.5f && err_len < 24.0f)
		{
			vec3_t nudge = horiz_err * min(1.0f, 2.0f / err_len);
			trace_t align_tr = gi.trace(self->s.origin, self->mins, self->maxs, self->s.origin + nudge, self, MASK_MONSTERSOLID);
			if (!align_tr.startsolid && !align_tr.allsolid && align_tr.fraction > 0.5f)
				self->s.origin = align_tr.endpos;
		}
	}

	trace_t feet_tr;
	bool has_feet_ladder = Actor_ProbeLadderBrush(self, self->s.origin + vec3_t { 0.0f, 0.0f, -16.0f }, -normal, 28.0f, feet_tr);

	if (climb_dir > 0.0f)
	{
		// Check for top or target-level floor dismount when approaching the top of the rungs or target elevation.
		bool near_top = !has_chest_ladder || (self->s.origin[2] >= goal_pos[2] - 8.0f);
		if (near_top)
		{
			vec3_t exit_pos;
			if (Actor_FindLadderTopExit(self, normal, goal_pos, climb_dir, exit_pos))
			{
				self->pos2 = exit_pos;
				self->monsterinfo.fly_pinned = true;
				self->monsterinfo.fly_above = true;
				self->monsterinfo.fly_acceleration = 0.0f;
				self->monsterinfo.aiflags &= ~AI_HOLD_FRAME;
				return;
			}
		}

		if (!has_chest_ladder && !has_feet_ladder)
		{
			vec3_t exit_pos;
			if (Actor_FindLadderTopExit(self, normal, goal_pos, climb_dir, exit_pos))
			{
				self->pos2 = exit_pos;
				self->monsterinfo.fly_pinned = true;
				self->monsterinfo.fly_above = true;
				self->monsterinfo.fly_acceleration = 0.0f;
				self->monsterinfo.aiflags &= ~AI_HOLD_FRAME;
				return;
			}

			Actor_FinishLadderClimb(self);
			return;
		}

		trace_t up_tr = gi.trace(self->s.origin, self->mins, self->maxs, self->s.origin + vec3_t { 0.0f, 0.0f, step }, self, MASK_MONSTERSOLID);
		if (!up_tr.startsolid && !up_tr.allsolid && up_tr.fraction >= 0.8f)
		{
			self->s.origin = up_tr.endpos;
			self->monsterinfo.fly_acceleration = 0.0f;
			self->monsterinfo.aiflags &= ~AI_HOLD_FRAME;
			gi.linkentity(self);
			G_TouchTriggers(self);
			Actor_EmitLadderStepSound(self);
			return;
		}

		// Politely pause on the rungs if a player or fellow marine is directly above us.
		if (up_tr.ent && Actor_IsFriendlyEntity(up_tr.ent))
		{
			self->monsterinfo.aiflags |= AI_HOLD_FRAME;
			self->monsterinfo.fly_acceleration += gi.frame_time_s;
			if (self->monsterinfo.fly_acceleration >= ACTOR_LADDER_WAIT_TIMEOUT)
			{
				self->movedir[2] = -1.0f;
				self->monsterinfo.fly_acceleration = 0.0f;
				self->monsterinfo.aiflags &= ~AI_HOLD_FRAME;
			}
			return;
		}

		// Hit a ceiling, top lip, or protruding top bracket: try dismounting first, then nudging outward around a bracket.
		vec3_t exit_pos;
		if (Actor_FindLadderTopExit(self, normal, goal_pos, climb_dir, exit_pos))
		{
			self->pos2 = exit_pos;
			self->monsterinfo.fly_pinned = true;
			self->monsterinfo.fly_above = true;
			self->monsterinfo.fly_acceleration = 0.0f;
			self->monsterinfo.aiflags &= ~AI_HOLD_FRAME;
			return;
		}

		vec3_t out_pt = self->s.origin + (normal * 6.0f);
		trace_t out_tr = gi.trace(self->s.origin, self->mins, self->maxs, out_pt, self, MASK_MONSTERSOLID);
		trace_t clear_up = gi.trace(out_tr.endpos, self->mins, self->maxs, out_tr.endpos + vec3_t { 0.0f, 0.0f, step }, self, MASK_MONSTERSOLID);
		trace_t keep_ladder;
		if (!out_tr.startsolid && out_tr.fraction > 0.5f && clear_up.fraction >= 0.8f &&
			Actor_ProbeLadderBrush(self, clear_up.endpos, -normal, 28.0f, keep_ladder))
		{
			self->s.origin = clear_up.endpos;
			self->monsterinfo.fly_acceleration = 0.0f;
			self->monsterinfo.aiflags &= ~AI_HOLD_FRAME;
			gi.linkentity(self);
			G_TouchTriggers(self);
			Actor_EmitLadderStepSound(self);
			return;
		}

		// Blocked by an impassable hatch or low ceiling: reverse cleanly and climb back down.
		self->monsterinfo.aiflags |= AI_HOLD_FRAME;
		self->monsterinfo.fly_acceleration += gi.frame_time_s;
		if (self->monsterinfo.fly_acceleration >= 0.6f)
		{
			self->movedir[2] = -1.0f;
			self->monsterinfo.fly_acceleration = 0.0f;
			self->monsterinfo.aiflags &= ~AI_HOLD_FRAME;
		}
	}
	else
	{
		// Climbing DOWN: check for reaching an intermediate deck at our goal's elevation.
		if (self->s.origin[2] <= goal_pos[2] + 8.0f)
		{
			vec3_t exit_pos;
			if (Actor_FindLadderTopExit(self, normal, goal_pos, climb_dir, exit_pos) &&
				fabsf(exit_pos[2] - goal_pos[2]) <= 36.0f)
			{
				self->pos2 = exit_pos;
				self->monsterinfo.fly_pinned = true;
				self->monsterinfo.fly_above = true;
				self->monsterinfo.fly_acceleration = 0.0f;
				self->monsterinfo.aiflags &= ~AI_HOLD_FRAME;
				return;
			}
		}

		trace_t down_tr = gi.trace(self->s.origin, self->mins, self->maxs, self->s.origin - vec3_t { 0.0f, 0.0f, step + 2.0f }, self, MASK_MONSTERSOLID | MASK_WATER);
		if (!down_tr.startsolid && !down_tr.allsolid && down_tr.fraction < 1.0f && down_tr.plane.normal[2] >= 0.7f)
		{
			if (down_tr.ent && Actor_IsFriendlyEntity(down_tr.ent))
			{
				self->monsterinfo.aiflags |= AI_HOLD_FRAME;
				self->monsterinfo.fly_acceleration += gi.frame_time_s;
				if (self->monsterinfo.fly_acceleration >= ACTOR_LADDER_WAIT_TIMEOUT)
				{
					vec3_t step_off;
					if (Actor_FindLadderBottomStepOff(self, normal, self->s.origin, step_off))
					{
						self->pos2 = step_off;
						self->monsterinfo.fly_pinned = true;
						self->monsterinfo.fly_above = true;
						self->monsterinfo.fly_acceleration = 0.0f;
						self->monsterinfo.aiflags &= ~AI_HOLD_FRAME;
					}
					else
					{
						self->movedir[2] = 1.0f;
						self->monsterinfo.fly_acceleration = 0.0f;
						self->monsterinfo.aiflags &= ~AI_HOLD_FRAME;
					}
				}
				return;
			}

			// Reached solid floor at the bottom of the ladder: step smoothly clear of the ladder base.
			self->s.origin = down_tr.endpos;
			gi.linkentity(self);
			G_TouchTriggers(self);

			vec3_t step_off;
			if (Actor_FindLadderBottomStepOff(self, normal, self->s.origin, step_off))
			{
				self->pos2 = step_off;
				self->monsterinfo.fly_pinned = true;
				self->monsterinfo.fly_above = true;
				self->monsterinfo.fly_acceleration = 0.0f;
				self->monsterinfo.aiflags &= ~AI_HOLD_FRAME;
				return;
			}

			Actor_FinishLadderClimb(self);
			return;
		}

		if (!has_chest_ladder && !has_feet_ladder)
		{
			Actor_FinishLadderClimb(self);
			return;
		}

		trace_t move_down = gi.trace(self->s.origin, self->mins, self->maxs, self->s.origin - vec3_t { 0.0f, 0.0f, step }, self, MASK_MONSTERSOLID);
		if (!move_down.startsolid && !move_down.allsolid && move_down.fraction >= 0.8f)
		{
			self->s.origin = move_down.endpos;
			self->monsterinfo.fly_acceleration = 0.0f;
			self->monsterinfo.aiflags &= ~AI_HOLD_FRAME;
			gi.linkentity(self);
			G_TouchTriggers(self);
			Actor_EmitLadderStepSound(self);
			return;
		}

		if (move_down.ent && Actor_IsFriendlyEntity(move_down.ent))
		{
			self->monsterinfo.aiflags |= AI_HOLD_FRAME;
			self->monsterinfo.fly_acceleration += gi.frame_time_s;
			if (self->monsterinfo.fly_acceleration >= ACTOR_LADDER_WAIT_TIMEOUT)
			{
				self->movedir[2] = 1.0f;
				self->monsterinfo.fly_acceleration = 0.0f;
				self->monsterinfo.aiflags &= ~AI_HOLD_FRAME;
			}
			return;
		}

		// Try clearing a protruding lower bracket before releasing cleanly.
		vec3_t out_pt = self->s.origin + (normal * 6.0f);
		trace_t out_tr = gi.trace(self->s.origin, self->mins, self->maxs, out_pt, self, MASK_MONSTERSOLID);
		trace_t clear_down = gi.trace(out_tr.endpos, self->mins, self->maxs, out_tr.endpos - vec3_t { 0.0f, 0.0f, step }, self, MASK_MONSTERSOLID);
		if (!out_tr.startsolid && out_tr.fraction > 0.5f && clear_down.fraction >= 0.8f)
		{
			self->s.origin = clear_down.endpos;
			self->monsterinfo.fly_acceleration = 0.0f;
			self->monsterinfo.aiflags &= ~AI_HOLD_FRAME;
			gi.linkentity(self);
			G_TouchTriggers(self);
			Actor_EmitLadderStepSound(self);
			return;
		}

		Actor_FinishLadderClimb(self);
	}
}

mframe_t actor_frames_ladder[] = {
	{ ai_actor_ladder, ACTOR_LADDER_CLIMB_SPEED },
	{ ai_actor_ladder, ACTOR_LADDER_CLIMB_SPEED },
	{ ai_actor_ladder, ACTOR_LADDER_CLIMB_SPEED },
	{ ai_actor_ladder, ACTOR_LADDER_CLIMB_SPEED },
	{ ai_actor_ladder, ACTOR_LADDER_CLIMB_SPEED },
	{ ai_actor_ladder, ACTOR_LADDER_CLIMB_SPEED }
};
MMOVE_T(actor_move_ladder) = { ACTOR_FRAME_WALK_FIRST, ACTOR_FRAME_WALK_LAST, actor_frames_ladder, nullptr };

static void Actor_BeginLadderClimb(edict_t *self, const actor_ladder_hit_t &hit, float target_z)
{
	monster_done_dodge(self);

	self->flags |= FL_FLY;
	self->monsterinfo.aiflags |= AI_ACTOR_CLIMBING;
	self->monsterinfo.aiflags &= ~(AI_HOLD_FRAME | AI_PATHING);
	self->velocity = {};
	self->groundentity = nullptr;
	self->movedir = { hit.normal[0], hit.normal[1], hit.climb_dir };
	self->pos1 = { hit.climb_pos[0], hit.climb_pos[1], target_z };
	self->ideal_yaw = vectoyaw(-hit.normal);
	self->monsterinfo.fly_acceleration = 0.0f;
	self->monsterinfo.fly_recovery_time = 0_ms;
	self->monsterinfo.fly_min_distance = self->s.origin[2];

	if (hit.needs_mount_glide)
	{
		self->pos2 = hit.mount_pos;
		self->monsterinfo.fly_pinned = true;
		self->monsterinfo.fly_above = false;
	}
	else
	{
		trace_t align_tr = gi.trace(self->s.origin, self->mins, self->maxs, hit.climb_pos, self, MASK_MONSTERSOLID);
		if (!align_tr.startsolid && !align_tr.allsolid)
			self->s.origin = align_tr.endpos;
		self->monsterinfo.fly_pinned = false;
		self->monsterinfo.fly_above = false;
		Actor_EmitLadderStepSound(self, true);
	}

	M_SetAnimation(self, &actor_move_ladder, true);
	gi.linkentity(self);
}

static bool Actor_ProbeLadderUp(edict_t *self, float search_yaw, float reach, actor_ladder_hit_t &out, bool *blocked_by_ladder_ally)
{
	// Search all 360 degrees prioritized toward search_yaw so an actor right at a ladder
	// mounts immediately even if the elevated goal moved off to the side or behind the ladder.
	static constexpr float yaw_offsets[] = {
		0.0f, 30.0f, -30.0f, 60.0f, -60.0f, 90.0f, -90.0f, 120.0f, -120.0f, 150.0f, -150.0f, 180.0f
	};
	static constexpr float height_offsets[] = { 0.0f, 16.0f };

	for (float yaw_off : yaw_offsets)
	{
		vec3_t fwd;
		AngleVectors(vec3_t { 0.0f, anglemod(search_yaw + yaw_off), 0.0f }, fwd, nullptr, nullptr);

		for (float h_off : height_offsets)
		{
			vec3_t start = self->s.origin + vec3_t { 0.0f, 0.0f, h_off };
			trace_t tr;
			if (!Actor_ProbeLadderBrush(self, start, fwd, reach, tr))
				continue;

			vec3_t normal;
			vec3_t candidate;
			if (tr.startsolid)
			{
				// Standing inside a non-solid CONTENTS_LADDER volume: find the backing wall normal.
				trace_t wall_tr = gi.trace(start, self->mins, self->maxs, start + (fwd * 32.0f), self, MASK_MONSTERSOLID);
				if (wall_tr.fraction < 1.0f && !wall_tr.startsolid &&
					Actor_SanitizeLadderNormal(wall_tr.plane.normal, fwd, normal))
				{
					candidate = { wall_tr.endpos[0], wall_tr.endpos[1], self->s.origin[2] };
				}
				else if (Actor_SanitizeLadderNormal(-fwd, fwd, normal))
				{
					candidate = self->s.origin;
				}
				else
				{
					continue;
				}
			}
			else
			{
				if (!Actor_SanitizeLadderNormal(tr.plane.normal, fwd, normal))
					continue;
				candidate = { tr.endpos[0] + normal[0] * 2.0f, tr.endpos[1] + normal[1] * 2.0f, self->s.origin[2] };
			}

			vec3_t climb_pos;
			if (!Actor_ValidateLadderStandoff(self, candidate, normal, climb_pos, blocked_by_ladder_ally))
				continue;

			trace_t path_tr = gi.trace(self->s.origin, self->mins, self->maxs, climb_pos, self, MASK_MONSTERSOLID);
			if (path_tr.startsolid || path_tr.allsolid || path_tr.fraction < 0.75f)
			{
				if (blocked_by_ladder_ally && path_tr.ent && Actor_IsFriendlyEntity(path_tr.ent) && Actor_EntityIsOnLadder(path_tr.ent))
					*blocked_by_ladder_ally = true;
				continue;
			}

			if (!Actor_VerifyLadderVerticalSpan(self, climb_pos, normal, 1.0f, blocked_by_ladder_ally))
				continue;

			out.valid = true;
			out.normal = normal;
			out.climb_pos = climb_pos;
			out.mount_pos = climb_pos;
			out.climb_dir = 1.0f;
			out.needs_mount_glide = (climb_pos - self->s.origin).lengthSquared() > 36.0f;
			return true;
		}
	}

	return false;
}

static bool Actor_ProbeLadderDown(edict_t *self, float search_yaw, actor_ladder_hit_t &out, bool *blocked_by_ladder_ally)
{
	static constexpr float yaw_offsets[] = {
		0.0f, 30.0f, -30.0f, 60.0f, -60.0f, 90.0f, -90.0f, 120.0f, -120.0f, 150.0f, -150.0f, 180.0f
	};
	static constexpr float step_dists[] = { 36.0f, 48.0f, 62.0f, 78.0f };

	for (float yaw_off : yaw_offsets)
	{
		vec3_t fwd, right;
		AngleVectors(vec3_t { 0.0f, anglemod(search_yaw + yaw_off), 0.0f }, fwd, right, nullptr);

		for (float step_d : step_dists)
		{
			vec3_t launch_origin = self->s.origin;
			vec3_t ledge_over = launch_origin + (fwd * step_d);
			trace_t over_tr = gi.trace(launch_origin, self->mins, self->maxs, ledge_over, self, MASK_MONSTERSOLID);

			// Clear top ladder handles sticking up 16-24u above a ledge edge.
			if (over_tr.fraction < 1.0f && (over_tr.contents & CONTENTS_LADDER))
			{
				vec3_t lifted = self->s.origin + vec3_t { 0.0f, 0.0f, 24.0f };
				trace_t lift_tr = gi.trace(self->s.origin, self->mins, self->maxs, lifted, self, MASK_MONSTERSOLID);
				if (!lift_tr.startsolid && lift_tr.fraction >= 0.8f)
				{
					launch_origin = lift_tr.endpos;
					ledge_over = launch_origin + (fwd * step_d);
					over_tr = gi.trace(launch_origin, self->mins, self->maxs, ledge_over, self, MASK_MONSTERSOLID);
				}
			}

			if (over_tr.startsolid || over_tr.allsolid || over_tr.fraction < 0.9f)
			{
				if (blocked_by_ladder_ally && over_tr.ent && Actor_IsFriendlyEntity(over_tr.ent) && Actor_EntityIsOnLadder(over_tr.ent))
					*blocked_by_ladder_ally = true;
				continue;
			}

			ledge_over = over_tr.endpos;

			// Confirm there is an actual drop below ledge_over (not flat solid floor).
			trace_t drop_check = gi.trace(ledge_over, self->mins, self->maxs, ledge_over - vec3_t { 0.0f, 0.0f, 44.0f }, self, MASK_MONSTERSOLID);
			if (drop_check.fraction < 0.5f && !(drop_check.contents & CONTENTS_LADDER))
				continue;

			vec3_t below_pt = { ledge_over[0], ledge_over[1], self->absmin[2] - 28.0f };
			const vec3_t probe_dirs[] = { -fwd, fwd, right, -right };

			for (const vec3_t &pdir : probe_dirs)
			{
				trace_t tr;
				if (!Actor_ProbeLadderBrush(self, below_pt, pdir, 48.0f, tr))
					continue;

				vec3_t normal;
				if (!Actor_SanitizeLadderNormal(tr.startsolid ? -pdir : tr.plane.normal, pdir, normal))
					continue;

				vec3_t cand = tr.startsolid
					? vec3_t { below_pt[0], below_pt[1], self->absmin[2] - 12.0f }
					: vec3_t { tr.endpos[0] + normal[0] * 2.0f, tr.endpos[1] + normal[1] * 2.0f, self->absmin[2] - 12.0f };

				vec3_t climb_pos;
				if (!Actor_ValidateLadderStandoff(self, cand, normal, climb_pos, blocked_by_ladder_ally))
					continue;

				vec3_t mount_pos = { climb_pos[0], climb_pos[1], launch_origin[2] };
				trace_t to_mount = gi.trace(launch_origin, self->mins, self->maxs, mount_pos, self, MASK_MONSTERSOLID);
				if (to_mount.startsolid || to_mount.allsolid || to_mount.fraction < 0.9f)
				{
					if (blocked_by_ladder_ally && to_mount.ent && Actor_IsFriendlyEntity(to_mount.ent) && Actor_EntityIsOnLadder(to_mount.ent))
						*blocked_by_ladder_ally = true;
					continue;
				}

				trace_t into_shaft = gi.trace(mount_pos, self->mins, self->maxs, climb_pos, self, MASK_MONSTERSOLID);
				if (into_shaft.startsolid || into_shaft.allsolid || into_shaft.fraction < 0.9f)
				{
					if (blocked_by_ladder_ally && into_shaft.ent && Actor_IsFriendlyEntity(into_shaft.ent) && Actor_EntityIsOnLadder(into_shaft.ent))
						*blocked_by_ladder_ally = true;
					continue;
				}

				if (!Actor_VerifyLadderVerticalSpan(self, climb_pos, normal, -1.0f, blocked_by_ladder_ally))
					continue;

				out.valid = true;
				out.normal = normal;
				out.climb_pos = climb_pos;
				out.mount_pos = mount_pos;
				out.climb_dir = -1.0f;
				out.needs_mount_glide = true;
				return true;
			}
		}
	}

	return false;
}

bool Actor_TryStartLadder(edict_t *self, edict_t *goal, float dist)
{
	if (!self || !self->inuse || self->health <= 0 || self->deadflag)
		return false;

	if (Actor_IsOnLadder(self))
		return true;

	if (self->monsterinfo.aiflags & AI_STAND_GROUND)
		return false;

	if (!self->groundentity || self->monsterinfo.active_move == &actor_move_jump)
		return false;

	if (self->monsterinfo.melee_debounce_time > level.time)
		return false;

	if (!goal || !goal->inuse)
		return false;

	float target_z = goal->s.origin[2];
	float dz = target_z - self->s.origin[2];

	// When approaching a breadcrumb or ladder-entry waypoint, look ahead to the escort/movetarget elevation.
	if ((self->monsterinfo.aiflags & AI_ACTOR_FOLLOW) && self->target_ent && self->target_ent->inuse && goal != self->target_ent)
	{
		float escort_dz = self->target_ent->s.origin[2] - self->s.origin[2];
		if (fabsf(dz) < ACTOR_LADDER_MIN_DZ && fabsf(escort_dz) >= ACTOR_LADDER_MIN_DZ)
		{
			target_z = self->target_ent->s.origin[2];
			dz = escort_dz;
		}
	}
	else if (self->movetarget && self->movetarget->inuse && goal != self->movetarget)
	{
		float move_dz = self->movetarget->s.origin[2] - self->s.origin[2];
		if (fabsf(dz) < ACTOR_LADDER_MIN_DZ && fabsf(move_dz) >= ACTOR_LADDER_MIN_DZ)
		{
			target_z = self->movetarget->s.origin[2];
			dz = move_dz;
		}
	}

	if (fabsf(dz) < ACTOR_LADDER_MIN_DZ)
		return false;

	vec3_t to_goal = goal->s.origin - self->s.origin;
	to_goal[2] = 0.0f;
	float search_yaw = to_goal.lengthSquared() >= 16.0f ? vectoyaw(to_goal) : self->ideal_yaw;

	actor_ladder_hit_t hit;
	bool ally_waiting = false;

	if (dz > 0.0f)
	{
		if (Actor_ProbeLadderUp(self, search_yaw, max(dist + 36.0f, 52.0f), hit, &ally_waiting))
		{
			Actor_BeginLadderClimb(self, hit, target_z);
			return true;
		}
	}
	else
	{
		if (Actor_ProbeLadderDown(self, search_yaw, hit, &ally_waiting))
		{
			Actor_BeginLadderClimb(self, hit, target_z);
			return true;
		}
	}

	// If an ally is actively climbing right in front of us, pause politely instead of jumping into them.
	return ally_waiting;
}

bool Actor_FindNearbyLadderEntry(edict_t *self, const vec3_t &goal_pos, vec3_t &out_entry)
{
	if (!self || !self->inuse || Actor_IsOnLadder(self) || !self->groundentity)
		return false;

	if (self->monsterinfo.aiflags & AI_STAND_GROUND)
		return false;

	if (self->monsterinfo.melee_debounce_time > level.time)
		return false;

	float dz = goal_pos[2] - self->s.origin[2];
	if (fabsf(dz) < 48.0f)
	{
		self->monsterinfo.fly_recovery_time = 0_ms;
		self->monsterinfo.fly_recovery_dir = {};
		return false;
	}

	if (self->monsterinfo.fly_recovery_time > level.time)
	{
		const vec3_t &cached = self->monsterinfo.fly_recovery_dir;
		if (cached.lengthSquared() > 1.0f && fabsf(cached[2] - self->s.origin[2]) <= 72.0f)
		{
			out_entry = cached;
			return true;
		}
		return false;
	}

	bool going_up = dz > 0.0f;
	bool found = false;
	float best_score = std::numeric_limits<float>::infinity();
	vec3_t best_entry = {};

	constexpr int32_t NUM_RAYS = 24;
	for (int32_t i = 0; i < NUM_RAYS; i++)
	{
		float yaw = i * (360.0f / NUM_RAYS);
		vec3_t dir;
		AngleVectors(vec3_t { 0.0f, yaw, 0.0f }, dir, nullptr, nullptr);

		// For downward ladders flush with a floor edge, probing CONTENTS_LADDER below absmin.z
		// passes cleanly through solid floors to detect the ladder face directly under the lip.
		vec3_t probe_start = going_up
			? (self->s.origin + vec3_t { 0.0f, 0.0f, 16.0f })
			: vec3_t { self->s.origin[0], self->s.origin[1], self->absmin[2] - 28.0f };

		trace_t tr = gi.trace(probe_start, self->mins, self->maxs, probe_start + (dir * ACTOR_LADDER_SEARCH_RADIUS), self, CONTENTS_LADDER);
		if (!going_up && tr.fraction == 1.0f && !tr.startsolid)
		{
			vec3_t alt_start = self->s.origin;
			tr = gi.trace(alt_start, self->mins, self->maxs, alt_start + (dir * ACTOR_LADDER_SEARCH_RADIUS), self, CONTENTS_LADDER);
		}

		if (tr.startsolid || tr.fraction == 1.0f || !(tr.contents & CONTENTS_LADDER))
			continue;

		vec3_t normal;
		if (!Actor_SanitizeLadderNormal(tr.plane.normal, dir, normal))
			continue;

		if (going_up)
		{
			vec3_t check_above = { tr.endpos[0] + normal[0] * 6.0f, tr.endpos[1] + normal[1] * 6.0f, self->s.origin[2] + 32.0f };
			trace_t span_tr;
			if (!Actor_ProbeLadderBrush(self, check_above, -normal, 28.0f, span_tr))
				continue;

			// tr.endpos from the hull trace is already offset by 16u from the ladder face.
			vec3_t entry = { tr.endpos[0] + normal[0] * 8.0f, tr.endpos[1] + normal[1] * 8.0f, self->s.origin[2] };
			trace_t occ = gi.trace(entry, self->mins, self->maxs, entry, self, MASK_MONSTERSOLID);
			if (occ.startsolid || occ.allsolid)
				continue;

			trace_t floor_tr = gi.trace(entry, self->mins, self->maxs, entry - vec3_t { 0.0f, 0.0f, 56.0f }, self, MASK_MONSTERSOLID | MASK_WATER);
			if (floor_tr.fraction == 1.0f || floor_tr.startsolid || floor_tr.plane.normal[2] < 0.7f ||
				!Actor_LandingIsSafe(self, floor_tr.endpos))
				continue;

			vec3_t los_tr_end = floor_tr.endpos + vec3_t { 0.0f, 0.0f, 16.0f };
			trace_t los_tr = gi.traceline(self->s.origin + vec3_t { 0.0f, 0.0f, 16.0f }, los_tr_end, self, MASK_SOLID);
			if (los_tr.fraction < 0.85f)
				continue;

			vec3_t to_goal_h = goal_pos - floor_tr.endpos;
			to_goal_h[2] = 0.0f;
			float score = (floor_tr.endpos - self->s.origin).length() + 0.65f * to_goal_h.length();
			if (score < best_score)
			{
				best_score = score;
				best_entry = floor_tr.endpos;
				found = true;
			}
		}
		else
		{
			vec3_t check_below = { tr.endpos[0] + normal[0] * 8.0f, tr.endpos[1] + normal[1] * 8.0f, self->absmin[2] - 56.0f };
			trace_t span_tr;
			if (!Actor_ProbeLadderBrush(self, check_below, -normal, 28.0f, span_tr))
				continue;

			vec3_t right = { -normal[1], normal[0], 0.0f };
			// Account for both wall-edge ladders (ray hits back face, so +normal*8..20 is right at the ledge lip)
			// and hatch/far-wall ladders (ray hits front face, so -normal*48..64 reaches the opposite deck edge).
			const vec3_t candidates[] = {
				vec3_t { tr.endpos[0] + normal[0] * 8.0f, tr.endpos[1] + normal[1] * 8.0f, self->s.origin[2] },
				vec3_t { tr.endpos[0] + normal[0] * 20.0f, tr.endpos[1] + normal[1] * 20.0f, self->s.origin[2] },
				vec3_t { tr.endpos[0] - normal[0] * 48.0f, tr.endpos[1] - normal[1] * 48.0f, self->s.origin[2] },
				vec3_t { tr.endpos[0] - normal[0] * 64.0f, tr.endpos[1] - normal[1] * 64.0f, self->s.origin[2] },
				vec3_t { tr.endpos[0] + right[0] * 40.0f, tr.endpos[1] + right[1] * 40.0f, self->s.origin[2] },
				vec3_t { tr.endpos[0] - right[0] * 40.0f, tr.endpos[1] - right[1] * 40.0f, self->s.origin[2] }
			};

			for (const vec3_t &cand : candidates)
			{
				trace_t occ = gi.trace(cand, self->mins, self->maxs, cand, self, MASK_MONSTERSOLID);
				if (occ.startsolid || occ.allsolid)
					continue;

				trace_t floor_tr = gi.trace(cand, self->mins, self->maxs, cand - vec3_t { 0.0f, 0.0f, 36.0f }, self, MASK_MONSTERSOLID | MASK_WATER);
				if (floor_tr.fraction == 1.0f || floor_tr.startsolid || floor_tr.plane.normal[2] < 0.7f ||
					(floor_tr.contents & CONTENTS_LADDER) || !Actor_LandingIsSafe(self, floor_tr.endpos))
					continue;

				trace_t los_tr = gi.traceline(self->s.origin + vec3_t { 0.0f, 0.0f, 16.0f }, floor_tr.endpos + vec3_t { 0.0f, 0.0f, 16.0f }, self, MASK_SOLID);
				if (los_tr.fraction < 0.85f)
					continue;

				vec3_t to_goal_h = goal_pos - floor_tr.endpos;
				to_goal_h[2] = 0.0f;
				float score = (floor_tr.endpos - self->s.origin).length() + 0.65f * to_goal_h.length();
				if (score < best_score)
				{
					best_score = score;
					best_entry = floor_tr.endpos;
					found = true;
				}
			}
		}
	}

	if (found)
	{
		self->monsterinfo.fly_recovery_dir = best_entry;
		self->monsterinfo.fly_recovery_time = level.time + 700_ms;
		out_entry = best_entry;
		return true;
	}

	self->monsterinfo.fly_recovery_dir = {};
	self->monsterinfo.fly_recovery_time = level.time + 500_ms;
	return false;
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
	if (Actor_IsOnLadder(self))
		return true;

	if (Actor_BlockedCheckDoor(self, dist))
		return true;

	edict_t *goal = self->enemy ? self->enemy : self->goalentity;

	if (Actor_TryStartLadder(self, goal, dist))
		return true;

	if (Actor_BlockedCheckPlat(self, goal, dist))
		return true;

	if (Actor_BlockedCheckJump(self, goal, dist))
		return true;

	return false;
}

MONSTERINFO_SIDESTEP(actor_sidestep) (edict_t *self) -> bool
{
	if (self->monsterinfo.active_move == &actor_move_jump || Actor_IsOnLadder(self))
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

	if (self->monsterinfo.active_move == &actor_move_jump || Actor_IsOnLadder(self))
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

	if (!self || !self->inuse || self->health <= 0 || self->deadflag)
		return;

	if (Actor_IsOnLadder(self))
		Actor_CancelLadder(self);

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
		// START_ON actors may run before a later-spawned target_actor exists;
		// keep self->target until monster_start_go() resolves the initial path.
		if (self->monsterinfo.aiflags & AI_SPAWNED_ALIVE)
			self->target = nullptr;
		self->goalentity = self->movetarget = nullptr;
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

	if (!self->spawnflags.has(SPAWNFLAG_MONSTER_TRIGGER_SPAWN))
	{
		// walkmonster_start rewires use to monster_use; scripted actors keep actor_use.
		self->use = actor_use;

		if (self->spawnflags.has(SPAWNFLAG_ACTOR_START_ON))
			self->use(self, world, world);
	}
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

	if (!other || !other->inuse || other->health <= 0 || other->deadflag)
		return;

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
		if (other->enemy && (other->enemy == other || !other->enemy->inuse))
			other->enemy = nullptr;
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
		const char *savetarget = self->target;
		const char *savemessage = self->message;

		self->target = self->pathtarget;
		self->message = nullptr;
		G_UseTargets(self, other);
		if (self->inuse)
		{
			self->target = savetarget;
			self->message = savemessage;
		}

		if (!self->inuse || !other->inuse || other->health <= 0 || other->deadflag)
			return;
	}

	other->movetarget = self->target ? G_PickTarget(self->target) : nullptr;

	if (!other->goalentity)
		other->goalentity = other->movetarget;

	if (!other->movetarget && !other->enemy)
	{
		other->timestamp = 0_ms;
		other->monsterinfo.pausetime = level.time + ACTOR_IDLE_PAUSE;
		if (other->monsterinfo.active_move != &actor_move_jump && other->monsterinfo.stand)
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
		if (other->monsterinfo.active_move != &actor_move_jump && other->monsterinfo.stand)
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
		if (self->speed <= 0.0f)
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
