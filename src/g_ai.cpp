// Copyright (c) ZeniMax Media Inc.
// Licensed under the GNU General Public License 2.0.
// g_ai.c

#include "g_local.h"

bool FindTarget(edict_t *self);
bool ai_checkattack(edict_t *self, float dist);
void ai_stand(edict_t *self, float dist);
void ai_walk(edict_t *self, float dist);
void ai_run(edict_t *self, float dist);
void ai_run_slide(edict_t *self, float distance);

bool    enemy_vis;
bool    enemy_infront;
float   enemy_yaw;

// ROGUE
constexpr float MAX_SIDESTEP = 8.0f;
// ROGUE

constexpr float ACTOR_PATH_COMBAT_RANGE = 960.0f;
constexpr float ACTOR_FOLLOW_STOP_DISTANCE = 96.0f;
constexpr float ACTOR_FOLLOW_WALK_DISTANCE = 128.0f;
constexpr float ACTOR_FOLLOW_RUN_DISTANCE = 320.0f;
constexpr float ACTOR_FOLLOW_FRONT_STOP_DISTANCE = 160.0f;
constexpr float ACTOR_FOLLOW_LEASH_DISTANCE = 640.0f;
constexpr float ACTOR_PLAYER_PROTECT_RANGE = 896.0f;
constexpr float ACTOR_SELF_DEFENSE_RANGE = 256.0f;
constexpr float ACTOR_ACTIVE_ENGAGE_RANGE = 448.0f;
constexpr float ACTOR_COMBAT_MIN_RANGE = 136.0f;
constexpr float ACTOR_COMBAT_ADVANCE_RANGE = 480.0f;
constexpr float ACTOR_PLAYER_FIRELINE_DISTANCE = 176.0f;
constexpr float ACTOR_WITHDRAW_PLAYER_DISTANCE = 192.0f;
constexpr float ACTOR_WITHDRAW_HEALTH_FRACTION = 0.35f;
constexpr float ACTOR_ESCORT_SWITCH_SCORE = 192.0f;
constexpr float ACTOR_REAR_GUARD_RANGE = 448.0f;
constexpr float ACTOR_THREAT_DROP_RANGE = 960.0f;
constexpr float ACTOR_YIELD_DISTANCE = 96.0f;
constexpr float ACTOR_YIELD_SIDE_DISTANCE = 72.0f;
constexpr float ACTOR_YIELD_BACKSTEP = 48.0f;
constexpr float ACTOR_YIELD_SPEED = 80.0f;
constexpr gtime_t ACTOR_DEFENSIVE_FIRE_TIMEOUT = 2_sec;
constexpr gtime_t ACTOR_PLAYER_DANGER_TIME = 2_sec;
constexpr spawnflags_t ACTOR_DOOR_FLAG_START_OPEN = 1_spawnflag;
constexpr spawnflags_t ACTOR_DOOR_FLAG_NOMONSTER = 8_spawnflag;
constexpr spawnflags_t ACTOR_DOOR_FLAG_TOGGLE = 32_spawnflag;
constexpr spawnflags_t ACTOR_DOOR_FLAG_INACTIVE = 0x10000_spawnflag;

//============================================================================

static bool Actor_IsMiscActor(const edict_t *self)
{
    return self && self->classname && strcmp(self->classname, "misc_actor") == 0;
}

static bool Actor_IsCompanion(const edict_t *self)
{
    return Actor_IsMiscActor(self) && (self->monsterinfo.aiflags & AI_GOOD_GUY);
}

static bool Actor_IsFriendlyCompanion(const edict_t *self)
{
    return Actor_IsMiscActor(self) && (self->monsterinfo.aiflags & AI_ACTOR_FRIENDLY);
}

static bool Actor_IsValidEscortTarget(const edict_t *ent)
{
    return ent &&
        ent->inuse &&
        ent->client &&
        ent->health > 0 &&
        !ent->deadflag &&
        ent->solid;
}

static bool Actor_IsHostileMonster(const edict_t *ent)
{
    return ent &&
        ent->inuse &&
        (ent->svflags & SVF_MONSTER) &&
        !(ent->svflags & SVF_DEADMONSTER) &&
        !ent->deadflag &&
        ent->health > 0 &&
        !(ent->monsterinfo.aiflags & AI_GOOD_GUY);
}

bool Actor_IsFriendlyEntity(const edict_t *ent)
{
    if (!ent || !ent->inuse)
        return false;

    if (ent->client)
        return ent->health > 0 && !ent->deadflag && ent->solid != SOLID_NOT;

    return (ent->svflags & SVF_MONSTER) &&
        !(ent->svflags & SVF_DEADMONSTER) &&
        !ent->deadflag &&
        ent->health > 0 &&
        (ent->monsterinfo.aiflags & AI_GOOD_GUY);
}

static bool Actor_RayIntersectsBox(const vec3_t &origin, const vec3_t &dir, float t_min, float t_max, const vec3_t &bmin, const vec3_t &bmax)
{
    for (int i = 0; i < 3; i++)
    {
        if (fabsf(dir[i]) < 1e-6f)
        {
            if (origin[i] < bmin[i] || origin[i] > bmax[i])
                return false;
        }
        else
        {
            float inv = 1.0f / dir[i];
            float t1 = (bmin[i] - origin[i]) * inv;
            float t2 = (bmax[i] - origin[i]) * inv;
            if (t1 > t2)
                std::swap(t1, t2);
            t_min = max(t_min, t1);
            t_max = min(t_max, t2);
            if (t_min > t_max)
                return false;
        }
    }

    return t_max >= t_min;
}

actor_shot_status_t Actor_EvaluateShot(edict_t *self, const vec3_t &start, const vec3_t &target, edict_t **blocker_out)
{
    if (blocker_out)
        *blocker_out = nullptr;

    if (!self || !self->inuse)
        return actor_shot_status_t::BLOCKED_WORLD;

    if (self->enemy)
    {
        if (!self->enemy->inuse)
            return actor_shot_status_t::BLOCKED_WORLD;

        if ((self->monsterinfo.aiflags & AI_GOOD_GUY) && Actor_IsFriendlyEntity(self->enemy))
        {
            if (blocker_out)
                *blocker_out = self->enemy;
            return actor_shot_status_t::BLOCKED_FRIENDLY;
        }
    }

    constexpr contents_t shot_mask = MASK_PROJECTILE & ~CONTENTS_DEADMONSTER;

    // 1. Verify origin -> muzzle projection is unobstructed (matches fire_lead's initial pierce_trace).
    trace_t muzzle_tr = gi.traceline(self->s.origin, start, self, shot_mask);
    if (muzzle_tr.startsolid || muzzle_tr.allsolid)
    {
        if (muzzle_tr.ent && Actor_IsFriendlyEntity(muzzle_tr.ent))
        {
            if (blocker_out)
                *blocker_out = muzzle_tr.ent;
            return actor_shot_status_t::BLOCKED_FRIENDLY;
        }
        return actor_shot_status_t::BLOCKED_WORLD;
    }

    if (muzzle_tr.fraction < 1.0f && muzzle_tr.ent != self->enemy)
    {
        if (Actor_IsFriendlyEntity(muzzle_tr.ent))
        {
            if (blocker_out)
                *blocker_out = muzzle_tr.ent;
            return actor_shot_status_t::BLOCKED_FRIENDLY;
        }
        if (self->enemy && !Actor_IsHostileMonster(muzzle_tr.ent))
            return actor_shot_status_t::BLOCKED_WORLD;
    }

    // 2. Verify center ray from muzzle to target.
    trace_t tr = gi.traceline(start, target, self, shot_mask);
    if (tr.startsolid || tr.allsolid)
    {
        if (tr.ent && Actor_IsFriendlyEntity(tr.ent))
        {
            if (blocker_out)
                *blocker_out = tr.ent;
            return actor_shot_status_t::BLOCKED_FRIENDLY;
        }
        return actor_shot_status_t::BLOCKED_WORLD;
    }

    if (tr.fraction < 1.0f && tr.ent != self->enemy)
    {
        if (Actor_IsFriendlyEntity(tr.ent))
        {
            if (blocker_out)
                *blocker_out = tr.ent;
            return actor_shot_status_t::BLOCKED_FRIENDLY;
        }
        if (self->enemy && !Actor_IsHostileMonster(tr.ent))
            return actor_shot_status_t::BLOCKED_WORLD;
    }

    // 3. Enforce strict friendly-fire corridor (physics hull sweep + full bullet spread cone
    //    including overshoot behind target) against all players and fellow misc_actors.
    if (self->monsterinfo.aiflags & AI_GOOD_GUY)
    {
        vec3_t shot_vec = target - start;
        float enemy_dist = shot_vec.length();
        if (enemy_dist > 1.0f)
        {
            constexpr vec3_t safe_mins { -8.0f, -8.0f, -8.0f };
            constexpr vec3_t safe_maxs { 8.0f, 8.0f, 8.0f };
            trace_t safe_tr = gi.trace(start, safe_mins, safe_maxs, target, self, CONTENTS_PLAYER | CONTENTS_MONSTER);
            if (safe_tr.ent && safe_tr.ent != self->enemy && Actor_IsFriendlyEntity(safe_tr.ent))
            {
                if (blocker_out)
                    *blocker_out = safe_tr.ent;
                return actor_shot_status_t::BLOCKED_FRIENDLY;
            }

            vec3_t ray_dir = shot_vec / enemy_dist;
            float check_dist = self->enemy ? (enemy_dist + 64.0f) : enemy_dist;

            for (uint32_t i = 1; i < globals.num_edicts; i++)
            {
                edict_t *ent = &g_edicts[i];
                if (ent == self || ent == self->enemy || !Actor_IsFriendlyEntity(ent))
                    continue;

                vec3_t center = (ent->absmin + ent->absmax) * 0.5f;
                float proj = (center - start).dot(ray_dir);
                if (proj < -24.0f || proj > check_dist + 24.0f)
                    continue;

                float spread_dist = clamp(proj, 0.0f, check_dist);
                float h_pad = 10.0f + spread_dist * (static_cast<float>(DEFAULT_BULLET_HSPREAD) / 8192.0f);
                float v_pad = 8.0f + spread_dist * (static_cast<float>(DEFAULT_BULLET_VSPREAD) / 8192.0f);
                vec3_t pad { h_pad, h_pad, v_pad };

                if (!Actor_RayIntersectsBox(start, ray_dir, -16.0f, check_dist, ent->absmin - pad, ent->absmax + pad))
                    continue;

                // If the friendly is behind our enemy, ignore them only if solid world cover shields them.
                if (self->enemy && proj > enemy_dist)
                {
                    trace_t behind_tr = gi.traceline(target, center, self->enemy, MASK_SOLID);
                    if (behind_tr.fraction < 1.0f)
                        continue;
                }

                if (blocker_out)
                    *blocker_out = ent;
                return actor_shot_status_t::BLOCKED_FRIENDLY;
            }
        }
    }

    return actor_shot_status_t::CLEAR;
}

bool Actor_HasClearShot(edict_t *self, const vec3_t &start, const vec3_t &target)
{
    if (!self || !self->inuse || !self->enemy || !self->enemy->inuse)
        return false;

    return Actor_EvaluateShot(self, start, target) == actor_shot_status_t::CLEAR;
}

static bool Actor_PlayerUnderPressure(const edict_t *player)
{
    return Actor_IsValidEscortTarget(player) &&
        player->client->last_attacker_time + ACTOR_PLAYER_DANGER_TIME > level.time;
}

static bool Actor_IsPathNode(const edict_t *ent)
{
    return ent && ent->classname && strcmp(ent->classname, "target_actor") == 0;
}

static bool Actor_PlayerInFrontArc(const edict_t *player, const edict_t *ent)
{
	vec3_t forward;
	vec3_t to_actor;
	float distance;

    if (!Actor_IsValidEscortTarget(player) || !ent)
        return false;

	AngleVectors(player->client->v_angle, forward, nullptr, nullptr);
	to_actor = ent->s.origin - player->s.origin;

    to_actor = to_actor.normalized(distance);
    if (!distance)
        return false;

    return to_actor.dot(forward) > 0.35f;
}

static int32_t Actor_CountFollowers(const edict_t *player, const edict_t *ignore)
{
    int32_t count = 0;

    if (!Actor_IsValidEscortTarget(player))
        return 0;

    for (uint32_t i = 0; i < globals.num_edicts; i++)
    {
        const edict_t *ent = &g_edicts[i];

        if (ent == ignore || !Actor_IsCompanion(ent) || ent->health <= 0 || ent->deadflag)
            continue;
        if (!(ent->monsterinfo.aiflags & AI_ACTOR_PATH_IDLE))
            continue;
        if (ent->target_ent == player)
            count++;
    }

    return count;
}

static float Actor_ScoreEscortTarget(edict_t *self, edict_t *player, edict_t *current)
{
    float dist = (player->s.origin - self->s.origin).length();
    float score = 0.0f;

    if (player == current)
        score += 450.0f;
    if (visible(self, player))
        score += 250.0f;
    if (Actor_PlayerUnderPressure(player))
        score += 325.0f;

    if (dist <= 512.0f)
        score += 512.0f - dist;
    else
        score -= (dist - 512.0f) * 0.25f;

    score -= Actor_CountFollowers(player, self) * 160.0f;

    if (self->enemy && self->enemy->inuse && self->enemy->enemy == player)
        score += 250.0f;

    return score;
}

static edict_t *Actor_SelectEscortTarget(edict_t *self)
{
    edict_t *current = Actor_IsValidEscortTarget(self->target_ent) ? self->target_ent : nullptr;
    edict_t *best = current;
    float best_score = current ? Actor_ScoreEscortTarget(self, current, current) : -std::numeric_limits<float>::infinity();

    for (auto player : active_players())
    {
        if (!Actor_IsValidEscortTarget(player))
            continue;

        float score = Actor_ScoreEscortTarget(self, player, current);
        if (!best || score > best_score + (best == current ? ACTOR_ESCORT_SWITCH_SCORE : 0.0f))
        {
            best = player;
            best_score = score;
        }
    }

    return best;
}

static bool Actor_IsDoorClass(const edict_t *ent)
{
    if (!ent || !ent->inuse || !ent->classname)
        return false;

    return strcmp(ent->classname, "func_door") == 0 ||
        strcmp(ent->classname, "func_door_rotating") == 0 ||
        strcmp(ent->classname, "func_door_secret") == 0;
}

static bool Actor_IsDoorClosedOrClosing(const edict_t *door)
{
    if (door->spawnflags.has(ACTOR_DOOR_FLAG_START_OPEN))
        return door->moveinfo.state == STATE_TOP || door->moveinfo.state == STATE_UP;

    return door->moveinfo.state == STATE_BOTTOM || door->moveinfo.state == STATE_DOWN;
}

bool Actor_CanOpenDoor(const edict_t *ent)
{
    if (!ent || !ent->inuse || !ent->classname)
        return false;

    if (strcmp(ent->classname, "func_door") != 0 &&
        strcmp(ent->classname, "func_door_rotating") != 0)
        return false;

    const edict_t *door = ent->teammaster ? ent->teammaster : ent;
    if (!door->inuse || !door->use)
        return false;

    // A normal door already sliding open (e.g. triggered by the player) is passable soon.
    if (door->moveinfo.state == STATE_UP && !door->spawnflags.has(ACTOR_DOOR_FLAG_START_OPEN))
        return true;

    // Locked, remotely-triggered, shoot-to-open, message-gated, toggle, start-open-closed,
    // inactive, or NOMONSTER doors cannot be opened by misc_actor.
    if ((door->flags & FL_LOCKED) ||
        door->targetname ||
        door->health ||
        door->message ||
        door->spawnflags.has(ACTOR_DOOR_FLAG_NOMONSTER) ||
        door->spawnflags.has(ACTOR_DOOR_FLAG_TOGGLE) ||
        door->spawnflags.has(ACTOR_DOOR_FLAG_START_OPEN) ||
        door->spawnflags.has(ACTOR_DOOR_FLAG_INACTIVE))
    {
        return false;
    }

    return door->moveinfo.state == STATE_BOTTOM || door->moveinfo.state == STATE_DOWN;
}

bool Actor_IsLockedDoor(const edict_t *ent)
{
    if (!Actor_IsDoorClass(ent))
        return false;

    if (strcmp(ent->classname, "func_door_secret") == 0)
        return ent->moveinfo.state != STATE_UP;

    const edict_t *door = ent->teammaster ? ent->teammaster : ent;
    if (!Actor_IsDoorClosedOrClosing(door))
        return false;

    return !Actor_CanOpenDoor(ent);
}

static bool Actor_SegmentHitsLockedDoor(edict_t *self, const vec3_t &dest)
{
    if (!self || !self->inuse)
        return false;

    vec3_t start = self->s.origin + vec3_t { 0.0f, 0.0f, STEPSIZE * 0.5f };
    trace_t tr = gi.traceline(start, dest, self, MASK_SOLID);
    return tr.fraction < 1.0f && tr.ent && Actor_IsLockedDoor(tr.ent);
}

static bool Actor_ReachedBreadcrumb(const edict_t *self, const edict_t *marker)
{
    if (!self || !marker || !marker->inuse)
        return false;

    vec3_t delta = marker->s.origin - self->s.origin;
    float horiz_sq = delta[0] * delta[0] + delta[1] * delta[1];
    return horiz_sq <= 56.0f * 56.0f && fabsf(delta[2]) <= 48.0f;
}

static edict_t *Actor_AdvanceBreadcrumb(const edict_t *self, edict_t *marker)
{
    while (marker && marker->chain && Actor_ReachedBreadcrumb(self, marker))
        marker = marker->chain;

    return marker;
}

