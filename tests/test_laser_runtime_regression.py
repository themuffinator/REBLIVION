from pathlib import Path
import unittest


REPO_ROOT = Path(__file__).resolve().parent.parent
SRC = REPO_ROOT / "src"
TARGET_SOURCE = SRC / "g_target.cpp"
WEAPON_SOURCE = SRC / "g_weapon.cpp"
CLIENT_SOURCE = SRC / "p_client.cpp"
LOCAL_HEADER = SRC / "g_local.h"
XATRIX_TARGET_SOURCE = SRC / "xatrix" / "g_xatrix_target.cpp"
XATRIX_MONSTER_SOURCE = SRC / "xatrix" / "g_xatrix_monster.cpp"
FGD_FILES = (
	REPO_ROOT / "editor" / "trenchbroom" / "games" / "REBLIVION" / "Quake2.fgd",
	REPO_ROOT / "editor" / "netradiant-custom" / "gamepacks" / "reblivion.game" / "baseq2" / "Quake2.fgd",
	REPO_ROOT / "editor" / "viberadiant" / "gamepacks" / "reblivion.game" / "baseq2" / "Quake2.fgd",
)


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


class LaserRuntimeRegressionTest(unittest.TestCase):
	@classmethod
	def setUpClass(cls) -> None:
		cls.target_src = TARGET_SOURCE.read_text(encoding="utf-8")
		cls.weapon_src = WEAPON_SOURCE.read_text(encoding="utf-8")
		cls.client_src = CLIENT_SOURCE.read_text(encoding="utf-8")
		cls.header_src = LOCAL_HEADER.read_text(encoding="utf-8")
		cls.xatrix_target_src = XATRIX_TARGET_SOURCE.read_text(encoding="utf-8")
		cls.xatrix_monster_src = XATRIX_MONSTER_SOURCE.read_text(encoding="utf-8")

	def test_target_laser_accepts_use_before_deferred_start(self) -> None:
		spawn = extract_function_block(self.target_src, "void SP_target_laser(")
		self.assertIn("self->use = target_laser_use;", spawn)
		self.assertIn("self->think = target_laser_start;", spawn)

		use = extract_function_block(self.target_src, "USE(target_laser_use)")
		self.assertIn("if (self->think == target_laser_start)", use)
		self.assertIn("self->spawnflags &= ~SPAWNFLAG_LASER_ON;", use)
		self.assertIn("self->spawnflags |= SPAWNFLAG_LASER_ON;", use)

	def test_target_laser_think_and_pierce_guard_freed_entities_and_mask(self) -> None:
		pierce = extract_function_block(self.target_src, "struct laser_pierce_t")
		self.assertIn("edict_t *attacker = (self->activator && self->activator->inuse) ? self->activator : self;", pierce)
		self.assertIn("if (!self->inuse)\n\t\t\t\treturn false;", pierce)
		self.assertIn("if (!tr.ent->inuse)\n\t\t\t\treturn true;", pierce)

		think = extract_function_block(self.target_src, "THINK(target_laser_think)")
		self.assertIn("self->owner = nullptr;", think)
		self.assertNotIn("self->owner = world;", think)
		self.assertIn("if (self->enemy && !self->enemy->inuse)\n\t\tself->enemy = nullptr;", think)
		self.assertIn("constexpr contents_t mask = CONTENTS_SOLID | CONTENTS_MONSTER | CONTENTS_PLAYER | CONTENTS_DEADMONSTER;", think)
		self.assertNotIn("MASK_SHOT", think)
		self.assertIn("if (!self->inuse || !self->spawnflags.has(SPAWNFLAG_LASER_ON))\n\t\treturn;", think)

	def test_target_laser_thin_spawnflag_and_fgds_match_runtime(self) -> None:
		self.assertIn("constexpr spawnflags_t SPAWNFLAG_LASER_THIN = 0x0080_spawnflag;", self.header_src)
		self.assertIn("void target_laser_start(edict_t *self);", self.header_src)

		start = extract_function_block(self.target_src, "THINK(target_laser_start)")
		self.assertIn("SPAWNFLAG_LASER_THIN", start)
		self.assertIn("self->s.frame = 2;", start)
		self.assertIn("START_ON RED GREEN BLUE YELLOW ORANGE FAT THIN", self.target_src)

		for fgd_path in FGD_FILES:
			text = fgd_path.read_text(encoding="utf-8")
			self.assertNotIn('128 : "Stop on windows" : 0', text, str(fgd_path))
			self.assertIn('128 : "Thin" : 0', text, str(fgd_path))

	def test_proximity_mine_lasers_preserve_orthogonal_angles_on_spawn(self) -> None:
		mine_start = extract_function_block(self.weapon_src, "THINK(proximity_mine_laser_start)")
		self.assertIn("self->solid = SOLID_NOT;", mine_start)
		self.assertIn("self->groundentity = nullptr;", mine_start)

		mine_think = extract_function_block(self.weapon_src, "THINK(proximity_mine_laser_think)")
		self.assertIn("self->groundentity = nullptr;", mine_think)
		self.assertIn("self->movetype = MOVETYPE_NONE;", mine_think)
		self.assertIn("self->s.angles[YAW] = anglemod(self->s.angles[YAW] + (self->avelocity[YAW] * 0.1f));", mine_think)
		self.assertIn("vec3_t source_angles = self->s.angles;", mine_think)
		self.assertIn("SPAWNFLAG_LASER_THIN", mine_think)
		self.assertIn("source_angles = vectoangles(child->movedir);", mine_think)
		self.assertIn("target_laser_start(child);\n\t\t\t\tchild->s.angles = source_angles;", mine_think)
		self.assertIn("if (!beam->inuse)\n\t\t\t\t\tbreak;", mine_think)

		mine_free = extract_function_block(self.weapon_src, "static void proximity_mine_free_lasers(")
		self.assertIn("if (beam->inuse)\n\t\t\tG_FreeEdict(beam);", mine_free)

	def test_xatrix_laser_helpers_guard_freed_entities(self) -> None:
		mal = extract_function_block(self.xatrix_target_src, "THINK(mal_laser_think)")
		self.assertIn("if (!self->inuse || !self->spawnflags.has(SPAWNFLAG_LASER_ON))\n\t\treturn;", mal)

		dabeam_pierce = extract_function_block(self.xatrix_monster_src, "struct dabeam_pierce_t")
		self.assertIn("if (!self->inuse)\n\t\t\t\t\treturn false;", dabeam_pierce)
		self.assertIn("if (!tr.ent->inuse)\n\t\t\t\t\treturn true;", dabeam_pierce)

		dabeam = extract_function_block(self.xatrix_monster_src, "void dabeam_update(")
		self.assertIn("if (!self->inuse)\n\t\treturn;", dabeam)

	def test_target_laser_and_mine_laser_obituaries(self) -> None:
		obituary = extract_function_block(self.client_src, "void ClientObituary(")
		self.assertIn("case MOD_TARGET_LASER:\n\t\tif (!attacker || !attacker->client)\n\t\t\tbase = \"$g_mod_generic_laser\";", obituary)
		self.assertIn("if (inflictor && inflictor->classname && !strcmp(inflictor->classname, \"mine laser\"))\n\t\t\t\tbase = \"{} has a short memory.\\n\";\n\t\t\telse\n\t\t\t\tbase = \"$g_mod_generic_laser\";", obituary)
		self.assertIn("base = \"{} found that mine {} had misplaced.\\n\";", obituary)


if __name__ == "__main__":
	unittest.main()
