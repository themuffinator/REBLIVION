import re
from pathlib import Path
import unittest


REPO_ROOT = Path(__file__).resolve().parent.parent
SRC = REPO_ROOT / "src"
BOT_ITEMS_PATH = REPO_ROOT / "pack" / "bots" / "items.txt"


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


def extract_item_block(items_src: str, classname: str) -> str:
	marker = f'/* classname */ "{classname}",'
	start = items_src.index(marker)
	end = items_src.index("\n\t}", start)
	return items_src[start:end]


def parse_bot_items(text: str) -> dict[str, dict[str, str]]:
	items: dict[str, dict[str, str]] = {}
	for block in re.findall(r"\{[^{}]*\}", text):
		props: dict[str, str] = {}
		for raw_line in block.splitlines():
			line = raw_line.split("//", 1)[0].strip()
			if not line or line in ("{", "}"):
				continue
			parts = line.split(None, 1)
			if len(parts) == 2:
				props[parts[0]] = parts[1].strip().strip('"')
		if "name" in props:
			items[props["name"]] = props
	return items


class UniqueWeaponsTier4RegressionTest(unittest.TestCase):
	def test_rtdu_empty_lockout_infinite_ammo_damage_mult_pitch_clearance_and_refill(self) -> None:
		rtdu_src = (SRC / "g_rtdu.cpp").read_text(encoding="utf-8")
		cmds_src = (SRC / "g_cmds.cpp").read_text(encoding="utf-8")
		hud_src = (SRC / "p_hud.cpp").read_text(encoding="utf-8")
		items_src = (SRC / "g_items.cpp").read_text(encoding="utf-8")

		attack = extract_function_block(rtdu_src, "RTDU_TurretAttack")
		self.assertIn("G_CheckInfiniteAmmo(self->item)", attack)
		self.assertIn("G_ProjectSource2(self->s.origin, rtdu_muzzle_offsets[offset_index], forward, right, up);", attack)
		self.assertIn("RTDU_ATTACK_DAMAGE * P_DamageModifier(owner)", attack)
		self.assertIn("if (!infinite_ammo && self->count <= 0)", attack)
		self.assertIn("RTDU_RemoveTurret(self, owner, owner, 0, self->s.origin, MOD_UNKNOWN);", attack)

		spawn = extract_function_block(rtdu_src, "RTDU_SpawnTurret")
		self.assertIn("G_FixStuckObject(turret, turret->s.origin);", spawn)

		pickup = extract_function_block(rtdu_src, "Pickup_RTDU")
		self.assertIn("inventory[index] >= RTDU_PICKUP_COUNT", pickup)
		self.assertIn("other->client->rtdu_turret->count = RTDU_AMMO;", pickup)

		self.assertNotIn("Drop_RTDU", rtdu_src)
		self.assertNotIn("Drop_RTDU", items_src)

		use_fn = extract_function_block(cmds_src, "Cmd_Use_f")
		self.assertIn("index == IT_ITEM_RTDU && ent->client->rtdu_turret && ent->client->rtdu_turret->inuse", use_fn)
		self.assertIn("&& !active_rtdu", use_fn)

		set_stats = extract_function_block(hud_src, "G_SetStats")
		rtdu_case = set_stats.split("case IT_ITEM_RTDU:", 1)[1].split("break;", 1)[0]
		self.assertLess(rtdu_case.index("remote_view_active"), rtdu_case.index("!ent->client->pers.inventory[powerup->id]"))

	def test_ammo_pistolplasma_not_droppable_and_drop_ammo_guards_all_weapon_ammo(self) -> None:
		items_src = (SRC / "g_items.cpp").read_text(encoding="utf-8")

		pistol_ammo = extract_item_block(items_src, "ammo_pistolplasma")
		self.assertIn("/* drop */ nullptr,", pistol_ammo)

		drop_ammo = extract_function_block(items_src, "Drop_Ammo")
		self.assertIn("(item->id == IT_AMMO_GRENADES || (item->flags & IF_WEAPON))", drop_ammo)

	def test_client_disconnect_cleans_up_rtdu_and_oblivion_deployables(self) -> None:
		client_src = (SRC / "p_client.cpp").read_text(encoding="utf-8")
		rtdu_src = (SRC / "g_rtdu.cpp").read_text(encoding="utf-8")
		weapon_src = (SRC / "g_weapon.cpp").read_text(encoding="utf-8")

		disconnect = extract_function_block(client_src, "ClientDisconnect")
		self.assertIn("RTDU_CleanupOwner(ent);", disconnect)
		self.assertIn("G_CleanupClientDeployables(ent);", disconnect)

		rtdu_cleanup = extract_function_block(rtdu_src, "RTDU_CleanupOwner")
		self.assertIn("RTDU_EndRemoteView(turret);", rtdu_cleanup)
		self.assertIn("G_FreeEdict(turret);", rtdu_cleanup)

		weap_cleanup = extract_function_block(weapon_src, "G_CleanupClientDeployables")
		self.assertIn("proximity_mine_free_lasers(ent);", weap_cleanup)
		self.assertIn('"detpack"', weap_cleanup)
		self.assertIn('"dod"', weap_cleanup)

	def test_dm_mutators_filter_rtdu_and_bot_items_flags_synced(self) -> None:
		items_src = (SRC / "g_items.cpp").read_text(encoding="utf-8")
		spawn_item = extract_function_block(items_src, "SpawnItem")
		instagib_branch = spawn_item.split("if (g_instagib->value)", 1)[1].split("if (g_no_armor->integer)", 1)[0]
		no_items_branch = spawn_item.split("if (g_no_items->integer)", 1)[1].split("if (g_no_health->integer)", 1)[0]

		self.assertIn("item->pickup == Pickup_RTDU", instagib_branch)
		self.assertIn("item->pickup == Pickup_RTDU", no_items_branch)

		bot_items = parse_bot_items(BOT_ITEMS_PATH.read_text(encoding="utf-8"))
		self.assertIn("weapon", bot_items["ammo_mines"]["flags"])
		self.assertIn("ammo", bot_items["ammo_mines"]["flags"])
		self.assertIn("ignore_limits", bot_items["ammo_rifleplasma"]["flags"])

	def test_dod_nonsolid_hook_guard_detpack_stick_and_mine_tiebreaker(self) -> None:
		weapon_src = (SRC / "g_weapon.cpp").read_text(encoding="utf-8")

		det_limit = extract_function_block(weapon_src, "detpack_enforce_limit")
		self.assertIn("charge->owner == world", det_limit)

		self.assertIn("THINK(detpack_stick_think) (edict_t *self) -> void", weapon_src)
		det_touch = extract_function_block(weapon_src, "TOUCH(detpack_touch)")
		self.assertIn("self->think = detpack_stick_think;", det_touch)

		dod_fire = extract_function_block(weapon_src, "fire_dod")
		self.assertIn("dod->solid = SOLID_NOT;", dod_fire)
		self.assertIn("!self->client->remote_view_active && !self->client->remote_view_cmd_hook", dod_fire)

		dod_pulse = extract_function_block(weapon_src, "THINK(dod_pulse_think)")
		self.assertIn("if (self->owner && !self->owner->inuse)", dod_pulse)

		mine_limit = extract_function_block(weapon_src, "mine_enforce_limit")
		self.assertIn("ent != mine && (oldest == mine || ent->timestamp < oldest->timestamp)", mine_limit)

		mine_touch = extract_function_block(weapon_src, "TOUCH(proximity_mine_touch)")
		self.assertIn("CHAN_AUTO", mine_touch)
		self.assertNotIn("CHAN_VOICE", mine_touch)

	def test_oblivion_self_kill_obituaries_and_hellfury_dropped_ammo(self) -> None:
		client_src = (SRC / "p_client.cpp").read_text(encoding="utf-8")
		pweapon_src = (SRC / "p_weapon.cpp").read_text(encoding="utf-8")

		obit = extract_function_block(client_src, "ClientObituary")
		self_branch = obit.split("if (attacker == self)", 1)[1].split("// send generic/self", 1)[0]
		self.assertIn("case MOD_OBLITERATOR:", self_branch)
		self.assertIn("case MOD_DETPACK:", self_branch)
		self.assertIn("case MOD_REMOTE_CANNON:", self_branch)

		pickup = extract_function_block(pweapon_src, "Pickup_Weapon")
		self.assertIn('!Q_strcasecmp(ent->classname, "weapon_hellfury") && !(ent->spawnflags & SPAWNFLAG_ITEM_DROPPED_PLAYER)', pickup)

	def test_rtdu_remote_view_aiming_uses_normal_pmtype_and_delta_angles(self) -> None:
		cam_src = (SRC / "g_camera.cpp").read_text(encoding="utf-8")
		rtdu_src = (SRC / "g_rtdu.cpp").read_text(encoding="utf-8")
		client_src = (SRC / "p_client.cpp").read_text(encoding="utf-8")

		apply_state = extract_function_block(cam_src, "RemoteView_ApplyClientState")
		self.assertIn("ent->client->rtdu_turret && ent->client->rtdu_turret == viewent", apply_state)
		self.assertIn("(is_rtdu && !ent->client->menu) ? PM_NORMAL : PM_FREEZE;", apply_state)
		self.assertIn("PMF_NO_POSITIONAL_PREDICTION | PMF_NO_ANGULAR_PREDICTION;", apply_state)

		rv_end = extract_function_block(cam_src, "RemoteView_End")
		self.assertIn("ent->client->ps.pmove.pm_flags &= ~(PMF_NO_POSITIONAL_PREDICTION | PMF_NO_ANGULAR_PREDICTION);", rv_end)

		rcmd = extract_function_block(rtdu_src, "REMOTE_VIEW_CMD(RTDU_RemoteViewCmd)")
		self.assertIn("ent->client->resp.cmd_angles = ucmd->angles;", rcmd)
		self.assertIn("ucmd->angles[PITCH] + ent->client->ps.pmove.delta_angles[PITCH]", rcmd)
		self.assertIn("ucmd->angles[YAW] + ent->client->ps.pmove.delta_angles[YAW]", rcmd)
		self.assertIn("gi.linkentity(turret);", rcmd)

		client_think = extract_function_block(client_src, "ClientThink")
		self.assertIn("if (!ent->client->menu && !ent->client->remote_view_active)", client_think)
		self.assertIn("else if (!ent->client->menu && !ent->client->remote_view_active)", client_think)


if __name__ == "__main__":
	unittest.main()