static edict_t *Actor_PickEscortBreadcrumb(edict_t *self, edict_t *escort)
{
    if (!Actor_IsValidEscortTarget(escort) || !escort->client || !escort->client->trail_head)
        return nullptr;

    edict_t *marker = PlayerTrail_PickTarget(self, escort, false);
    if (marker && Actor_ReachedBreadcrumb(self, marker))
        marker = marker->chain ? marker->chain : PlayerTrail_PickTarget(self, escort, true);
    if (!marker)
        marker = PlayerTrail_PickTarget(self, escort, true);

    if (marker && !Actor_SegmentHitsLockedDoor(self, marker->s.origin))
        return Actor_AdvanceBreadcrumb(self, marker);

    // Walk newest-to-oldest (trail_head -> enemy) so companions advance to the freshest
    // visible breadcrumb on our side of any locked doors rather than camping on an old node.
    edict_t *best_visible = nullptr;
    edict_t *best_any = nullptr;
    float best_any_dist = std::numeric_limits<float>::infinity();

    for (edict_t *trail = escort->client->trail_head; trail; trail = trail->enemy)
    {
        bool behind_locked = Actor_SegmentHitsLockedDoor(self, trail->s.origin);
        if (!best_visible && !behind_locked && visible(self, trail))
            best_visible = trail;

        float dist = (trail->s.origin - self->s.origin).lengthSquared();
        if (!behind_locked && dist < best_any_dist)
        {
            best_any = trail;
            best_any_dist = dist;
        }
    }

    if (best_visible)
        return Actor_AdvanceBreadcrumb(self, best_visible);

    if (best_any)
        return Actor_AdvanceBreadcrumb(self, best_any);

    return escort->client->trail_head;
}

static edict_t *Actor_SelectFollowGoal(edict_t *self, edict_t *escort)
{
    if (!Actor_IsValidEscortTarget(escort))
        return nullptr;

    if (visible(self, escort))
    {
        float dz = escort->s.origin[2] - self->s.origin[2];
        if (fabsf(dz) > 56.0f)
        {
            edict_t *crumb = Actor_PickEscortBreadcrumb(self, escort);
            if (crumb && fabsf(crumb->s.origin[2] - self->s.origin[2]) < fabsf(dz) - 24.0f)
                return crumb;
        }
        return escort;
    }

    return Actor_PickEscortBreadcrumb(self, escort);
}

static bool Actor_IsInPlayerFireLine(const edict_t *self, const edict_t *escort)
{
    if (!self || !Actor_IsValidEscortTarget(escort) || !escort->client)
        return false;

    vec3_t eye = escort->s.origin + vec3_t { 0.0f, 0.0f, (float) escort->viewheight };
    vec3_t forward;
    AngleVectors(escort->client->v_angle, forward, nullptr, nullptr);

    vec3_t center = (self->absmin + self->absmax) * 0.5f;
    vec3_t rel = center - eye;
    float along = rel.dot(forward);
    if (along <= 0.0f || along > ACTOR_PLAYER_FIRELINE_DISTANCE)
        return false;

    vec3_t closest = eye + (forward * along);
    float lateral_sq = (center - closest).lengthSquared();
    return lateral_sq <= 38.0f * 38.0f;
}

static bool Actor_BuildYieldGoal(edict_t *self, edict_t *escort, vec3_t &goal)
{
    vec3_t angles = {};
    vec3_t forward;
    vec3_t right;

    if (!Actor_IsCompanion(self) || !Actor_IsValidEscortTarget(escort) || !visible(self, escort))
        return false;

    if (fabsf(escort->s.origin[2] - self->s.origin[2]) > 56.0f)
        return false;

    bool blocking_fireline =
        Actor_IsInPlayerFireLine(self, escort) &&
        (self->enemy != nullptr || Actor_PlayerUnderPressure(escort) || escort->show_hostile >= level.time);

    if (!blocking_fireline && escort->velocity.lengthSquared() >= ACTOR_YIELD_SPEED * ACTOR_YIELD_SPEED)
        angles[YAW] = vectoyaw(escort->velocity);
    else if (escort->client)
        angles = escort->client->v_angle;
    else
        angles = escort->s.angles;

    angles[PITCH] = 0.0f;
    angles[ROLL] = 0.0f;
    AngleVectors(angles, forward, right, nullptr);

    vec3_t to_actor = self->s.origin - escort->s.origin;
    float forward_offset = to_actor.dot(forward);
    float max_yield_dist = blocking_fireline ? ACTOR_PLAYER_FIRELINE_DISTANCE : ACTOR_YIELD_DISTANCE;
    if (forward_offset < -24.0f || forward_offset > max_yield_dist)
        return false;

    // Only yield if we are actually near the escort's forward lane.
    float lateral_offset = fabsf(to_actor.dot(right));
    if (lateral_offset > 56.0f)
        return false;

    float best_fraction = 0.0f;
    vec3_t best_goal = self->s.origin;
    int32_t prefer_side = to_actor.dot(right) >= 0.0f ? 1 : -1;

    for (int32_t side : { prefer_side, -prefer_side })
    {
        vec3_t candidate = blocking_fireline
            ? (self->s.origin + (right * (side * ACTOR_YIELD_SIDE_DISTANCE)))
            : (escort->s.origin + (right * (side * ACTOR_YIELD_SIDE_DISTANCE)) - (forward * ACTOR_YIELD_BACKSTEP));
        candidate[2] = self->s.origin[2];

        trace_t tr = gi.trace(self->s.origin, self->mins, self->maxs, candidate, self, MASK_MONSTERSOLID);
        if (tr.fraction > best_fraction && !tr.startsolid)
        {
            vec3_t floor_end = tr.endpos - vec3_t { 0.0f, 0.0f, STEPSIZE * 2.5f };
            trace_t floor_tr = gi.trace(tr.endpos, self->mins, self->maxs, floor_end, self, MASK_MONSTERSOLID | MASK_WATER);
            if (floor_tr.fraction < 1.0f && floor_tr.plane.normal[2] >= 0.7f &&
                !(floor_tr.contents & (CONTENTS_LAVA | CONTENTS_SLIME)))
            {
                best_fraction = tr.fraction;
                best_goal = tr.endpos;
            }
        }
    }

    if (best_fraction < 0.35f || (best_goal - self->s.origin).lengthSquared() < 16.0f * 16.0f)
        return false;

    goal = best_goal;
    return true;
}

static bool Actor_ShouldGuardRear(edict_t *self, edict_t *escort, edict_t *threat)
{
    if (!Actor_IsCompanion(self) || !Actor_IsValidEscortTarget(escort) || !Actor_IsHostileMonster(threat))
        return false;

    if ((threat->s.origin - escort->s.origin).length() > ACTOR_REAR_GUARD_RANGE)
        return false;

    if (threat->enemy != self && threat->enemy != escort && !Actor_PlayerUnderPressure(escort))
        return false;

    return !infront(escort, threat);
}

static edict_t *Actor_ResolveDamageThreat(edict_t *attacker, edict_t *inflictor)
{
    if (Actor_IsHostileMonster(attacker))
        return attacker;

    if (attacker && attacker->inuse && attacker->owner && attacker->owner->inuse && Actor_IsHostileMonster(attacker->owner))
        return attacker->owner;

    if (Actor_IsHostileMonster(inflictor))
        return inflictor;

    if (inflictor && inflictor->inuse && inflictor->owner && inflictor->owner->inuse && Actor_IsHostileMonster(inflictor->owner))
        return inflictor->owner;

    return nullptr;
}

static bool Actor_ClearPlayerEnemy(edict_t *self)
{
    if (!Actor_IsCompanion(self) || !self->enemy ||
        (!self->enemy->client && !Actor_IsFriendlyEntity(self->enemy)))
        return false;

    self->enemy = nullptr;
    self->oldenemy = nullptr;
    self->monsterinfo.last_player_enemy = nullptr;
    self->goalentity = self->movetarget;
    self->monsterinfo.aiflags &= ~(AI_SOUND_TARGET | AI_TEMP_STAND_GROUND);
    self->monsterinfo.aiflags &= ~AI_ACTOR_DEFENSIVE_FIRE;
    return true;
}

bool Actor_SanitizeEnemy(edict_t *self)
{
    if (!Actor_IsCompanion(self) || !self->enemy ||
        (!self->enemy->client && !Actor_IsFriendlyEntity(self->enemy)))
        return false;

    edict_t *threat = Actor_ResolveDamageThreat(self->monsterinfo.damage_attacker, self->monsterinfo.damage_inflictor);

    self->oldenemy = nullptr;
    self->monsterinfo.last_player_enemy = nullptr;
    self->monsterinfo.aiflags &= ~(AI_SOUND_TARGET | AI_TEMP_STAND_GROUND);

    if (threat)
    {
        self->enemy = threat;
        self->goalentity = threat;
        if (self->monsterinfo.aiflags & AI_ACTOR_PATH_IDLE)
            self->monsterinfo.aiflags |= AI_ACTOR_DEFENSIVE_FIRE;
        return true;
    }

    self->enemy = nullptr;
    self->goalentity = self->movetarget;
    self->monsterinfo.aiflags &= ~AI_ACTOR_DEFENSIVE_FIRE;
    return true;
}

static bool Actor_BeginDefensiveFire(edict_t *self, edict_t *escort, edict_t *threat)
{
    if (!Actor_IsCompanion(self) ||
        Actor_IsOnLadder(self) ||
        !(self->monsterinfo.aiflags & AI_ACTOR_PATH_IDLE) ||
        !Actor_IsHostileMonster(threat))
    {
        return false;
    }

    if (escort)
        self->target_ent = escort;

    if (self->enemy && self->enemy != threat && Actor_IsHostileMonster(self->enemy))
        self->oldenemy = self->enemy;

    self->enemy = threat;
    self->monsterinfo.trail_time = level.time;
    self->monsterinfo.last_sighting = self->monsterinfo.saved_goal = threat->s.origin;
    self->monsterinfo.attack_finished = min(self->monsterinfo.attack_finished, level.time + 200_ms);
    self->monsterinfo.checkattack_time = level.time;
    self->ideal_yaw = vectoyaw(threat->s.origin - self->s.origin);
    self->monsterinfo.aiflags |= (AI_ACTOR_DEFENSIVE_FIRE | AI_ACTOR_FOLLOW);
    self->monsterinfo.aiflags &= ~(AI_SOUND_TARGET | AI_LOST_SIGHT | AI_TEMP_STAND_GROUND);
    self->monsterinfo.run(self);
    return true;
}

static bool Actor_IsOpenableDoorBlocking(const trace_t &tr)
{
    if (tr.fraction == 1.0f || !tr.ent || !tr.ent->inuse)
        return false;

    return Actor_CanOpenDoor(tr.ent);
}

static bool Actor_StepProbeSafe(edict_t *self, float yaw, float probe_dist, const edict_t *ignore_goal)
{
    vec3_t forward;
    AngleVectors(vec3_t { 0.0f, yaw, 0.0f }, forward, nullptr, nullptr);

    vec3_t start = self->s.origin + vec3_t { 0.0f, 0.0f, STEPSIZE * 0.5f };
    vec3_t end = start + (forward * probe_dist);
    trace_t tr = gi.trace(start, self->mins, self->maxs, end, self, MASK_MONSTERSOLID);
    if (tr.startsolid || tr.allsolid)
        return false;

    if (tr.fraction < 1.0f && tr.ent != ignore_goal)
        return false;

    vec3_t floor_end = tr.endpos - vec3_t { 0.0f, 0.0f, STEPSIZE * 2.5f };
    trace_t floor_tr = gi.trace(tr.endpos, self->mins, self->maxs, floor_end, self, MASK_MONSTERSOLID | MASK_WATER);
    if (floor_tr.fraction == 1.0f || floor_tr.startsolid || floor_tr.plane.normal[2] < 0.7f)
        return false;

    if (floor_tr.contents & (CONTENTS_LAVA | CONTENTS_SLIME))
        return false;

    return true;
}

static bool Actor_FindClearSteerYaw(edict_t *self, const vec3_t &target_pos, const edict_t *goal_ent, float &out_yaw)
{
    vec3_t dir = target_pos - self->s.origin;
    dir[2] = 0.0f;
    float horiz_dist = dir.length();
    if (horiz_dist < 4.0f)
        return false;

    float direct_yaw = vectoyaw(dir);
    float probe_dist = clamp(horiz_dist, 24.0f, 52.0f);

    vec3_t forward;
    AngleVectors(vec3_t { 0.0f, direct_yaw, 0.0f }, forward, nullptr, nullptr);
    vec3_t start = self->s.origin + vec3_t { 0.0f, 0.0f, STEPSIZE * 0.5f };
    vec3_t end = start + (forward * probe_dist);
    trace_t direct_tr = gi.trace(start, self->mins, self->maxs, end, self, MASK_MONSTERSOLID);

    // Defer ONLY openable doors, climbable ladders, and elevation changes to M_MoveToGoal -> actor_blocked;
    // locked doors fall through to obstacle steering so actors route around them instead of grinding on them.
    if (Actor_IsOpenableDoorBlocking(direct_tr))
    {
        out_yaw = direct_yaw;
        return false;
    }

    float dz = target_pos[2] - self->s.origin[2];
    if (fabsf(dz) > STEPSIZE)
    {
        trace_t ladder_tr = gi.trace(start, self->mins, self->maxs, end, self, CONTENTS_LADDER);
        if ((ladder_tr.startsolid || ladder_tr.fraction < 1.0f) && (ladder_tr.contents & CONTENTS_LADDER))
        {
            out_yaw = direct_yaw;
            return false;
        }
    }

    if (fabsf(dz) > STEPSIZE && self->monsterinfo.can_jump && self->monsterinfo.jump_time <= level.time &&
        !(direct_tr.fraction < 1.0f && Actor_IsLockedDoor(direct_tr.ent)))
    {
        out_yaw = direct_yaw;
        return false;
    }

    if (!direct_tr.startsolid && !direct_tr.allsolid &&
        (direct_tr.fraction == 1.0f || direct_tr.ent == goal_ent))
    {
        if (Actor_StepProbeSafe(self, direct_yaw, probe_dist, goal_ent))
        {
            out_yaw = direct_yaw;
            return true;
        }
    }

    static constexpr float offsets[] = { 30.0f, 60.0f, 90.0f, 125.0f };
    float prefer_sign = self->monsterinfo.lefty ? 1.0f : -1.0f;

    for (float offset : offsets)
    {
        for (float sign : { prefer_sign, -prefer_sign })
        {
            float candidate_yaw = anglemod(direct_yaw + offset * sign);
            if (Actor_StepProbeSafe(self, candidate_yaw, 42.0f, goal_ent))
            {
                if (sign != prefer_sign)
                    self->monsterinfo.lefty = !self->monsterinfo.lefty;
                out_yaw = candidate_yaw;
                return true;
            }
        }
    }

    return false;
}

bool Actor_OnBlockedByLockedDoor(edict_t *self, const edict_t *door)
{
    if (!self || !self->inuse)
        return false;

    // If pursuing an out-of-sight enemy on the other side of this locked door, drop them immediately.
    if (self->enemy && self->enemy->inuse && !visible(self, self->enemy) &&
        Actor_SegmentHitsLockedDoor(self, self->enemy->s.origin))
    {
        self->enemy = nullptr;
        self->oldenemy = nullptr;
        self->monsterinfo.aiflags &= ~AI_ACTOR_DEFENSIVE_FIRE;
        if (self->monsterinfo.aiflags & AI_ACTOR_PATH_IDLE)
            self->goalentity = self->movetarget;
    }

    // Try an alternate corridor/steer direction first if we haven't failed repeatedly at this door.
    if (self->goalentity && self->goalentity->inuse && self->monsterinfo.move_block_counter < 2)
    {
        float steer_yaw = self->ideal_yaw;
        if (Actor_FindClearSteerYaw(self, self->goalentity->s.origin, self->goalentity, steer_yaw))
        {
            self->monsterinfo.move_block_counter++;
            self->ideal_yaw = steer_yaw;
            self->monsterinfo.bad_move_time = level.time + 1500_ms;
            self->monsterinfo.random_change_time = level.time + 1000_ms;
            return false;
        }
    }

    // No passable detour around this locked door: step clear of the doorframe so we never jam it,
    // pause calmly in alert watch (still attacking nearby enemies), and re-check when it opens.
    vec3_t door_center = door ? ((door->absmin + door->absmax) * 0.5f) : (self->goalentity ? self->goalentity->s.origin : self->s.origin);
    vec3_t away = self->s.origin - door_center;
    away[2] = 0.0f;
    if (away.lengthSquared() > 1.0f)
    {
        float away_yaw = vectoyaw(away);
        if (Actor_StepProbeSafe(self, away_yaw, 32.0f, nullptr))
            M_walkmove(self, away_yaw, 24.0f);
    }

    self->monsterinfo.move_block_counter = 0;
    self->monsterinfo.duck_wait_time = level.time + 2.5_sec;
    self->monsterinfo.bad_move_time = level.time + 2.5_sec;
    self->monsterinfo.random_change_time = level.time + 1.5_sec;

    if (!self->enemy)
    {
        self->monsterinfo.stand(self);
        return true;
    }

    return false;
}

static bool Actor_UpdateProgressAndRecover(edict_t *self, edict_t *goal)
{
    if (!self || !self->inuse || Actor_IsOnLadder(self))
        return false;

    if (self->monsterinfo.fly_position_time <= 0_ms ||
        (level.time - self->monsterinfo.fly_position_time) > 3_sec)
    {
        self->monsterinfo.fly_ideal_position = self->s.origin;
        self->monsterinfo.fly_position_time = level.time;
        return false;
    }

    vec3_t moved = self->s.origin - self->monsterinfo.fly_ideal_position;
    moved[2] = 0.0f;
    if (moved.lengthSquared() >= 24.0f * 24.0f)
    {
        self->monsterinfo.fly_ideal_position = self->s.origin;
        self->monsterinfo.fly_position_time = level.time;
        self->monsterinfo.move_block_counter = 0;
        return false;
    }

    if (level.time < self->monsterinfo.fly_position_time + 900_ms)
        return false;

    self->monsterinfo.fly_ideal_position = self->s.origin;
    self->monsterinfo.fly_position_time = level.time;
    self->monsterinfo.move_block_counter++;
    self->monsterinfo.lefty = !self->monsterinfo.lefty;

    float base_yaw = goal && goal->inuse ? vectoyaw(goal->s.origin - self->s.origin) : self->ideal_yaw;
    float prefer_sign = self->monsterinfo.lefty ? 1.0f : -1.0f;
    for (float offset : { 90.0f, 125.0f, 160.0f })
    {
        for (float sign : { prefer_sign, -prefer_sign })
        {
            float escape_yaw = anglemod(base_yaw + offset * sign);
            if (Actor_StepProbeSafe(self, escape_yaw, 40.0f, nullptr))
            {
                self->ideal_yaw = escape_yaw;
                self->monsterinfo.bad_move_time = level.time + 1_sec;
                self->monsterinfo.random_change_time = level.time + 800_ms;
                if (self->monsterinfo.move_block_counter < 3)
                    return false;
                break;
            }
        }
    }

    if (self->monsterinfo.move_block_counter >= 3)
    {
        self->monsterinfo.move_block_counter = 0;

        if (self->enemy && self->enemy->inuse && !visible(self, self->enemy))
        {
            self->enemy = nullptr;
            self->oldenemy = nullptr;
            self->monsterinfo.aiflags &= ~AI_ACTOR_DEFENSIVE_FIRE;
            if (self->monsterinfo.aiflags & AI_ACTOR_PATH_IDLE)
                self->goalentity = self->movetarget;
            return true;
        }

        if (!self->enemy && (self->monsterinfo.aiflags & AI_ACTOR_PATH_IDLE))
        {
            self->monsterinfo.duck_wait_time = level.time + 2_sec;
            self->monsterinfo.stand(self);
            return true;
        }
    }

    return false;
}

static bool Actor_ComputeFormationGoal(edict_t *self, edict_t *escort, vec3_t &out_pos)
{
    if (!Actor_IsValidEscortTarget(escort) || !visible(self, escort))
        return false;

    if (fabsf(escort->s.origin[2] - self->s.origin[2]) > 56.0f)
        return false;

    float escort_dist = (escort->s.origin - self->s.origin).length();
    if (escort_dist > 280.0f)
        return false;

    int32_t slot = 0;
    int32_t total = 1;
    for (uint32_t i = 0; i < globals.num_edicts; i++)
    {
        const edict_t *ent = &g_edicts[i];
        if (ent == self || !Actor_IsCompanion(ent) || ent->health <= 0 || ent->deadflag)
            continue;
        if (!(ent->monsterinfo.aiflags & AI_ACTOR_PATH_IDLE))
            continue;
        if (ent->target_ent != escort)
            continue;

        total++;
        if (ent < self)
            slot++;
    }

    vec3_t angles = escort->client ? escort->client->v_angle : escort->s.angles;
    angles[PITCH] = 0.0f;
    angles[ROLL] = 0.0f;
    vec3_t forward, right;
    AngleVectors(angles, forward, right, nullptr);

    float back_dist = 84.0f;
    float side_dist = -48.0f;

    if (total > 1)
    {
        int32_t row = slot / 2;
        float side_sign = (slot % 2 == 0) ? -1.0f : 1.0f;
        back_dist = 76.0f + row * 56.0f;
        side_dist = side_sign * (64.0f + (row % 2) * 20.0f);
    }

    vec3_t desired = escort->s.origin - (forward * back_dist) + (right * side_dist);
    desired[2] = escort->s.origin[2];

    trace_t tr = gi.trace(escort->s.origin, self->mins, self->maxs, desired, escort, MASK_MONSTERSOLID);
    if (tr.startsolid || tr.allsolid)
        return false;

    out_pos = tr.endpos;
    for (uint32_t i = 0; i < globals.num_edicts; i++)
    {
        const edict_t *other = &g_edicts[i];
        if (other == self || !Actor_IsCompanion(other) || other->health <= 0 || other->deadflag)
            continue;

        vec3_t sep = out_pos - other->s.origin;
        sep[2] = 0.0f;
        float sep_len = sep.length();
        if (sep_len > 0.1f && sep_len < 48.0f)
            out_pos += (sep / sep_len) * (48.0f - sep_len);
    }

    return true;
}

static bool Actor_MoveFollowGoal(edict_t *self, float dist, edict_t *threat = nullptr)
{
    if (Actor_IsOnLadder(self))
        return true;

    edict_t *escort = Actor_IsValidEscortTarget(self->target_ent) ? self->target_ent : Actor_SelectEscortTarget(self);
    if (!escort)
        return false;

    self->target_ent = escort;

    if (self->monsterinfo.duck_wait_time > level.time)
    {
        if (visible(self, escort) && !Actor_SegmentHitsLockedDoor(self, escort->s.origin))
        {
            self->monsterinfo.duck_wait_time = 0_ms;
        }
        else
        {
            if (threat && threat->inuse)
            {
                self->ideal_yaw = vectoyaw(threat->s.origin - self->s.origin);
                if (!(self->monsterinfo.aiflags & AI_MANUAL_STEERING))
                    M_ChangeYaw(self);
            }
            return false;
        }
    }

    edict_t *follow_goal = Actor_SelectFollowGoal(self, escort);
    self->movetarget = follow_goal;
    self->goalentity = follow_goal;
    self->monsterinfo.aiflags |= AI_ACTOR_FOLLOW;

    bool guard_rear = threat && Actor_ShouldGuardRear(self, escort, threat);
    vec3_t yield_goal;
    vec3_t formation_goal;
    vec3_t ladder_entry;
    alignas(edict_t) unsigned char temp_goal_storage[sizeof(edict_t)] = {};
    edict_t *temp_goal = reinterpret_cast<edict_t *>(temp_goal_storage);
    bool using_yield = false;
    bool using_formation = false;
    bool using_ladder_entry = false;
    float escort_dz = escort->s.origin[2] - self->s.origin[2];

    if (!guard_rear && follow_goal && Actor_TryStartLadder(self, follow_goal, dist))
        return true;

    if (!guard_rear && fabsf(escort_dz) > 48.0f &&
        (!follow_goal || follow_goal == escort || fabsf(follow_goal->s.origin[2] - self->s.origin[2]) > 48.0f) &&
        Actor_FindNearbyLadderEntry(self, escort->s.origin, ladder_entry))
    {
        vec3_t to_entry = ladder_entry - self->s.origin;
        to_entry[2] = 0.0f;
        if (to_entry.lengthSquared() <= 56.0f * 56.0f && Actor_TryStartLadder(self, escort, dist))
            return true;

        temp_goal->inuse = true;
        temp_goal->s.origin = ladder_entry;
        temp_goal->absmin = ladder_entry;
        temp_goal->absmax = ladder_entry;
        self->goalentity = temp_goal;
        using_ladder_entry = true;
    }
    else if (!guard_rear && Actor_BuildYieldGoal(self, escort, yield_goal))
    {
        temp_goal->inuse = true;
        temp_goal->s.origin = yield_goal;
        temp_goal->absmin = yield_goal;
        temp_goal->absmax = yield_goal;
        self->goalentity = temp_goal;
        using_yield = true;
    }
    else if (!guard_rear && follow_goal == escort && Actor_ComputeFormationGoal(self, escort, formation_goal))
    {
        temp_goal->inuse = true;
        temp_goal->s.origin = formation_goal;
        temp_goal->absmin = formation_goal;
        temp_goal->absmax = formation_goal;
        self->goalentity = temp_goal;
        using_formation = true;
    }

    bool moved = false;

    if (self->goalentity)
    {
        vec3_t dir = self->goalentity->s.origin - self->s.origin;
        float goal_dist = dir.length();
        float escort_dist = (escort->s.origin - self->s.origin).length();
        float stop_distance = Actor_PlayerInFrontArc(escort, self) ? ACTOR_FOLLOW_FRONT_STOP_DISTANCE : ACTOR_FOLLOW_STOP_DISTANCE;

        bool should_move = false;
        if (guard_rear)
            should_move = false;
        else if (using_ladder_entry)
            should_move = true;
        else if (using_yield)
            should_move = goal_dist > 16.0f;
        else if (using_formation)
            should_move = goal_dist > 36.0f && (escort_dist > stop_distance || (!threat && goal_dist > 64.0f));
        else if (follow_goal != escort || fabsf(escort_dz) > 56.0f)
            should_move = true;
        else
            should_move = goal_dist > stop_distance;

        if (should_move)
        {
            float direct_yaw = goal_dist > 0.0f ? vectoyaw(dir) : self->ideal_yaw;
            float steer_yaw = direct_yaw;
            const edict_t *ignore_goal = (using_yield || using_formation || using_ladder_entry) ? escort : self->goalentity;

            if (Actor_FindClearSteerYaw(self, self->goalentity->s.origin, ignore_goal, steer_yaw))
            {
                float yaw_diff = fabsf(anglemod(steer_yaw - direct_yaw + 180.0f) - 180.0f);
                self->ideal_yaw = steer_yaw;
                if (yaw_diff > 10.0f)
                {
                    self->monsterinfo.bad_move_time = max(self->monsterinfo.bad_move_time, level.time + 400_ms);
                    self->monsterinfo.random_change_time = level.time + 400_ms;
                }
                else
                {
                    self->monsterinfo.bad_move_time = 0_ms;
                    self->monsterinfo.random_change_time = 0_ms;
                }
            }
            else if (self->monsterinfo.bad_move_time <= level.time &&
                self->monsterinfo.random_change_time <= level.time &&
                goal_dist > 0.0f)
            {
                self->ideal_yaw = direct_yaw;
            }

            M_MoveToGoal(self, dist);
            if (self->inuse && !Actor_IsOnLadder(self))
                Actor_UpdateProgressAndRecover(self, self->goalentity);
            moved = true;
        }
        else
        {
            if (threat && threat->inuse)
                self->ideal_yaw = vectoyaw(threat->s.origin - self->s.origin);
            else if (escort->client)
                self->ideal_yaw = escort->client->v_angle[YAW];

            if (!(self->monsterinfo.aiflags & AI_MANUAL_STEERING))
                M_ChangeYaw(self);
        }
    }

    if (self->inuse && (using_yield || using_formation || using_ladder_entry))
        self->goalentity = self->movetarget;

    return moved;
}

static void Actor_EngageEnemy(edict_t *self)
{
    vec3_t dir;

    if (!self || !self->enemy)
        return;

    self->goalentity = self->enemy;

    if (self->monsterinfo.aiflags & AI_STAND_GROUND)
        self->monsterinfo.stand(self);
    else
        self->monsterinfo.run(self);

    dir = self->enemy->s.origin - self->s.origin;
    self->ideal_yaw = vectoyaw(dir);

    if (!(self->monsterinfo.aiflags & AI_STAND_GROUND))
        self->monsterinfo.attack_finished = level.time + random_time(100_ms, 250_ms);
    self->monsterinfo.checkattack_time = level.time;
}

static void Actor_AlertNearbyAllies(edict_t *self, edict_t *escort, edict_t *threat)
{
    if (!self || !Actor_IsHostileMonster(threat))
        return;

    for (uint32_t i = 0; i < globals.num_edicts; i++)
    {
        edict_t *ally = &g_edicts[i];
        if (ally == self || !Actor_IsCompanion(ally) || ally->health <= 0 || ally->deadflag)
            continue;
        if (ally->enemy && ally->enemy->inuse && ally->enemy->health > 0)
            continue;
        if (ally->monsterinfo.aiflags & (AI_ACTOR_SHOOT_ONCE | AI_ACTOR_TEMP_HOLD))
            continue;
        if ((ally->s.origin - self->s.origin).lengthSquared() > 448.0f * 448.0f)
            continue;
        if (!visible(ally, threat))
            continue;

        if (Actor_BeginDefensiveFire(ally, escort, threat))
            continue;

        ally->enemy = threat;
        ally->goalentity = threat;
        ally->monsterinfo.trail_time = level.time;
        ally->monsterinfo.attack_finished = level.time + random_time(100_ms, 250_ms);
        ally->monsterinfo.checkattack_time = level.time;
        ally->ideal_yaw = vectoyaw(threat->s.origin - ally->s.origin);
        if (!(ally->monsterinfo.aiflags & AI_STAND_GROUND))
            ally->monsterinfo.run(ally);
    }
}

static vec3_t Actor_EstimateEnemyAimPoint(const edict_t *enemy)
{
    vec3_t target = enemy->s.origin;
    if (enemy->health > 0)
    {
        float aim_z = enemy->viewheight > 0
            ? (enemy->viewheight * 0.7f)
            : ((enemy->mins[2] + enemy->maxs[2]) * 0.5f);
        target[2] += aim_z;
    }
    else
    {
        target = enemy->absmin;
        target[2] += (enemy->size[2] * 0.5f) + 1.0f;
    }
    return target;
}

bool Actor_ChooseFlankDirection(edict_t *self, const vec3_t &target, const edict_t *blocker)
{
    if (!self || !self->inuse || (self->monsterinfo.aiflags & AI_STAND_GROUND))
        return false;

    vec3_t to_target = target - self->s.origin;
    to_target[2] = 0.0f;
    if (to_target.lengthSquared() < 16.0f)
        return false;

    float enemy_dir_yaw = vectoyaw(to_target);
    float best_score = -1e9f;
    bool best_lefty = self->monsterinfo.lefty;
    bool found_any = false;
    edict_t *escort = Actor_IsValidEscortTarget(self->target_ent) ? self->target_ent : nullptr;

    for (bool try_lefty : { true, false })
    {
        float side_yaw = anglemod(enemy_dir_yaw + (try_lefty ? 90.0f : -90.0f));
        if (!Actor_StepProbeSafe(self, side_yaw, 36.0f, nullptr))
            continue;

        found_any = true;
        float score = (try_lefty == self->monsterinfo.lefty) ? 25.0f : 0.0f;

        vec3_t side_dir;
        AngleVectors(vec3_t { 0.0f, side_yaw, 0.0f }, side_dir, nullptr, nullptr);

        if (blocker && blocker->inuse)
        {
            vec3_t to_blocker = blocker->s.origin - self->s.origin;
            to_blocker[2] = 0.0f;
            float side_dot = to_blocker.dot(side_dir);
            score += (side_dot <= 0.0f) ? 160.0f : -120.0f;
        }

        for (float probe_step : { 48.0f, 80.0f })
        {
            if (!Actor_StepProbeSafe(self, side_yaw, probe_step, nullptr))
                break;

            vec3_t saved_origin = self->s.origin;
            vec3_t saved_absmin = self->absmin;
            vec3_t saved_absmax = self->absmax;
            vec3_t offset = side_dir * probe_step;

            self->s.origin += offset;
            self->absmin += offset;
            self->absmax += offset;

            vec3_t test_start = self->s.origin + vec3_t { 0.0f, 0.0f, (float) self->viewheight };
            actor_shot_status_t test_status = Actor_EvaluateShot(self, test_start, target);
            bool in_player_line = escort && Actor_IsInPlayerFireLine(self, escort);

            self->s.origin = saved_origin;
            self->absmin = saved_absmin;
            self->absmax = saved_absmax;

            if (test_status == actor_shot_status_t::CLEAR)
                score += (probe_step <= 50.0f) ? 450.0f : 280.0f;
            else if (test_status == actor_shot_status_t::BLOCKED_FRIENDLY)
                score -= 180.0f;

            if (in_player_line)
                score -= 220.0f;
        }

        if (score > best_score)
        {
            best_score = score;
            best_lefty = try_lefty;
        }
    }

    if (!found_any)
        return false;

    self->monsterinfo.lefty = best_lefty;
    return true;
}

static bool Actor_CheckFriendlyAhead(edict_t *self, float yaw, float check_dist)
{
    vec3_t forward;
    AngleVectors(vec3_t { 0.0f, yaw, 0.0f }, forward, nullptr, nullptr);
    vec3_t end = self->s.origin + (forward * check_dist);
    trace_t tr = gi.trace(self->s.origin, self->mins, self->maxs, end, self, CONTENTS_PLAYER | CONTENTS_MONSTER);
    return tr.fraction < 1.0f && tr.ent && tr.ent != self->enemy && Actor_IsFriendlyEntity(tr.ent);
}

static bool Actor_TryBackpedal(edict_t *self, float dist)
{
    if (!self || !self->enemy || (self->monsterinfo.aiflags & AI_STAND_GROUND))
        return false;

    vec3_t to_enemy = self->enemy->s.origin - self->s.origin;
    to_enemy[2] = 0.0f;
    if (to_enemy.lengthSquared() < 1.0f)
        return false;

    float face_yaw = vectoyaw(to_enemy);
    float away_yaw = anglemod(face_yaw + 180.0f);
    float step_dist = min(dist, 16.0f);

    self->ideal_yaw = face_yaw;
    if (!(self->monsterinfo.aiflags & AI_MANUAL_STEERING))
        M_ChangeYaw(self);

    float prefer_sign = self->monsterinfo.lefty ? 1.0f : -1.0f;
    for (float offset : { 0.0f, 35.0f * prefer_sign, -35.0f * prefer_sign })
    {
        float retreat_yaw = anglemod(away_yaw + offset);
        if (Actor_StepProbeSafe(self, retreat_yaw, max(step_dist + 16.0f, 32.0f), nullptr) &&
            !Actor_CheckFriendlyAhead(self, retreat_yaw, 40.0f))
        {
            if (M_walkmove(self, retreat_yaw, step_dist))
                return true;
        }
    }

    return false;
}

static bool Actor_IsUrgentThreat(edict_t *self, edict_t *escort, edict_t *threat)
{
    if (!Actor_IsHostileMonster(threat))
        return false;

    if (escort && threat->enemy == escort &&
        (threat->s.origin - escort->s.origin).length() <= ACTOR_PLAYER_PROTECT_RANGE)
    {
        return true;
    }

    float self_dist = (threat->s.origin - self->s.origin).length();
    if (self_dist <= ACTOR_ACTIVE_ENGAGE_RANGE && visible(self, threat))
        return true;

    if (threat->enemy == self && self_dist <= ACTOR_PLAYER_PROTECT_RANGE * 0.7f && visible(self, threat))
        return true;

    return false;
}

static bool Actor_ShouldPrioritizeFollow(edict_t *self, edict_t *escort, edict_t *threat)
{
    if (!Actor_IsCompanion(self) || !(self->monsterinfo.aiflags & AI_ACTOR_PATH_IDLE))
        return false;

    if (!Actor_IsValidEscortTarget(escort))
        return false;

    float escort_dist = (escort->s.origin - self->s.origin).length();
    bool escort_vis = visible(self, escort);

    // Prioritize rejoining the escort over passive/distant fights when truly separated.
    bool escort_lost_or_far =
        escort_dist > ACTOR_FOLLOW_LEASH_DISTANCE ||
        (!escort_vis && escort_dist > ACTOR_FOLLOW_RUN_DISTANCE + 128.0f);

    if (!escort_lost_or_far)
        return false;

    if (threat && escort_dist <= ACTOR_FOLLOW_LEASH_DISTANCE + 192.0f && Actor_IsUrgentThreat(self, escort, threat))
        return false;

    return true;
}

static int32_t Actor_CountAlliesTargeting(const edict_t *threat, const edict_t *ignore)
{
    int32_t count = 0;
    for (uint32_t i = 0; i < globals.num_edicts; i++)
    {
        const edict_t *ent = &g_edicts[i];
        if (ent == ignore || !Actor_IsCompanion(ent) || ent->health <= 0 || ent->deadflag)
            continue;
        if (ent->enemy == threat)
            count++;
    }
    return count;
}

static float Actor_ScoreThreatTarget(edict_t *self, edict_t *escort, edict_t *ent, float max_dist)
{
    if (!Actor_IsHostileMonster(ent))
        return -1.0f;

    float dist = (ent->s.origin - self->s.origin).length();
    bool self_visible = visible(self, ent);

    // Never acquire or chase an out-of-sight enemy on the far side of a locked door.
    if (!self_visible && Actor_SegmentHitsLockedDoor(self, ent->s.origin))
        return -1.0f;

    bool escort_visible_to_monster = escort && visible(escort, ent);
    bool escort_enemy = escort && ent->enemy == escort;
    bool self_enemy = ent->enemy == self;
    bool current_enemy = ent == self->enemy;
    bool hostile_engaged = ent->enemy && ent->enemy->inuse && Actor_IsFriendlyEntity(ent->enemy);
    bool close_visible = self_visible && dist <= ACTOR_ACTIVE_ENGAGE_RANGE;
    bool direct_sight = self_visible && (infront(self, ent) || escort_visible_to_monster || hostile_engaged);

    if (!current_enemy && !self_enemy && !escort_enemy && !close_visible && !direct_sight)
    {
        if (!escort || !escort_visible_to_monster)
            return -1.0f;
    }

    if (max_dist > 0.0f && dist > max_dist && !current_enemy && !self_enemy && !escort_enemy)
        return -1.0f;

    if (!self_visible && !self_enemy && !escort_enemy && !current_enemy)
        return -1.0f;

    float score = self_visible ? 500.0f : 100.0f;
    score += max(0.0f, ACTOR_PATH_COMBAT_RANGE - dist);

    if (current_enemy)
        score += self_visible ? 380.0f : 150.0f;
    if (self_enemy)
        score += 900.0f;
    if (hostile_engaged)
        score += 380.0f;
    if (dist <= ACTOR_SELF_DEFENSE_RANGE && self_visible)
        score += 450.0f;
    else if (close_visible)
        score += 220.0f;
    if (ent->max_health > 0 && ent->health < ent->max_health * 0.5f)
        score += 180.0f;

    // Spread squad fire across multiple hostiles instead of all marines crowding one target.
    int32_t ally_attackers = Actor_CountAlliesTargeting(ent, self);
    if (ally_attackers >= 2 && !escort_enemy && (!ent->max_health || ent->health > ent->max_health * 0.4f))
        score -= (ally_attackers - 1) * 120.0f;

    if (self_visible)
    {
        vec3_t start = self->s.origin + vec3_t { 0.0f, 0.0f, (float) self->viewheight };
        vec3_t target = Actor_EstimateEnemyAimPoint(ent);
        edict_t *saved_enemy = self->enemy;
        self->enemy = ent;
        actor_shot_status_t shot = Actor_EvaluateShot(self, start, target);
        self->enemy = saved_enemy;

        if (shot == actor_shot_status_t::CLEAR)
            score += 350.0f;
        else if (shot == actor_shot_status_t::BLOCKED_FRIENDLY)
            score -= 450.0f;
        else
            score -= 200.0f;
    }

    if (escort)
    {
        float escort_dist = (ent->s.origin - escort->s.origin).length();
        score += max(0.0f, ACTOR_PLAYER_PROTECT_RANGE - escort_dist) * 0.75f;

        if (escort_enemy)
            score += 1200.0f;
        if (escort_visible_to_monster && !infront(escort, ent))
            score += 300.0f;
        if (Actor_PlayerUnderPressure(escort))
            score += 150.0f;
    }

    return score;
}

static edict_t *Actor_FindThreatTarget(edict_t *self, edict_t *escort, float max_dist = 0.0f)
{
    edict_t *best = nullptr;
    float best_score = -1.0f;

    if (!self)
        return nullptr;

    for (uint32_t i = 0; i < globals.num_edicts; i++)
    {
        edict_t *ent = &g_edicts[i];

        float score = Actor_ScoreThreatTarget(self, escort, ent, max_dist);
        if (score > best_score)
        {
            best = ent;
            best_score = score;
        }
    }

    if (!best)
        return nullptr;

    return best;
}

static bool Actor_TrySwitchToClearThreat(edict_t *self, edict_t *escort, float max_dist, bool urgent_lane_blocked)
{
    if (!Actor_IsCompanion(self))
        return false;

    // Use strafe_check_time (unused by ground monsters) because ai_checkattack constantly
    // resets search_time while enemy_vis is true.
    if (!urgent_lane_blocked && self->monsterinfo.strafe_check_time > level.time)
        return false;

    self->monsterinfo.strafe_check_time = level.time + (urgent_lane_blocked ? 250_ms : 650_ms);
    edict_t *better = Actor_FindThreatTarget(self, escort, max_dist);
    if (!better || better == self->enemy)
        return false;

    float cur_score = self->enemy ? Actor_ScoreThreatTarget(self, escort, self->enemy, max_dist) : -1.0f;
    float new_score = Actor_ScoreThreatTarget(self, escort, better, max_dist);
    float switch_margin = urgent_lane_blocked ? 100.0f : 220.0f;

    if (new_score > cur_score + switch_margin)
    {
        if (self->enemy && Actor_IsHostileMonster(self->enemy))
            self->oldenemy = self->enemy;
        self->enemy = better;
        if (!(self->monsterinfo.aiflags & AI_ACTOR_DEFENSIVE_FIRE))
            self->goalentity = better;
        self->monsterinfo.trail_time = level.time;
        self->monsterinfo.checkattack_time = level.time;
        return true;
    }

    return false;
}

static bool Actor_ShouldWithdraw(edict_t *self, edict_t *escort, edict_t *threat)
{
    if (!self || !Actor_IsValidEscortTarget(escort) || !Actor_IsHostileMonster(threat))
        return false;

    float health_fraction = (float) self->health / max(1, self->max_health);
    if (health_fraction > ACTOR_WITHDRAW_HEALTH_FRACTION)
        return false;

    if (threat->enemy != self && threat->enemy != escort)
        return false;

    float escort_dist = (escort->s.origin - self->s.origin).length();
    float threat_dist = (threat->s.origin - self->s.origin).length();

    // Never disarm and stand helplessly if already beside the escort or cornered point-blank.
    if (escort_dist <= ACTOR_WITHDRAW_PLAYER_DISTANCE || threat_dist <= ACTOR_SELF_DEFENSE_RANGE)
        return false;

    return health_fraction < 0.25f || escort_dist > ACTOR_WITHDRAW_PLAYER_DISTANCE;
}

static bool Actor_FindEnemyTarget(edict_t *self, float max_dist = 0.0f)
{
    if (!self)
        return false;

    Actor_ClearPlayerEnemy(self);

    edict_t *escort = Actor_SelectEscortTarget(self);
    edict_t *best = Actor_FindThreatTarget(self, escort, max_dist);

    if (!best)
        return false;

    if (escort)
        self->target_ent = escort;

    if (Actor_ShouldWithdraw(self, escort, best))
        return false;

    if (Actor_ShouldPrioritizeFollow(self, escort, best))
        return false;

    if (Actor_BeginDefensiveFire(self, escort, best))
    {
        Actor_AlertNearbyAllies(self, escort, best);
        return true;
    }

    self->monsterinfo.aiflags &= ~AI_ACTOR_FOLLOW;
    if (self->enemy && self->enemy != best && Actor_IsHostileMonster(self->enemy))
        self->oldenemy = self->enemy;
    self->enemy = best;
    FoundTarget(self);
    Actor_AlertNearbyAllies(self, escort, best);
    return true;
}

static bool Actor_FindFollowTarget(edict_t *self)
{
    edict_t *escort = nullptr;
    edict_t *goal = nullptr;

    if (!self)
        return false;

    if (Actor_IsOnLadder(self))
        return true;

    Actor_ClearPlayerEnemy(self);
    escort = Actor_SelectEscortTarget(self);

    if (!escort)
    {
        self->monsterinfo.aiflags &= ~(AI_ACTOR_FOLLOW | AI_ACTOR_DEFENSIVE_FIRE);
        self->target_ent = nullptr;
        self->goalentity = self->movetarget = nullptr;
        return false;
    }

    self->target_ent = escort;
    self->monsterinfo.aiflags |= AI_ACTOR_FOLLOW;
    self->monsterinfo.aiflags &= ~AI_ACTOR_DEFENSIVE_FIRE;

    goal = Actor_SelectFollowGoal(self, escort);
    self->goalentity = self->movetarget = goal;

    if (!goal)
    {
        self->monsterinfo.stand(self);
        return true;
    }

    bool escort_reachable = visible(self, escort) && !Actor_SegmentHitsLockedDoor(self, escort->s.origin);
    if (escort_reachable)
        self->monsterinfo.duck_wait_time = 0_ms;

    if (self->monsterinfo.duck_wait_time > level.time)
    {
        self->monsterinfo.stand(self);
        return true;
    }

    if (Actor_SegmentHitsLockedDoor(self, goal->s.origin))
    {
        float detour_yaw = 0.0f;
        if (!Actor_FindClearSteerYaw(self, goal->s.origin, goal, detour_yaw))
        {
            self->monsterinfo.duck_wait_time = level.time + 2_sec;
            self->monsterinfo.stand(self);
            return true;
        }
    }

    vec3_t dir = goal->s.origin - self->s.origin;
    float dist = dir.length();
    float escort_dist = (escort->s.origin - self->s.origin).length();
    bool following_breadcrumb = (goal != escort);

    vec3_t yield_goal;
    bool needs_yield = Actor_BuildYieldGoal(self, escort, yield_goal);

    const mmove_t *move = self->monsterinfo.active_move.pointer();
    bool is_running = move && move->frame && move->frame[0].aifunc == ai_run;
    bool is_walking = move && move->frame && move->frame[0].aifunc == ai_walk;

    float stop_distance = Actor_PlayerInFrontArc(escort, self) ? ACTOR_FOLLOW_FRONT_STOP_DISTANCE : ACTOR_FOLLOW_STOP_DISTANCE;
    float walk_distance = max(ACTOR_FOLLOW_WALK_DISTANCE, stop_distance + 16.0f);
    bool should_run =
        escort_dist >= ACTOR_FOLLOW_RUN_DISTANCE ||
        (is_running && escort_dist >= ACTOR_FOLLOW_RUN_DISTANCE - 96.0f) ||
        (following_breadcrumb && escort_dist >= walk_distance);
    bool should_keep_walking =
        needs_yield ||
        following_breadcrumb ||
        fabsf(escort->s.origin[2] - self->s.origin[2]) > 56.0f ||
        ((is_walking || is_running) && dist >= stop_distance);

    if (should_run)
        self->monsterinfo.run(self);
    else if (dist >= walk_distance || should_keep_walking)
        self->monsterinfo.walk(self);
    else
        self->monsterinfo.stand(self);

    // Do not clobber an active obstacle-avoidance detour yaw while moving around cover.
    bool detouring = self->monsterinfo.bad_move_time > level.time || self->monsterinfo.random_change_time > level.time;
    if (!detouring)
    {
        if (!should_run && !(dist >= walk_distance || should_keep_walking) && escort->client)
            self->ideal_yaw = escort->client->v_angle[YAW];
        else if (dist > 0.0f)
            self->ideal_yaw = vectoyaw(dir);

        if (!(self->monsterinfo.aiflags & AI_MANUAL_STEERING))
            M_ChangeYaw(self);
    }

    return true;
}

static void Actor_RunFollow(edict_t *self, float dist)
{
    if (Actor_IsCompanion(self) &&
        Actor_FindEnemyTarget(self, ACTOR_PLAYER_PROTECT_RANGE))
    {
        return;
    }

    Actor_MoveFollowGoal(self, dist);
    if (!self->inuse)
        return;

    Actor_FindFollowTarget(self);
}

bool Actor_ReactToDamage(edict_t *self, edict_t *attacker, edict_t *inflictor)
{
    if (!Actor_IsCompanion(self))
        return false;

    if ((inflictor) && inflictor->classname && !strcmp(inflictor->classname, "tesla_mine"))
        return false;

    edict_t *threat = Actor_ResolveDamageThreat(attacker, inflictor);
    if (!threat)
    {
        if (!attacker || !attacker->inuse || attacker == self || attacker == self->enemy)
            return true;

        if (attacker->client || (attacker->monsterinfo.aiflags & AI_GOOD_GUY))
            return true;

        return true;
    }

    if ((self->monsterinfo.aiflags & (AI_ACTOR_SHOOT_ONCE | AI_ACTOR_TEMP_HOLD)) && self->enemy && self->enemy->inuse)
        return true;

    edict_t *escort = Actor_SelectEscortTarget(self);
    if (escort)
        self->target_ent = escort;

    if (Actor_ShouldWithdraw(self, escort, threat))
    {
        self->enemy = nullptr;
        self->goalentity = self->movetarget;
        return true;
    }

    self->monsterinfo.aiflags &= ~AI_SOUND_TARGET;

    if (self->enemy && self->enemy != threat && Actor_IsHostileMonster(self->enemy))
        self->oldenemy = self->enemy;

    if (Actor_BeginDefensiveFire(self, escort, threat))
    {
        Actor_AlertNearbyAllies(self, escort, threat);
        return true;
    }

    self->enemy = threat;

    if (!(self->monsterinfo.aiflags & AI_DUCKED))
        FoundTarget(self);

    Actor_AlertNearbyAllies(self, escort, threat);
    return true;
}

static void Actor_RunDefensiveFollow(edict_t *self, float dist)
{
    edict_t *escort = Actor_IsValidEscortTarget(self->target_ent) ? self->target_ent : Actor_SelectEscortTarget(self);
    if (escort)
        self->target_ent = escort;

    // State priority: if the escort moved far ahead or around a corner and our current target
    // is not an urgent threat to the escort or self, break off and rejoin the escort.
    if (Actor_ShouldPrioritizeFollow(self, escort, self->enemy))
    {
        self->monsterinfo.aiflags &= ~AI_ACTOR_DEFENSIVE_FIRE;
        self->enemy = nullptr;
        self->oldenemy = nullptr;
        self->monsterinfo.last_player_enemy = nullptr;
        Actor_FindFollowTarget(self);
        return;
    }

    // Evaluate our current firing lane up-front so a friendly-blocked actor can switch
    // immediately to another visible target with a clear lane.
    actor_shot_status_t shot_status = actor_shot_status_t::CLEAR;
    edict_t *shot_blocker = nullptr;
    vec3_t aim_target = {};
    if (self->enemy && self->enemy->inuse && visible(self, self->enemy))
    {
        vec3_t eye_start = self->s.origin + vec3_t { 0.0f, 0.0f, (float) self->viewheight };
        aim_target = Actor_EstimateEnemyAimPoint(self->enemy);
        shot_status = Actor_EvaluateShot(self, eye_start, aim_target, &shot_blocker);
    }

    if (Actor_TrySwitchToClearThreat(self, escort, ACTOR_PLAYER_PROTECT_RANGE, shot_status == actor_shot_status_t::BLOCKED_FRIENDLY))
    {
        if (self->enemy && self->enemy->inuse && visible(self, self->enemy))
        {
            vec3_t eye_start = self->s.origin + vec3_t { 0.0f, 0.0f, (float) self->viewheight };
            aim_target = Actor_EstimateEnemyAimPoint(self->enemy);
            shot_status = Actor_EvaluateShot(self, eye_start, aim_target, &shot_blocker);
        }
    }

    bool retval = ai_checkattack(self, dist);
    if (!self->inuse)
        return;

    if (!self->enemy || !self->enemy->inuse)
        return;

    if (enemy_vis)
    {
        self->monsterinfo.aiflags &= ~AI_LOST_SIGHT;
    }
    else if (self->monsterinfo.trail_time + ACTOR_DEFENSIVE_FIRE_TIMEOUT <= level.time &&
        (!self->enemy || !self->enemy->inuse ||
            ((self->enemy->enemy != self) && (!escort || self->enemy->enemy != escort))))
    {
        self->monsterinfo.aiflags &= ~AI_ACTOR_DEFENSIVE_FIRE;
        self->enemy = nullptr;
        self->oldenemy = nullptr;
        self->monsterinfo.last_player_enemy = nullptr;
        Actor_FindFollowTarget(self);
        return;
    }

    // Never overwrite enemy_yaw with escort movement while turning to shoot or attacking.
    if (retval || self->monsterinfo.attack_state >= AS_MISSILE)
        return;

    // Kite backward if a melee/close-quarters hostile rushes inside rifle standoff range.
    if (enemy_vis && (self->enemy->s.origin - self->s.origin).length() < ACTOR_COMBAT_MIN_RANGE)
    {
        if (Actor_TryBackpedal(self, dist))
            return;
    }

    // Strafe laterally around blocking players, fellow misc_actors, or cover, or while dodging.
    if ((self->monsterinfo.attack_state == AS_SLIDING || (self->monsterinfo.aiflags & AI_DODGING)) &&
        (enemy_vis || (self->monsterinfo.aiflags & AI_DODGING)))
    {
        ai_run_slide(self, dist);
        if (self->monsterinfo.attack_state == AS_SLIDING)
            return;
    }
    else if (enemy_vis && shot_status != actor_shot_status_t::CLEAR &&
        Actor_ChooseFlankDirection(self, aim_target, shot_blocker))
    {
        self->monsterinfo.attack_state = AS_SLIDING;
        ai_run_slide(self, dist);
        if (self->monsterinfo.attack_state == AS_SLIDING)
            return;
    }

    // Advance around partial cover when our view is blocked by world geometry and flanking couldn't clear it.
    if (enemy_vis && shot_status == actor_shot_status_t::BLOCKED_WORLD &&
        !Actor_CheckFriendlyAhead(self, enemy_yaw, 48.0f))
    {
        self->ideal_yaw = enemy_yaw;
        if (M_walkmove(self, enemy_yaw, dist))
            return;
    }

    bool escort_far = escort && (escort->s.origin - self->s.origin).length() > ACTOR_FOLLOW_RUN_DISTANCE * 0.85f;
    bool in_player_fireline = escort && Actor_IsInPlayerFireLine(self, escort);
    bool moved = false;
    if (escort && (escort_far || !enemy_vis || in_player_fireline || Actor_PlayerInFrontArc(escort, self)))
        moved = Actor_MoveFollowGoal(self, dist, self->enemy);

    if (!self->inuse)
        return;

    if (!moved && self->enemy)
    {
        vec3_t dir = self->enemy->s.origin - self->s.origin;
        self->ideal_yaw = vectoyaw(dir);
        if (!(self->monsterinfo.aiflags & AI_MANUAL_STEERING))
            M_ChangeYaw(self);
    }

    if (!enemy_vis && self->enemy &&
        (!escort || self->enemy->enemy != escort) &&
        self->enemy->enemy != self &&
        (self->enemy->s.origin - self->s.origin).length() > ACTOR_THREAT_DROP_RANGE)
    {
        self->monsterinfo.aiflags &= ~AI_ACTOR_DEFENSIVE_FIRE;
        self->enemy = nullptr;
        self->oldenemy = nullptr;
        self->monsterinfo.last_player_enemy = nullptr;
        Actor_FindFollowTarget(self);
        return;
    }
}

static bool Actor_RunCombatTactics(edict_t *self, float dist, edict_t *escort)
{
    if (!self->enemy || !self->enemy->inuse || !visible(self, self->enemy))
        return false;

    vec3_t eye_start = self->s.origin + vec3_t { 0.0f, 0.0f, (float) self->viewheight };
    vec3_t aim_target = Actor_EstimateEnemyAimPoint(self->enemy);
    edict_t *shot_blocker = nullptr;
    actor_shot_status_t shot_status = Actor_EvaluateShot(self, eye_start, aim_target, &shot_blocker);

    if (Actor_TrySwitchToClearThreat(self, escort, ACTOR_PATH_COMBAT_RANGE, shot_status == actor_shot_status_t::BLOCKED_FRIENDLY))
    {
        if (self->enemy && self->enemy->inuse && visible(self, self->enemy))
        {
            aim_target = Actor_EstimateEnemyAimPoint(self->enemy);
            shot_status = Actor_EvaluateShot(self, eye_start, aim_target, &shot_blocker);
        }
    }

    bool retval = ai_checkattack(self, dist);
    if (!self->inuse || !self->enemy || !self->enemy->inuse)
        return true;

    if (enemy_vis)
    {
        if (self->monsterinfo.aiflags & AI_LOST_SIGHT)
        {
            self->monsterinfo.aiflags &= ~AI_LOST_SIGHT;
            if (self->monsterinfo.move_block_change_time < level.time)
                self->monsterinfo.aiflags &= ~AI_TEMP_MELEE_COMBAT;
        }
        self->monsterinfo.last_sighting = self->monsterinfo.saved_goal = self->enemy->s.origin;
        self->monsterinfo.trail_time = level.time;
        self->monsterinfo.blind_fire_target = self->monsterinfo.last_sighting + (self->enemy->velocity * -0.1f);
        self->monsterinfo.blind_fire_delay = 0_ms;
    }

    if (retval || self->monsterinfo.attack_state >= AS_MISSILE)
        return true;

    float enemy_dist = (self->enemy->s.origin - self->s.origin).length();

    // Maintain ranged standoff against rushing close-quarters monsters.
    if (enemy_vis && enemy_dist < ACTOR_COMBAT_MIN_RANGE && Actor_TryBackpedal(self, dist))
        return true;

    // Strafe laterally around blocking players, fellow misc_actors, or cover, or while dodging.
    if ((self->monsterinfo.attack_state == AS_SLIDING || (self->monsterinfo.aiflags & AI_DODGING)) &&
        (enemy_vis || (self->monsterinfo.aiflags & AI_DODGING)))
    {
        ai_run_slide(self, dist);
        if (self->monsterinfo.attack_state == AS_SLIDING)
            return true;
    }
    else if (enemy_vis && shot_status != actor_shot_status_t::CLEAR &&
        Actor_ChooseFlankDirection(self, aim_target, shot_blocker))
    {
        self->monsterinfo.attack_state = AS_SLIDING;
        ai_run_slide(self, dist);
        if (self->monsterinfo.attack_state == AS_SLIDING)
            return true;
    }

    // If pinned in a tight lane behind a friendly, hold disciplined fire/stance instead of shoving them.
    if (shot_status == actor_shot_status_t::BLOCKED_FRIENDLY)
    {
        self->ideal_yaw = enemy_yaw;
        if (!(self->monsterinfo.aiflags & AI_MANUAL_STEERING))
            M_ChangeYaw(self);
        return true;
    }

    // Advance only when outside effective rifle range (or blocked by world geometry) and no friendly is directly ahead.
    if ((enemy_dist > ACTOR_COMBAT_ADVANCE_RANGE || shot_status == actor_shot_status_t::BLOCKED_WORLD) &&
        !Actor_CheckFriendlyAhead(self, enemy_yaw, 56.0f))
    {
        if (fabsf(self->enemy->s.origin[2] - self->s.origin[2]) > 48.0f && Actor_TryStartLadder(self, self->enemy, dist))
            return true;
        M_MoveToGoal(self, dist);
    }
    else
    {
        self->ideal_yaw = enemy_yaw;
        if (!(self->monsterinfo.aiflags & AI_MANUAL_STEERING))
            M_ChangeYaw(self);
    }

    return true;
}

static void ai_stand_tail(edict_t *self)
{
    vec3_t v;

    Actor_SanitizeEnemy(self);

    if (self->enemy)
    {
        v = self->enemy->s.origin - self->s.origin;
        self->ideal_yaw = vectoyaw(v);
        M_ChangeYaw(self);
        bool attacking = ai_checkattack(self, 0);
        if (!attacking && self->enemy && self->enemy->inuse &&
            !(self->monsterinfo.aiflags & AI_STAND_GROUND))
        {
            self->monsterinfo.run(self);
        }
        return;
    }

    if (FindTarget(self))
        return;

    if (self->monsterinfo.aiflags & (AI_STAND_GROUND | AI_TEMP_STAND_GROUND))
        return;

    if (self->monsterinfo.pausetime && (level.time > self->monsterinfo.pausetime))
    {
        self->monsterinfo.walk(self);
        return;
    }

    if (!(self->spawnflags & SPAWNFLAG_MONSTER_AMBUSH) && self->monsterinfo.idle &&
        (level.time > self->monsterinfo.idle_time))
    {
        if (self->monsterinfo.idle_time)
        {
            self->monsterinfo.idle(self);
            self->monsterinfo.idle_time = level.time + random_time(15_sec, 30_sec);
        }
        else
        {
            self->monsterinfo.idle_time = level.time + random_time(15_sec);
        }
    }
}

/*
=================
AI_GetSightClient

For a given monster, check active players to see
who we can see. We don't care who we see, as long
as it's something we can shoot.
=================
*/
edict_t *AI_GetSightClient(edict_t *self)
{
    if (level.intermissiontime)
        return nullptr;

    edict_t **visible_players = (edict_t **) alloca(sizeof(edict_t *) * game.maxclients);
    size_t num_visible = 0;

    for (auto player : active_players())
    {
        if (player->health <= 0 || player->deadflag || !player->solid)
            continue;
        else if (player->flags & (FL_NOTARGET | FL_DISGUISED))
            continue;

        // if we're touching them, allow to pass through
        if (!boxes_intersect(self->absmin, self->absmax, player->absmin, player->absmax))
        {
            if ((!(self->monsterinfo.aiflags & AI_THIRD_EYE) && !infront(self, player)) || !visible(self, player))
                continue;
        }

        visible_players[num_visible++] = player; // got one
    }

    if (!num_visible)
        return nullptr;

    return visible_players[irandom(num_visible)];
}

//============================================================================

/*
=============
ai_move

Move the specified distance at current facing.
This replaces the QC functions: ai_forward, ai_back, ai_pain, and ai_painforward
==============
*/
void ai_move(edict_t *self, float dist)
{
    M_walkmove(self, self->s.angles[YAW], dist);
}

/*
=============
ai_stand

Used for standing around and looking for players
Distance is for slight position adjustments needed by the animations
==============
*/
void ai_stand(edict_t *self, float dist)
{
    vec3_t v;
    // ROGUE
    bool retval;
    // ROGUE

    if (dist || (self->monsterinfo.aiflags & AI_ALTERNATE_FLY))
        M_walkmove(self, self->s.angles[YAW], dist);

    if ((self->monsterinfo.aiflags & AI_GOOD_GUY) &&
        (self->monsterinfo.aiflags & (AI_ACTOR_PATH_IDLE | AI_ACTOR_FOLLOW)))
    {
        ai_stand_tail(self);
        return;
    }

    if (self->monsterinfo.aiflags & AI_STAND_GROUND)
    {
        // [Paril-KEX] check if we've been pushed out of our point_combat
        if (!(self->monsterinfo.aiflags & AI_TEMP_STAND_GROUND) &&
            self->movetarget && self->movetarget->classname && !strcmp(self->movetarget->classname, "point_combat"))
        {
            if (!boxes_intersect(self->absmin, self->absmax, self->movetarget->absmin, self->movetarget->absmax))
            {
                self->monsterinfo.aiflags &= ~AI_STAND_GROUND;
                self->monsterinfo.aiflags |= AI_COMBAT_POINT;
                self->goalentity = self->movetarget;
                self->monsterinfo.run(self);
                return;
            }
        }

        if (self->enemy && !(self->enemy->classname && !strcmp(self->enemy->classname, "player_noise")))
        {
            v = self->enemy->s.origin - self->s.origin;
            self->ideal_yaw = vectoyaw(v);
            if (!FacingIdeal(self) && (self->monsterinfo.aiflags & AI_TEMP_STAND_GROUND))
            {
                self->monsterinfo.aiflags &= ~(AI_STAND_GROUND | AI_TEMP_STAND_GROUND);
                self->monsterinfo.run(self);
            }
            // ROGUE
            if (!(self->monsterinfo.aiflags & AI_MANUAL_STEERING))
                // ROGUE
                M_ChangeYaw(self);
            // find out if we're going to be shooting
            retval = ai_checkattack(self, 0);
            // record sightings of player
            if ((self->enemy) && (self->enemy->inuse))
            {
                if (visible(self, self->enemy))
                {
                    self->monsterinfo.aiflags &= ~AI_LOST_SIGHT;
                    self->monsterinfo.last_sighting = self->monsterinfo.saved_goal = self->enemy->s.origin;
                    self->monsterinfo.blind_fire_target = self->monsterinfo.last_sighting + (self->enemy->velocity * -0.1f);
                    self->monsterinfo.trail_time = level.time;
                    self->monsterinfo.blind_fire_delay = 0_ms;
                }
                else
                {
                    if (FindTarget(self))
                        return;
                    
                    self->monsterinfo.aiflags |= AI_LOST_SIGHT;
                }

                // Paril: fixes rare cases of a stand ground monster being stuck
                // aiming at a sound target that they can still see
                if ((self->monsterinfo.aiflags & AI_SOUND_TARGET) && !retval)
                {
                    if (FindTarget(self))
                        return;
                }
            }
            // check retval to make sure we're not blindfiring
            else if (!retval)
            {
                FindTarget(self);
                return;
            }
            // ROGUE
        }
        else
            FindTarget(self);
        return;
    }

    // Paril: this fixes a bug somewhere else that sometimes causes
    // a monster to be given an enemy without ever calling HuntTarget.
    if (self->enemy && !(self->monsterinfo.aiflags & AI_SOUND_TARGET))
    {
        HuntTarget(self);
        return;
    }

    if (FindTarget(self))
        return;

    if (level.time > self->monsterinfo.pausetime)
    {
        self->monsterinfo.walk(self);
        return;
    }

    if (!(self->spawnflags & SPAWNFLAG_MONSTER_AMBUSH) && (self->monsterinfo.idle) &&
        (level.time > self->monsterinfo.idle_time))
    {
        if (self->monsterinfo.idle_time)
        {
            self->monsterinfo.idle(self);
            self->monsterinfo.idle_time = level.time + random_time(15_sec, 30_sec);
        }
        else
        {
            self->monsterinfo.idle_time = level.time + random_time(15_sec);
        }
    }
}

/*
=============
ai_walk

The monster is walking it's beat
=============
*/
void ai_walk(edict_t *self, float dist)
{
    edict_t *temp_goal = nullptr;

    if (Actor_IsOnLadder(self))
        return;

    if (Actor_SanitizeEnemy(self) && self->enemy)
    {
        self->monsterinfo.run(self);
        return;
    }

    if ((self->monsterinfo.aiflags & AI_GOOD_GUY) &&
        (self->monsterinfo.aiflags & AI_ACTOR_PATH_IDLE))
    {
        if (Actor_IsCompanion(self))
            Actor_MoveFollowGoal(self, dist);
        else
            M_MoveToGoal(self, dist);
        if (!self->inuse || Actor_IsOnLadder(self))
            return;
        FindTarget(self);
        return;
    }

    if (!self->goalentity && (self->monsterinfo.aiflags & AI_GOOD_GUY))
    {
        vec3_t fwd;
        AngleVectors(self->s.angles, fwd, nullptr, nullptr);

        temp_goal = G_Spawn();
        temp_goal->s.origin = self->s.origin + fwd * 64;
        self->goalentity = temp_goal;
    }

    edict_t *saved_goal = nullptr;
    alignas(edict_t) unsigned char ladder_goal_storage[sizeof(edict_t)] = {};
    if (Actor_IsCompanion(self) && self->goalentity && self->goalentity->inuse)
    {
        if (Actor_TryStartLadder(self, self->goalentity, dist))
        {
            if (temp_goal)
            {
                G_FreeEdict(temp_goal);
                self->goalentity = nullptr;
            }
            return;
        }

        vec3_t ladder_entry;
        if (Actor_FindNearbyLadderEntry(self, self->goalentity->s.origin, ladder_entry))
        {
            edict_t *lgoal = reinterpret_cast<edict_t *>(ladder_goal_storage);
            lgoal->inuse = true;
            lgoal->s.origin = ladder_entry;
            lgoal->absmin = ladder_entry;
            lgoal->absmax = ladder_entry;
            saved_goal = self->goalentity;
            self->goalentity = lgoal;
        }
    }

    M_MoveToGoal(self, dist);

    if (saved_goal)
        self->goalentity = saved_goal;

    if (temp_goal)
    {
        G_FreeEdict(temp_goal);
        self->goalentity = nullptr;
    }

    if (!self->inuse || Actor_IsOnLadder(self))
        return;

    // check for noticing a player
    if (FindTarget(self))
        return;

    if ((self->monsterinfo.search) && (level.time > self->monsterinfo.idle_time))
    {
        if (self->monsterinfo.idle_time)
        {
            self->monsterinfo.search(self);
            self->monsterinfo.idle_time = level.time + random_time(15_sec, 30_sec);
        }
        else
        {
            self->monsterinfo.idle_time = level.time + random_time(15_sec);
        }
    }
}

/*
=============
ai_charge

Turns towards target and advances
Use this call with a distance of 0 to replace ai_face
==============
*/
void ai_charge(edict_t *self, float dist)
{
    vec3_t v;
    // ROGUE
    float ofs;

    // PMM - made AI_MANUAL_STEERING affect things differently here .. they turn, but
    // don't set the ideal_yaw

    // This is put in there so monsters won't move towards the origin after killing
    // a tesla. This could be problematic, so keep an eye on it.
    if (!self->enemy || !self->enemy->inuse) // PGM
        return;                              // PGM

    // PMM - save blindfire target
    if (visible(self, self->enemy))
        self->monsterinfo.blind_fire_target = self->enemy->s.origin + (self->enemy->velocity * -0.1f);
    // pmm

    if (!(self->monsterinfo.aiflags & AI_MANUAL_STEERING))
    {
        // ROGUE
        v = self->enemy->s.origin - self->s.origin;
        self->ideal_yaw = vectoyaw(v);
        // ROGUE
    }
    // ROGUE
    M_ChangeYaw(self);

    if (dist || (self->monsterinfo.aiflags & AI_ALTERNATE_FLY))
    // ROGUE
    {
        if (self->monsterinfo.aiflags & AI_CHARGING)
        {
            M_MoveToGoal(self, dist);
            return;
        }
        // circle strafe support
        if (self->monsterinfo.attack_state == AS_SLIDING)
        {
            // if we're fighting a tesla, NEVER circle strafe
            if ((self->enemy) && (self->enemy->classname) && (!strcmp(self->enemy->classname, "tesla_mine")))
                ofs = 0;
            else if (self->monsterinfo.lefty)
                ofs = 90;
            else
                ofs = -90;

            dist *= self->monsterinfo.active_move->sidestep_scale;

            if (M_walkmove(self, self->ideal_yaw + ofs, dist))
                return;

            self->monsterinfo.lefty = !self->monsterinfo.lefty;
            M_walkmove(self, self->ideal_yaw - ofs, dist);
        }
        else
            // ROGUE
            M_walkmove(self, self->s.angles[YAW], dist);
        // ROGUE
    }
    // ROGUE

    // [Paril-KEX] if our enemy is literally right next to us, give
    // us more rotational speed so we don't get circled
    if (range_to(self, self->enemy) <= RANGE_MELEE * 2.5f)
        M_ChangeYaw(self);
}

/*
=============
ai_turn

don't move, but turn towards ideal_yaw
Distance is for slight position adjustments needed by the animations
=============
*/
void ai_turn(edict_t *self, float dist)
{
    if (dist || (self->monsterinfo.aiflags & AI_ALTERNATE_FLY))
        M_walkmove(self, self->s.angles[YAW], dist);

    if (FindTarget(self))
        return;

    // ROGUE
    if (!(self->monsterinfo.aiflags & AI_MANUAL_STEERING))
        // ROGUE
        M_ChangeYaw(self);
}

/*

.enemy
Will be world if not currently angry at anyone.

.movetarget
The next path spot to walk toward.  If .enemy, ignore .movetarget.
When an enemy is killed, the monster will try to return to it's path.

.hunt_time
Set to time + something when the player is in sight, but movement straight for
him is blocked.  This causes the monster to use wall following code for
movement direction instead of sighting on the player.

.ideal_yaw
A yaw angle of the intended direction, which will be turned towards at up
to 45 deg / state.  If the enemy is in view and hunt_time is not active,
this will be the exact line towards the enemy.

.pausetime
A monster will leave it's stand state and head towards it's .movetarget when
time > .pausetime.

walkmove(angle, speed) primitive is all or nothing
*/

/*
=============
range_to

returns the distance of an entity relative to self.
in general, the results determine how an AI reacts:
melee	melee range, will become hostile even if back is turned
near	visibility and infront, or visibility and show hostile
mid	    infront and show hostile
> mid	only triggered by damage
=============
*/
float range_to(edict_t *self, edict_t *other)
{
    return distance_between_boxes(self->absmin, self->absmax, other->absmin, other->absmax);
}

/*
=============
visible

returns 1 if the entity is visible to self, even if not infront ()
=============
*/
bool visible(edict_t *self, edict_t *other, bool through_glass)
{
    // never visible
    if (other->flags & FL_NOVISIBLE)
        return false;

    // [Paril-KEX] bit of a hack, but we'll tweak monster-player visibility
    // if they have the invisibility powerup.
    if (other->client)
    {
        // always visible in rtest
        if (self->hackflags & HACKFLAG_ATTACK_PLAYER)
            return self->inuse;

        // fix intermission
        if (!other->solid)
            return false;

        if (other->client->invisible_time > level.time)
        {
            // can't see us at all after this time
            if (other->client->invisibility_fade_time <= level.time)
                return false;

            // otherwise, throw in some randomness
            if (frandom() > other->s.alpha)
                return false;
        }
    }

    vec3_t  spot1;
    vec3_t  spot2;
    trace_t trace;

    spot1 = self->s.origin;
    spot1[2] += self->viewheight;
    spot2 = other->s.origin;
    spot2[2] += other->viewheight;

    contents_t mask = MASK_OPAQUE;

    if (!through_glass)
        mask |= CONTENTS_WINDOW;

    trace = gi.traceline(spot1, spot2, self, mask);
    return trace.fraction == 1.0f || trace.ent == other; // PGM
}

/*
=============
infront

returns 1 if the entity is in front (in sight) of self
=============
*/
bool infront(edict_t *self, edict_t *other)
{
    vec3_t vec;
    float  dot;
    vec3_t forward;

    AngleVectors(self->s.angles, forward, nullptr, nullptr);
    vec = other->s.origin - self->s.origin;
    vec.normalize();
    dot = vec.dot(forward);

    // [Paril-KEX] if we're an ambush monster, reduce our cone of
    // vision to not ruin surprises, unless we already had an enemy.
    if (self->spawnflags.has(SPAWNFLAG_MONSTER_AMBUSH) && !self->monsterinfo.trail_time && !self->enemy)
        return dot > 0.15f;

    return dot > -0.30f;
}

//============================================================================

void HuntTarget(edict_t *self, bool animate_state)
{
    vec3_t vec;

    self->goalentity = self->enemy;
    if (animate_state)
    {
        if (self->monsterinfo.aiflags & AI_STAND_GROUND)
            self->monsterinfo.stand(self);
        else
            self->monsterinfo.run(self);
    }
    vec = self->enemy->s.origin - self->s.origin;
    self->ideal_yaw = vectoyaw(vec);
}

void FoundTarget(edict_t *self)
{
    // let other monsters see this monster for a while
    if (self->enemy->client)
    {
        // ROGUE
        if (self->enemy->flags & FL_DISGUISED)
            self->enemy->flags &= ~FL_DISGUISED;
        // ROGUE

        self->enemy->client->sight_entity = self;
        self->enemy->client->sight_entity_time = level.time;

        self->enemy->show_hostile = level.time + 1_sec; // wake up other monsters
    }

    // [Paril-KEX] the first time we spot something, give us a bit of a grace
    // period on firing
    if (!self->monsterinfo.trail_time)
        self->monsterinfo.attack_finished = level.time + 600_ms;

    // give easy/medium a little more reaction time
    self->monsterinfo.attack_finished += skill->integer == 0 ? 400_ms : skill->integer == 1 ? 200_ms : 0_ms;

    self->monsterinfo.last_sighting = self->monsterinfo.saved_goal = self->enemy->s.origin;
    self->monsterinfo.trail_time = level.time;
    // ROGUE
    self->monsterinfo.blind_fire_target = self->monsterinfo.last_sighting + (self->enemy->velocity * -0.1f);
    self->monsterinfo.blind_fire_delay = 0_ms;
    // ROGUE
    // [Paril-KEX] for alternate fly, pick a new position immediately
    self->monsterinfo.fly_position_time = 0_ms;

    self->monsterinfo.aiflags &= ~AI_THIRD_EYE;

    // Paril: if we're heading to a combat point/path corner, don't
    // hunt the new target yet.
    if (self->monsterinfo.aiflags & AI_COMBAT_POINT)
        return;

    if (!self->combattarget)
    {
        Actor_EngageEnemy(self);
        return;
    }

    self->goalentity = self->movetarget = G_PickTarget(self->combattarget);
    if (!self->movetarget)
    {
        self->goalentity = self->movetarget = self->enemy;
        Actor_EngageEnemy(self);
        gi.Com_PrintFmt("{}: combattarget {} not found\n", *self, self->combattarget);
        return;
    }

    // clear out our combattarget, these are a one shot deal
    self->combattarget = nullptr;
    self->monsterinfo.aiflags |= AI_COMBAT_POINT;

    // clear the targetname, that point is ours!
    // [Paril-KEX] not any more, we can re-use them
    //self->movetarget->targetname = nullptr;
    self->monsterinfo.pausetime = 0_ms;

    // run for it
    self->monsterinfo.run(self);
}

// [Paril-KEX] monsters that were alerted by players will
// be temporarily stored on player entities, so we can
// check them & get mad at them even around corners
static edict_t *AI_GetMonsterAlertedByPlayers(edict_t *self)
{
    for (auto player : active_players())
    {
        // dead
        if (player->health <= 0 || player->deadflag || !player->solid)
            continue;

        // we didn't alert any other monster, or it wasn't recently
        if (!player->client->sight_entity || !(player->client->sight_entity_time >= (level.time - FRAME_TIME_S)))
            continue;

        // if we can't see the monster, don't bother
        if (!visible(self, player->client->sight_entity))
            continue;

        // probably good
        return player->client->sight_entity;
    }
    
    return nullptr;
}

// [Paril-KEX] per-player sounds
static edict_t *AI_GetSoundClient(edict_t *self, bool direct)
{
    edict_t *best_sound = nullptr;
    float best_distance = std::numeric_limits<float>::max();

    for (auto player : active_players())
    {
        // dead
        if (player->health <= 0 || player->deadflag || !player->solid)
            continue;

        edict_t *sound = direct ? player->client->sound_entity : player->client->sound2_entity;

        if (!sound)
            continue;

        // too late
        gtime_t &time = direct ? player->client->sound_entity_time : player->client->sound2_entity_time;

        if (!(time >= (level.time - FRAME_TIME_S)))
            continue;

        // prefer the closest one we heard
        float dist = (self->s.origin - sound->s.origin).length();

        if (!best_sound || dist < best_distance)
        {
            best_distance = dist;
            best_sound = sound;
        }
    }

    return best_sound;
}

bool G_MonsterSourceVisible(edict_t *self, edict_t *client)
{
    // this is where we would check invisibility
    float r = range_to(self, client);

    if (r > RANGE_MID)
        return false;

    // Paril: revised so that monsters can be woken up
    // by players 'seen' and attacked at by other monsters
    // if they are close enough. they don't have to be visible.
    bool is_visible =
        ((r <= RANGE_NEAR && client->show_hostile >= level.time && !(self->spawnflags & SPAWNFLAG_MONSTER_AMBUSH)) ||
            (visible(self, client) && (r <= RANGE_MELEE || (self->monsterinfo.aiflags & AI_THIRD_EYE) || infront(self, client))));

    return is_visible;
}

/*
===========
FindTarget

Self is currently not attacking anything, so try to find a target

Returns TRUE if an enemy was sighted

When a player fires a missile, the point of impact becomes a fakeplayer so
that monsters that see the impact will respond as if they had seen the
player.

To avoid spending too much time, only a single client (or fakeclient) is
checked each frame.  This means multi player games will have slightly
slower noticing monsters.
============
*/
bool FindTarget(edict_t *self)
{
    edict_t *client = nullptr;
    bool     heardit;
    bool     ignore_sight_sound = false;

    // [Paril-KEX] if we're in a level transition, don't worry about enemies
    if (globals.server_flags & SERVER_FLAG_LOADING)
        return false;

    // N64 cutscene behavior
    if (self->hackflags & HACKFLAG_END_CUTSCENE)
        return false;

    if (self->monsterinfo.aiflags & AI_GOOD_GUY)
    {
        if (self->monsterinfo.aiflags & AI_ACTOR_PATH_IDLE)
        {
            if (Actor_IsCompanion(self) && Actor_FindEnemyTarget(self, ACTOR_PLAYER_PROTECT_RANGE))
                return true;

            return Actor_FindFollowTarget(self);
        }

        if (Actor_IsCompanion(self) &&
            (Actor_IsPathNode(self->goalentity) || Actor_IsPathNode(self->movetarget)))
        {
            return Actor_FindEnemyTarget(self, ACTOR_PATH_COMBAT_RANGE);
        }

        if (Actor_IsCompanion(self) && Actor_FindEnemyTarget(self, ACTOR_PATH_COMBAT_RANGE))
            return true;

        if (self->goalentity && self->goalentity->inuse && self->goalentity->classname)
        {
            if (strcmp(self->goalentity->classname, "target_actor") == 0)
                return false;
        }

        return false;
    }

    // if we're going to a combat point, just proceed
    if (self->monsterinfo.aiflags & AI_COMBAT_POINT)
        return false;

    // if the first spawnflag bit is set, the monster will only wake up on
    // really seeing the player, not another monster getting angry or hearing
    // something

    // revised behavior so they will wake up if they "see" a player make a noise
    // but not weapon impact/explosion noises
    heardit = false;
    
    // Paril: revised so that monsters will first try to consider
    // the current sight client immediately if they can see it.
    // this fixes them dancing in front of you if you fire every frame.
    if ((client = AI_GetSightClient(self)))
    {
        if (client == self->enemy)
        {
            return false;
        }
    }
    // check indirect sources
    if (!client)
    {
        // check monsters that were alerted by players; we can only be alerted if we
        // can see them
        if (!(self->spawnflags & SPAWNFLAG_MONSTER_AMBUSH) && (client = AI_GetMonsterAlertedByPlayers(self)))
        {
            // KEX_FIXME: when does this happen? 
            // [Paril-KEX] adjusted to clear the client
            // so we can try other things
            if (client->enemy == self->enemy ||
                !G_MonsterSourceVisible(self, client))
                client = nullptr;
        }
        // ROGUE

        if (client == nullptr)
        {
            if (level.disguise_violation_time > level.time)
            {
                client = level.disguise_violator;
            }
            // ROGUE
            else if ((client = AI_GetSoundClient(self, true)))
            {
                heardit = true;
            }
            else if (!(self->enemy) && !(self->spawnflags & SPAWNFLAG_MONSTER_AMBUSH) &&
                (client = AI_GetSoundClient(self, false)))
            {
                heardit = true;
            }
        }
    }

    if (!client)
        return false; // no clients to get mad at

    // if the entity went away, forget it
    if (!client->inuse)
        return false;

    if (client == self->enemy)
    {
        bool skip_found = true;

        // [Paril-KEX] slight special behavior if we are currently going to a sound
        // and we hear a new one; because player noises are re-used, this can leave
        // us with the "same" enemy even though it's a different noise.
        if (heardit && (self->monsterinfo.aiflags & AI_SOUND_TARGET))
        {
            vec3_t temp = client->s.origin - self->s.origin;
            self->ideal_yaw = vectoyaw(temp);

            if (!FacingIdeal(self))
                skip_found = false;
            else if (!SV_CloseEnough(self, client, 8.f))
                skip_found = false;

            if (!skip_found && (self->monsterinfo.aiflags & AI_TEMP_STAND_GROUND))
            {
                self->monsterinfo.aiflags &= ~(AI_STAND_GROUND | AI_TEMP_STAND_GROUND);
            }
        }

        if (skip_found)
            return true; // JDC false;
    }

    // ROGUE - hintpath coop fix
    if ((self->monsterinfo.aiflags & AI_HINT_PATH) && coop->integer)
        heardit = false;
    // ROGUE

    if (client->svflags & SVF_MONSTER)
    {
        if (!client->enemy)
            return false;
        if (client->enemy->flags & FL_NOTARGET)
            return false;
    }
    else if (heardit)
    {
        // pgm - a little more paranoia won't hurt....
        if ((client->owner) && (client->owner->flags & FL_NOTARGET))
            return false;
    }
    else if (!client->client)
        return false;

    if (!heardit)
    {
        // this is where we would check invisibility
        float r = range_to(self, client);

        if (r > RANGE_MID)
            return false;

        // Paril: revised so that monsters can be woken up
        // by players 'seen' and attacked at by other monsters
        // if they are close enough. they don't have to be visible.
        bool is_visible =
            ((r <= RANGE_NEAR && client->show_hostile >= level.time && !(self->spawnflags & SPAWNFLAG_MONSTER_AMBUSH)) ||
            (visible(self, client) && (r <= RANGE_MELEE || (self->monsterinfo.aiflags & AI_THIRD_EYE) || infront(self, client))));

        if (!is_visible)
            return false;

        self->enemy = client;

        if (strcmp(self->enemy->classname, "player_noise") != 0)
        {
            self->monsterinfo.aiflags &= ~AI_SOUND_TARGET;

            if (!self->enemy->client)
            {
                self->enemy = self->enemy->enemy;
                if (!self->enemy->client)
                {
                    self->enemy = nullptr;
                    return false;
                }
            }
        }

        if (self->enemy->client && self->enemy->client->invisible_time > level.time && self->enemy->client->invisibility_fade_time <= level.time)
        {
            self->enemy = nullptr;
            return false;
        }

        if (self->monsterinfo.close_sight_tripped)
            ignore_sight_sound = true;
        else
            self->monsterinfo.close_sight_tripped = true;
    }
    else // heardit
    {
        vec3_t temp;

        if (self->spawnflags.has(SPAWNFLAG_MONSTER_AMBUSH))
        {
            if (!visible(self, client))
                return false;
        }
        else
        {
            if (!gi.inPHS(self->s.origin, client->s.origin, true))
                return false;
        }

        temp = client->s.origin - self->s.origin;

        if (temp.length() > 1000) // too far to hear
            return false;

        // check area portals - if they are different and not connected then we can't hear it
        if (client->areanum != self->areanum)
            if (!gi.AreasConnected(self->areanum, client->areanum))
                return false;

        self->ideal_yaw = vectoyaw(temp);
        // ROGUE
        if (!(self->monsterinfo.aiflags & AI_MANUAL_STEERING))
            // ROGUE
            M_ChangeYaw(self);

        // hunt the sound for a bit; hopefully find the real player
        self->monsterinfo.aiflags |= AI_SOUND_TARGET;
        self->enemy = client;
    }

    //
    // got one
    //
    // ROGUE - if we got an enemy, we need to bail out of hint paths, so take over here
    if (self->monsterinfo.aiflags & AI_HINT_PATH)
        hintpath_stop(self);  // this calls foundtarget for us
    else
        FoundTarget(self);

    // ROGUE
    if (!(self->monsterinfo.aiflags & AI_SOUND_TARGET) && (self->monsterinfo.sight) &&
        // Paril: adjust to prevent monsters getting stuck in sight loops
        !ignore_sight_sound)
        self->monsterinfo.sight(self, self->enemy);

    return true;
}

//=============================================================================

/*
============
FacingIdeal

============
*/
bool FacingIdeal(edict_t *self)
{
    float delta = anglemod(self->s.angles[YAW] - self->ideal_yaw);

    if (self->monsterinfo.aiflags & AI_PATHING)
        return !(delta > 5 && delta < 355);

    return !(delta > 45 && delta < 315);
}

//=============================================================================

// [Paril-KEX] split this out so we can use it for the other bosses
bool M_CheckAttack_Base(edict_t *self, float stand_ground_chance, float melee_chance, float near_chance, float mid_chance, float far_chance, float strafe_scalar)
{
    vec3_t  spot1, spot2;
    float   chance;
    trace_t tr;

    if (self->enemy->flags & FL_NOVISIBLE)
        return false;

    if (self->enemy->health > 0)
    {
        if (self->enemy->client)
        {
            if (self->enemy->client->invisible_time > level.time)
            {
                // can't see us at all after this time
                if (self->enemy->client->invisibility_fade_time <= level.time)
                    return false;
            }
        }

        spot1 = self->s.origin;
        spot1[2] += self->viewheight;
        // see if any entities are in the way of the shot
        if (!self->enemy->client || self->enemy->solid)
        {
            spot2 = self->enemy->s.origin;
            spot2[2] += self->enemy->viewheight;

            tr = gi.traceline(spot1, spot2, self,
                MASK_SOLID | CONTENTS_MONSTER | CONTENTS_PLAYER | CONTENTS_SLIME | CONTENTS_LAVA);
        }
        else
        {
            tr.ent = world;
            tr.fraction = 0;
        }

        // do we have a clear shot?
        bool player_is_clear = !(self->monsterinfo.aiflags & AI_GOOD_GUY) && (tr.ent->svflags & SVF_PLAYER);
        if (!(self->hackflags & HACKFLAG_ATTACK_PLAYER) && tr.ent != self->enemy && !player_is_clear)
        {
            // ROGUE - we want them to go ahead and shoot at info_notnulls if they can.
            if (self->enemy->solid != SOLID_NOT || tr.fraction < 1.0f) // PGM
            {
                // PMM - if we can't see our target, and we're not blocked by a monster, go into blind fire if available
                // Paril - *and* we have at least seen them once
                if (!(tr.ent->svflags & SVF_MONSTER) && !visible(self, self->enemy) && self->monsterinfo.had_visibility)
                {
                    if (self->monsterinfo.blindfire && (self->monsterinfo.blind_fire_delay <= 20_sec))
                    {
                        if (level.time < self->monsterinfo.attack_finished)
                        {
                            // ROGUE
                            return false;
                        }
                        // ROGUE
                        if (level.time < (self->monsterinfo.trail_time + self->monsterinfo.blind_fire_delay))
                        {
                            // wait for our time
                            return false;
                        }
                        else
                        {
                            // make sure we're not going to shoot a monster
                            tr = gi.traceline(spot1, self->monsterinfo.blind_fire_target, self,
                                CONTENTS_MONSTER);
                            if (tr.allsolid || tr.startsolid || ((tr.fraction < 1.0f) && (tr.ent != self->enemy)))
                                return false;

                            self->monsterinfo.attack_state = AS_BLIND;
                            return true;
                        }
                    }
                }
                // pmm
                return false;
            }
        }
    }
    // ROGUE

    float enemy_range = range_to(self, self->enemy);

    // melee attack
    if (enemy_range <= RANGE_MELEE)
    {
        if (self->monsterinfo.melee && self->monsterinfo.melee_debounce_time <= level.time)
            self->monsterinfo.attack_state = AS_MELEE;
        else
            self->monsterinfo.attack_state = AS_MISSILE;
        return true;
    }

    // if we were in melee just before this but we're too far away, get out of melee state now
    if (self->monsterinfo.attack_state == AS_MELEE && self->monsterinfo.melee_debounce_time > level.time)
        self->monsterinfo.attack_state = AS_MISSILE;

    // missile attack
    if (!self->monsterinfo.attack)
    {
        // ROGUE - fix for melee only monsters & strafing
        self->monsterinfo.attack_state = AS_STRAIGHT;
        // ROGUE
        return false;
    }

    if (level.time < self->monsterinfo.attack_finished)
        return false;

    if (self->monsterinfo.aiflags & AI_STAND_GROUND)
    {
        chance = stand_ground_chance;
    }
    else if (enemy_range <= RANGE_MELEE)
    {
        chance = melee_chance;
    }
    else if (enemy_range <= RANGE_NEAR)
    {
        chance = near_chance;
    }
    else if (enemy_range <= RANGE_MID)
    {
        chance = mid_chance;
    }
    else
    {
        chance = far_chance;
    }

    // PGM - go ahead and shoot every time if it's a info_notnull
    if ((!self->enemy->client && self->enemy->solid == SOLID_NOT) || (frandom() < chance))
    {
        self->monsterinfo.attack_state = AS_MISSILE;
        self->monsterinfo.attack_finished = level.time;
        return true;
    }

    // ROGUE -daedalus should strafe more .. this can be done here or in a customized
    // check_attack code for the hover.
    if (self->flags & FL_FLY)
    {
        if (self->monsterinfo.strafe_check_time <= level.time)
        {
            // originally, just 0.3
            float strafe_chance;

            if (!(strcmp(self->classname, "monster_daedalus")))
                strafe_chance = 0.8f;
            else
                strafe_chance = 0.6f;

            // if enemy is tesla, never strafe
            if ((self->enemy) && (self->enemy->classname) && (!strcmp(self->enemy->classname, "tesla_mine")))
                strafe_chance = 0;
            else
                strafe_chance *= strafe_scalar;

            if (strafe_chance)
            {
                monster_attack_state_t new_state = AS_STRAIGHT;

                if (frandom() < strafe_chance)
                    new_state = AS_SLIDING;

                if (new_state != self->monsterinfo.attack_state)
                {
                    self->monsterinfo.strafe_check_time = level.time + random_time(1_sec, 3_sec);
                    self->monsterinfo.attack_state = new_state;
                }
            }
        }
    }
    // do we want the monsters strafing?
    // [Paril-KEX] no, we don't
    // [Paril-KEX] if we're pathing, don't immediately reset us to
    // straight; this allows us to turn to fire and not jerk back and
    // forth.
    else if (!(self->monsterinfo.aiflags & AI_PATHING))
        self->monsterinfo.attack_state = AS_STRAIGHT;
    // ROGUE

    return false;
}

MONSTERINFO_CHECKATTACK(M_CheckAttack) (edict_t *self) -> bool
{
    return M_CheckAttack_Base(self, 0.7f, 0.4f, 0.25f, 0.06f, 0.f, 1.0f);
}

/*
=============
ai_run_melee

Turn and close until within an angle to launch a melee attack
=============
*/
void ai_run_melee(edict_t *self)
{
    self->ideal_yaw = enemy_yaw;
    // ROGUE
    if (!(self->monsterinfo.aiflags & AI_MANUAL_STEERING))
        // ROGUE
        M_ChangeYaw(self);

    if (FacingIdeal(self))
    {
        self->monsterinfo.melee(self);
        self->monsterinfo.attack_state = AS_STRAIGHT;
    }
}

/*
=============
ai_run_missile

Turn in place until within an angle to launch a missile attack
=============
*/
void ai_run_missile(edict_t *self)
{
    self->ideal_yaw = enemy_yaw;
    // ROGUE
    if (!(self->monsterinfo.aiflags & AI_MANUAL_STEERING))
        // ROGUE
        M_ChangeYaw(self);

    if (FacingIdeal(self))
    {
        if (self->monsterinfo.attack)
        {
            self->monsterinfo.attack(self);
            self->monsterinfo.attack_finished = level.time + random_time(1.0_sec, 2.0_sec);
        }

        // ROGUE
        if ((self->monsterinfo.attack_state == AS_MISSILE) || (self->monsterinfo.attack_state == AS_BLIND))
            // ROGUE
            self->monsterinfo.attack_state = AS_STRAIGHT;
    }
};

/*
=============
ai_run_slide

Strafe sideways, but stay at aproximately the same range
=============
*/
// ROGUE
void ai_run_slide(edict_t *self, float distance)
{
    float ofs;
    float angle;

    self->ideal_yaw = enemy_yaw;

    angle = 90;

    if (self->monsterinfo.lefty)
        ofs = angle;
    else
        ofs = -angle;

    if (!(self->monsterinfo.aiflags & AI_MANUAL_STEERING))
        M_ChangeYaw(self);

    // PMM - clamp maximum sideways move for non flyers to make them look less jerky
    if (!(self->flags & FL_FLY))
        distance = min(distance, MAX_SIDESTEP / (gi.frame_time_ms / 10));
    if (M_walkmove(self, self->ideal_yaw + ofs, distance))
        return;
    // PMM - if we're dodging, give up on it and go straight
    if (self->monsterinfo.aiflags & AI_DODGING)
    {
        monster_done_dodge(self);
        // by setting as_straight, caller will know to try straight move
        self->monsterinfo.attack_state = AS_STRAIGHT;
        return;
    }

    self->monsterinfo.lefty = !self->monsterinfo.lefty;
    if (M_walkmove(self, self->ideal_yaw - ofs, distance))
        return;
    // PMM - if we're dodging, give up on it and go straight
    if (self->monsterinfo.aiflags & AI_DODGING)
        monster_done_dodge(self);

    // PMM - the move failed, so signal the caller (ai_run) to try going straight
    self->monsterinfo.attack_state = AS_STRAIGHT;
}
// ROGUE

/*
=============
ai_checkattack

Decides if we're going to attack or do something else
used by ai_run and ai_stand
=============
*/
bool ai_checkattack(edict_t *self, float dist)
{
    vec3_t temp;
    bool   hesDeadJim;
    // ROGUE
    bool retval;
    // ROGUE

    if (self->monsterinfo.aiflags & AI_TEMP_STAND_GROUND)
        self->monsterinfo.aiflags &= ~(AI_STAND_GROUND | AI_TEMP_STAND_GROUND);

    // this causes monsters to run blindly to the combat point w/o firing
    if (self->goalentity)
    {
        if (self->monsterinfo.aiflags & AI_COMBAT_POINT)
        {
            if (self->enemy && range_to(self, self->enemy) > 100.f)
                return false;
        }

        if (self->monsterinfo.aiflags & AI_SOUND_TARGET)
        {
            if ((level.time - self->enemy->teleport_time) > 5_sec)
            {
                if (self->goalentity == self->enemy)
                {
                    if (self->movetarget)
                        self->goalentity = self->movetarget;
                    else
                        self->goalentity = nullptr;
                }
                self->monsterinfo.aiflags &= ~AI_SOUND_TARGET;
            }
            else
            {
                self->enemy->show_hostile = level.time + 1_sec;
                return false;
            }
        }
    }

    enemy_vis = false;

    // see if the enemy is dead
    hesDeadJim = false;
    if ((!self->enemy) || (!self->enemy->inuse))
    {
        hesDeadJim = true;
    } else if ( self->monsterinfo.aiflags & AI_FORGET_ENEMY )
    {
        self->monsterinfo.aiflags &= ~AI_FORGET_ENEMY;
        hesDeadJim = true;
    }
    else if (self->monsterinfo.aiflags & AI_MEDIC)
    {
        if (!(self->enemy->inuse) || (self->enemy->health > 0))
            hesDeadJim = true;
    }
    else
    {
        if (!(self->monsterinfo.aiflags & AI_BRUTAL))
        {
            if (self->enemy->health <= 0)
                hesDeadJim = true;
        }

        // [Paril-KEX] if our enemy was invisible, lose sight now
        if (self->enemy->client && self->enemy->client->invisible_time > level.time && self->enemy->client->invisibility_fade_time <= level.time &&
            (self->monsterinfo.aiflags & AI_PURSUE_NEXT))
        {
            hesDeadJim = true;
        }
    }

    if (hesDeadJim && !(self->hackflags & HACKFLAG_ATTACK_PLAYER))
    {
        bool scripted_actor = Actor_IsMiscActor(self);
        bool scripted_pause_waiting =
            scripted_actor &&
            self->movetarget &&
            self->movetarget->inuse &&
            self->timestamp > level.time;

        // ROGUE
        self->monsterinfo.aiflags &= ~AI_MEDIC;
        // ROGUE
        self->enemy = self->goalentity = nullptr;
        self->monsterinfo.close_sight_tripped = false;

        if (scripted_actor)
            self->monsterinfo.aiflags &= ~(AI_ACTOR_SHOOT_ONCE | AI_ACTOR_TEMP_HOLD | AI_BRUTAL | AI_STAND_GROUND | AI_ACTOR_DEFENSIVE_FIRE);

        if (scripted_pause_waiting)
        {
            self->oldenemy = nullptr;
            self->monsterinfo.last_player_enemy = nullptr;
            if (Actor_ResumeScriptedPath(self))
                return true;
        }

        // FIXME: look all around for other targets
        if (self->oldenemy && self->oldenemy->health > 0 &&
            (!Actor_IsCompanion(self) || !Actor_IsFriendlyEntity(self->oldenemy)))
        {
            self->enemy = self->oldenemy;
            self->oldenemy = nullptr;
            HuntTarget(self);
        }
        // ROGUE - multiple teslas make monsters lose track of the player.
        else if (self->monsterinfo.last_player_enemy && self->monsterinfo.last_player_enemy->health > 0 &&
            (!Actor_IsCompanion(self) || !Actor_IsFriendlyEntity(self->monsterinfo.last_player_enemy)))
        {
            self->enemy = self->monsterinfo.last_player_enemy;
            self->oldenemy = nullptr;
            self->monsterinfo.last_player_enemy = nullptr;
            HuntTarget(self);
        }
        // ROGUE
        else
        {
            // Immediately chain to the next nearby visible hostile instead of dropping out of combat.
            if (Actor_IsCompanion(self) &&
                Actor_FindEnemyTarget(self, (self->monsterinfo.aiflags & AI_ACTOR_PATH_IDLE) ? ACTOR_PLAYER_PROTECT_RANGE : ACTOR_PATH_COMBAT_RANGE))
            {
                return true;
            }

            if (self->movetarget && !(self->monsterinfo.aiflags & AI_STAND_GROUND))
            {
                self->goalentity = self->movetarget;
                self->monsterinfo.walk(self);
            }
            else
            {
                // we need the pausetime otherwise the stand code
                // will just revert to walking with no target and
                // the monsters will wonder around aimlessly trying
                // to hunt the world entity
                self->monsterinfo.pausetime = HOLD_FOREVER;
                self->monsterinfo.stand(self);

                if (self->monsterinfo.aiflags & AI_TEMP_STAND_GROUND)
                    self->monsterinfo.aiflags &= ~(AI_STAND_GROUND | AI_TEMP_STAND_GROUND);
            }
            return true;
        }
    }

    // check knowledge of enemy
    enemy_vis = visible(self, self->enemy);
    if (enemy_vis)
    {
        self->monsterinfo.had_visibility = true;
        self->enemy->show_hostile = level.time + 1_sec; // wake up other monsters
        self->monsterinfo.search_time = level.time + 5_sec;
        self->monsterinfo.last_sighting = self->monsterinfo.saved_goal = self->enemy->s.origin;
        // ROGUE
        if (self->monsterinfo.aiflags & AI_LOST_SIGHT)
        {
            self->monsterinfo.aiflags &= ~AI_LOST_SIGHT;

            if (self->monsterinfo.move_block_change_time < level.time)
                self->monsterinfo.aiflags &= ~AI_TEMP_MELEE_COMBAT;
        }
        self->monsterinfo.trail_time = level.time;
        self->monsterinfo.blind_fire_target = self->monsterinfo.last_sighting + (self->enemy->velocity * -0.1f);
        self->monsterinfo.blind_fire_delay = 0_ms;
        // ROGUE
    }

    enemy_infront = infront(self, self->enemy);
    temp = self->enemy->s.origin - self->s.origin;
    enemy_yaw = vectoyaw(temp);

    // PMM -- reordered so the monster specific checkattack is called before the run_missle/melee/checkvis
    // stuff .. this allows for, among other things, circle strafing and attacking while in ai_run
    retval = false;

    if (self->monsterinfo.checkattack_time <= level.time)
    {
        self->monsterinfo.checkattack_time = level.time + 0.1_sec;
        retval = self->monsterinfo.checkattack(self);
    }

    if (retval || self->monsterinfo.attack_state >= AS_MISSILE)
    {
        // PMM
        if (self->monsterinfo.attack_state == AS_MISSILE)
        {
            ai_run_missile(self);
            return true;
        }
        if (self->monsterinfo.attack_state == AS_MELEE)
        {
            ai_run_melee(self);
            return true;
        }
        // PMM -- added so monsters can shoot blind
        if (self->monsterinfo.attack_state == AS_BLIND)
        {
            ai_run_missile(self);
            return true;
        }
        // pmm

        // if enemy is not currently visible, we will never attack
        if (!enemy_vis)
            return false;
        // PMM
    }

    return retval;
    // PMM
}

/*
=============
ai_run

The monster has an enemy it is trying to kill
=============
*/
void ai_run(edict_t *self, float dist)
{
    vec3_t   v;
    edict_t *tempgoal;
    edict_t *save;
    bool     newEnemy;
    edict_t *marker;
    float    d1, d2;
    trace_t  tr;
    vec3_t   v_forward, v_right;
    float    left, center, right;
    vec3_t   left_target, right_target;
    // ROGUE
    bool     retval;
    bool     alreadyMoved = false;
    bool     gotcha = false;
    edict_t *realEnemy;
    // ROGUE

    // if we're going to a combat point, just proceed
    if (self->monsterinfo.aiflags & AI_COMBAT_POINT)
    {
        ai_checkattack(self, dist);
        M_MoveToGoal(self, dist);

        if (self->movetarget)
        {
            // nb: this is done from the centroid and not viewheight on purpose;
            trace_t tr = gi.trace((self->absmax + self->absmin) * 0.5f, { -2.f, -2.f, -2.f }, { 2.f, 2.f, 2.f }, self->movetarget->s.origin, self, CONTENTS_SOLID);

            // [Paril-KEX] special case: if we're stand ground & knocked way too far away
            // from our path_corner, or we can't see it any more, assume all
            // is lost.
            if ((self->monsterinfo.aiflags & AI_REACHED_HOLD_COMBAT) && (((closest_point_to_box(self->movetarget->s.origin, self->absmin, self->absmax) - self->movetarget->s.origin).length() > 160.f)
                || (tr.fraction < 1.0f && tr.plane.normal.z <= 0.7f))) // if we hit a climbable, ignore this result
            {
                self->monsterinfo.aiflags &= ~AI_COMBAT_POINT;
                self->movetarget = nullptr;
                self->target = nullptr;
                self->goalentity = self->enemy;
            }
            else
                return;
        }
        else
            return;
    }

    // PMM
    if ((self->monsterinfo.aiflags & AI_DUCKED) && self->monsterinfo.unduck)
		self->monsterinfo.unduck(self);

    //==========
    // PGM
    // if we're currently looking for a hint path
    if (self->monsterinfo.aiflags & AI_HINT_PATH)
    {
        // determine direction to our destination hintpath.
        M_MoveToGoal(self, dist);
        if (!self->inuse)
            return;

        // first off, make sure we're looking for the player, not a noise he made
        if (self->enemy)
        {
            if (self->enemy->inuse)
            {
                if (strcmp(self->enemy->classname, "player_noise") != 0)
                    realEnemy = self->enemy;
                else if (self->enemy->owner)
                    realEnemy = self->enemy->owner;
                else // uh oh, can't figure out enemy, bail
                {
                    self->enemy = nullptr;
                    hintpath_stop(self);
                    return;
                }
            }
            else
            {
                self->enemy = nullptr;
                hintpath_stop(self);
                return;
            }
        }
        else
        {
            hintpath_stop(self);
            return;
        }

        if (coop->integer)
        {
            // if we're in coop, check my real enemy first .. if I SEE him, set gotcha to true
            if (self->enemy && visible(self, realEnemy))
                gotcha = true;
            else // otherwise, let FindTarget bump us out of hint paths, if appropriate
                FindTarget(self);
        }
        else
        {
            if (self->enemy && visible(self, realEnemy))
                gotcha = true;
        }

        // if we see the player, stop following hintpaths.
        if (gotcha)
            // disconnect from hintpaths and start looking normally for players.
            hintpath_stop(self);

        return;
    }
    // PGM
    //==========

    if (Actor_IsCompanion(self))
    {
        if (Actor_SanitizeEnemy(self) && !self->enemy)
        {
            Actor_FindFollowTarget(self);
            return;
        }

        if (!self->enemy && (self->monsterinfo.aiflags & (AI_ACTOR_PATH_IDLE | AI_ACTOR_FOLLOW)))
        {
            Actor_RunFollow(self, dist);
            return;
        }

        edict_t *escort = Actor_SelectEscortTarget(self);
        if (Actor_ShouldWithdraw(self, escort, self->enemy))
        {
            if (escort)
                self->target_ent = escort;

            self->monsterinfo.aiflags &= ~AI_ACTOR_DEFENSIVE_FIRE;
            self->enemy = nullptr;
            self->goalentity = self->movetarget;
            Actor_FindFollowTarget(self);
            return;
        }

        if ((self->monsterinfo.aiflags & AI_ACTOR_PATH_IDLE) &&
            (self->monsterinfo.aiflags & AI_ACTOR_DEFENSIVE_FIRE) &&
            self->enemy)
        {
            Actor_RunDefensiveFollow(self, dist);
            return;
        }

        if (self->enemy &&
            !(self->monsterinfo.aiflags & (AI_ACTOR_SHOOT_ONCE | AI_STAND_GROUND | AI_COMBAT_POINT | AI_SOUND_TARGET)))
        {
            if (Actor_RunCombatTactics(self, dist, escort))
                return;
        }
    }

    if (self->monsterinfo.aiflags & AI_SOUND_TARGET)
    {
        // PMM - paranoia checking
        if (self->enemy)
            v = self->s.origin - self->enemy->s.origin;

        bool touching_noise = SV_CloseEnough(self, self->enemy, dist * (gi.tick_rate / 10));

        if ((!self->enemy) || (touching_noise && FacingIdeal(self)))
        // pmm
        {
            self->monsterinfo.aiflags |= (AI_STAND_GROUND | AI_TEMP_STAND_GROUND);
            self->s.angles[YAW] = self->ideal_yaw;
            self->monsterinfo.stand(self);
            self->monsterinfo.close_sight_tripped = false;
            return;
        }

        // if we're close to the goal, just turn
        if (touching_noise)
            M_ChangeYaw(self);
        else
            M_MoveToGoal(self, dist);

        // ROGUE - prevent double moves for sound_targets
        alreadyMoved = true;

        if (!self->inuse)
            return; // PGM - g_touchtrigger free problem
        // ROGUE

        if (!FindTarget(self))
            return;
    }

    // PMM -- moved ai_checkattack up here so the monsters can attack while strafing or charging

    // PMM -- if we're dodging, make sure to keep the attack_state AS_SLIDING
    retval = ai_checkattack(self, dist);

    // PMM - don't strafe if we can't see our enemy
    if ((!enemy_vis) && (self->monsterinfo.attack_state == AS_SLIDING))
        self->monsterinfo.attack_state = AS_STRAIGHT;
    // unless we're dodging (dodging out of view looks smart)
    if (self->monsterinfo.aiflags & AI_DODGING)
        self->monsterinfo.attack_state = AS_SLIDING;
    // pmm

    if (self->monsterinfo.attack_state == AS_SLIDING)
    {
        // PMM - protect against double moves
        if (!alreadyMoved)
            ai_run_slide(self, dist);
        // PMM
        // we're using attack_state as the return value out of ai_run_slide to indicate whether or not the
        // move succeeded.  If the move succeeded, and we're still sliding, we're done in here (since we've
        // had our chance to shoot in ai_checkattack, and have moved).
        // if the move failed, our state is as_straight, and it will be taken care of below
        if ((!retval) && (self->monsterinfo.attack_state == AS_SLIDING))
            return;
    }
    else if (self->monsterinfo.aiflags & AI_CHARGING)
    {
        self->ideal_yaw = enemy_yaw;
        if (!(self->monsterinfo.aiflags & AI_MANUAL_STEERING))
            M_ChangeYaw(self);
    }
    if (retval)
    {
        // PMM - is this useful?  Monsters attacking usually call the ai_charge routine..
        // the only monster this affects should be the soldier
        if ((dist || (self->monsterinfo.aiflags & AI_ALTERNATE_FLY)) && (!alreadyMoved) && (self->monsterinfo.attack_state == AS_STRAIGHT) &&
            (!(self->monsterinfo.aiflags & AI_STAND_GROUND)))
        {
            M_MoveToGoal(self, dist);
        }
        if ((self->enemy) && (self->enemy->inuse) && (enemy_vis))
        {
            if (self->monsterinfo.aiflags & AI_LOST_SIGHT)
            {
                self->monsterinfo.aiflags &= ~AI_LOST_SIGHT;

                if (self->monsterinfo.move_block_change_time < level.time)
                    self->monsterinfo.aiflags &= ~AI_TEMP_MELEE_COMBAT;
            }
            self->monsterinfo.last_sighting = self->monsterinfo.saved_goal = self->enemy->s.origin;
            self->monsterinfo.trail_time = level.time;
            // PMM
            self->monsterinfo.blind_fire_target = self->monsterinfo.last_sighting + (self->enemy->velocity * -0.1f);
            self->monsterinfo.blind_fire_delay = 0_ms;
            // pmm
        }
        return;
    }
    // PMM

    // PGM - added a little paranoia checking here... 9/22/98
    if ((self->enemy) && (self->enemy->inuse) && (enemy_vis))
    {
        // PMM - check for alreadyMoved
        if (!alreadyMoved)
            M_MoveToGoal(self, dist);
        if (!self->inuse)
            return; // PGM - g_touchtrigger free problem
        
        if (self->monsterinfo.aiflags & AI_LOST_SIGHT)
        {
            self->monsterinfo.aiflags &= ~AI_LOST_SIGHT;

            if (self->monsterinfo.move_block_change_time < level.time)
                self->monsterinfo.aiflags &= ~AI_TEMP_MELEE_COMBAT;
        }
        self->monsterinfo.last_sighting = self->monsterinfo.saved_goal = self->enemy->s.origin;
        self->monsterinfo.trail_time = level.time;
        // PMM
        self->monsterinfo.blind_fire_target = self->monsterinfo.last_sighting + (self->enemy->velocity * -0.1f);
        self->monsterinfo.blind_fire_delay = 0_ms;
        // pmm

        // [Paril-KEX] if our enemy is literally right next to us, give
        // us more rotational speed so we don't get circled
        if (range_to(self, self->enemy) <= RANGE_MELEE * 2.5f)
            M_ChangeYaw(self);

        return;
    }

    //=======
    // PGM
    // if we've been looking (unsuccessfully) for the player for 10 seconds
    // PMM - reduced to 5, makes them much nastier
    if ((self->monsterinfo.trail_time + 5_sec) <= level.time)
    {
        // and we haven't checked for valid hint paths in the last 10 seconds
        if ((self->monsterinfo.last_hint_time + 10_sec) <= level.time)
        {
            // check for hint_paths.
            self->monsterinfo.last_hint_time = level.time;
            if (monsterlost_checkhint(self))
                return;
        }
    }
    // PGM
    //=======

    // PMM - moved down here to allow monsters to get on hint paths
    // coop will change to another enemy if visible
    if (coop->integer)
        FindTarget(self);
    // pmm

    if ((self->monsterinfo.search_time) && (level.time > (self->monsterinfo.search_time + 20_sec)))
    {
        // PMM - double move protection
        if (!alreadyMoved)
            M_MoveToGoal(self, dist);
        self->monsterinfo.search_time = 0_ms;
        return;
    }

    save = self->goalentity;
    tempgoal = G_Spawn();
    self->goalentity = tempgoal;

    newEnemy = false;

    if (!(self->monsterinfo.aiflags & AI_LOST_SIGHT))
    {
        // just lost sight of the player, decide where to go first
        self->monsterinfo.aiflags |= (AI_LOST_SIGHT | AI_PURSUIT_LAST_SEEN);
        self->monsterinfo.aiflags &= ~(AI_PURSUE_NEXT | AI_PURSUE_TEMP);
        newEnemy = true;
        
        // immediately try paths
		self->monsterinfo.path_blocked_counter = 0_ms;
		self->monsterinfo.path_wait_time = 0_ms;
    }

    if (self->monsterinfo.aiflags & AI_PURSUE_NEXT)
    {
        self->monsterinfo.aiflags &= ~AI_PURSUE_NEXT;

        // give ourself more time since we got this far
        self->monsterinfo.search_time = level.time + 5_sec;

        if (self->monsterinfo.aiflags & AI_PURSUE_TEMP)
        {
            self->monsterinfo.aiflags &= ~AI_PURSUE_TEMP;
            marker = nullptr;
            self->monsterinfo.last_sighting = self->monsterinfo.saved_goal;
            newEnemy = true;
        }
        else if (self->monsterinfo.aiflags & AI_PURSUIT_LAST_SEEN)
        {
            self->monsterinfo.aiflags &= ~AI_PURSUIT_LAST_SEEN;
            marker = PlayerTrail_Pick(self, false);
        }
        else
        {
            marker = PlayerTrail_Pick(self, true);
        }

        if (marker)
        {
            self->monsterinfo.last_sighting = marker->s.origin;
            self->monsterinfo.trail_time = marker->timestamp;
            self->s.angles[YAW] = self->ideal_yaw = marker->s.angles[YAW];

            newEnemy = true;
        }
    }

    if (!(self->monsterinfo.aiflags & AI_PATHING) &&
        boxes_intersect(self->monsterinfo.last_sighting, self->monsterinfo.last_sighting, self->s.origin + self->mins, self->s.origin + self->maxs))
    {
        self->monsterinfo.aiflags |= AI_PURSUE_NEXT;
        dist = min(dist, (self->s.origin - self->monsterinfo.last_sighting).length());
        // [Paril-KEX] this helps them navigate corners when two next pursuits
        // are really close together
        self->monsterinfo.random_change_time = level.time + 10_hz;
    }

    self->goalentity->s.origin = self->monsterinfo.last_sighting;

    if (newEnemy)
    {
        tr =
            gi.trace(self->s.origin, self->mins, self->maxs, self->monsterinfo.last_sighting, self, MASK_PLAYERSOLID);
        if (tr.fraction < 1)
        {
            v = self->goalentity->s.origin - self->s.origin;
            d1 = v.length();
            center = tr.fraction;
            d2 = d1 * ((center + 1) / 2);
            float backup_yaw = self->s.angles.y;
            self->s.angles[YAW] = self->ideal_yaw = vectoyaw(v);
            AngleVectors(self->s.angles, v_forward, v_right, nullptr);

            v = { d2, -16, 0 };
            left_target = G_ProjectSource(self->s.origin, v, v_forward, v_right);
            tr = gi.trace(self->s.origin, self->mins, self->maxs, left_target, self, MASK_PLAYERSOLID);
            left = tr.fraction;

            v = { d2, 16, 0 };
            right_target = G_ProjectSource(self->s.origin, v, v_forward, v_right);
            tr = gi.trace(self->s.origin, self->mins, self->maxs, right_target, self, MASK_PLAYERSOLID);
            right = tr.fraction;

            center = (d1 * center) / d2;
            if (left >= center && left > right)
            {
                if (left < 1)
                {
                    v = { d2 * left * 0.5f, -16, 0 };
                    left_target = G_ProjectSource(self->s.origin, v, v_forward, v_right);
                }
                self->monsterinfo.saved_goal = self->monsterinfo.last_sighting;
                self->monsterinfo.aiflags |= AI_PURSUE_TEMP;
                self->goalentity->s.origin = left_target;
                self->monsterinfo.last_sighting = left_target;
                v = self->goalentity->s.origin - self->s.origin;
                self->ideal_yaw = vectoyaw(v);
            }
            else if (right >= center && right > left)
            {
                if (right < 1)
                {
                    v = { d2 * right * 0.5f, 16, 0 };
                    right_target = G_ProjectSource(self->s.origin, v, v_forward, v_right);
                }
                self->monsterinfo.saved_goal = self->monsterinfo.last_sighting;
                self->monsterinfo.aiflags |= AI_PURSUE_TEMP;
                self->goalentity->s.origin = right_target;
                self->monsterinfo.last_sighting = right_target;
                v = self->goalentity->s.origin - self->s.origin;
                self->ideal_yaw = vectoyaw(v);
            }
            self->s.angles[YAW] = backup_yaw;
        }
    }

    if (Actor_IsCompanion(self) && self->enemy && self->enemy->inuse)
    {
        if (Actor_TryStartLadder(self, self->enemy, dist))
        {
            G_FreeEdict(tempgoal);
            self->goalentity = save;
            return;
        }

        vec3_t ladder_entry;
        if (Actor_FindNearbyLadderEntry(self, self->enemy->s.origin, ladder_entry))
        {
            tempgoal->s.origin = ladder_entry;
            self->ideal_yaw = vectoyaw(ladder_entry - self->s.origin);
        }
    }

    M_MoveToGoal(self, dist);

    G_FreeEdict(tempgoal);

    if (!self->inuse)
        return; // PGM - g_touchtrigger free problem

    if (self)
    {
        self->goalentity = save;
        if (Actor_IsCompanion(self) && !Actor_IsOnLadder(self))
            Actor_UpdateProgressAndRecover(self, self->enemy);
    }
}
