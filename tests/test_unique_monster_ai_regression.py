import re
from pathlib import Path
import unittest


REPO_ROOT = Path(__file__).resolve().parent.parent
SRC = REPO_ROOT / "src"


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


class UniqueMonsterAIRegressionTest(unittest.TestCase):
	def test_spider_checkattack_traces_players_and_pain_debounces(self) -> None:
		spider_src = (SRC / "m_spider.cpp").read_text(encoding="utf-8")

		check = extract_function_block(spider_src, "MONSTERINFO_CHECKATTACK(spider_checkattack)")
		self.assertIn("CONTENTS_PLAYER", check)
		self.assertIn("FL_NOVISIBLE", check)
		self.assertIn("invisibility_fade_time", check)
		self.assertNotIn("FL_FLY", check)

		pain = extract_function_block(spider_src, "PAIN(spider_pain)")
		self.assertIn("if (level.time < self->pain_debounce_time)", pain)
		self.assertIn("if (!M_ShouldReactToPain(self, mod))", pain)
		self.assertNotIn("skill->value == 3", pain)

	def test_cyborg_checkattack_uses_los_cooldown_and_full_elevation_and_valid_audio(self) -> None:
		cyborg_src = (SRC / "m_cyborg.cpp").read_text(encoding="utf-8")

		check = extract_function_block(cyborg_src, "MONSTERINFO_CHECKATTACK(cyborg_checkattack)")
		self.assertIn("gi.traceline(", check)
		self.assertIn("CONTENTS_PLAYER", check)
		self.assertIn("FL_NOVISIBLE", check)

		check_range = extract_function_block(cyborg_src, "cyborg_check_range")
		self.assertIn("attack_finished", check_range)
		self.assertIn("RANGE_MID", check_range)
		self.assertNotIn("absmin[2]", check_range)
		self.assertNotIn("absmax[2]", check_range)

		footstep = extract_function_block(cyborg_src, "cyborg_footstep")
		self.assertIn("CHAN_BODY", footstep)
		self.assertNotIn("CHAN_VOICE", footstep)

		spawn = extract_function_block(cyborg_src, "SP_monster_cyborg")
		self.assertNotIn('"cyborg/', spawn)
		self.assertIn('"mutant/mutsght1.wav"', spawn)
		self.assertIn('"deatom/dfire.wav"', spawn)
		self.assertIn('"models/objects/deatom/tris.md2"', spawn)

	def test_badass_activation_state_machine_and_death_audio(self) -> None:
		badass_src = (SRC / "m_badass.cpp").read_text(encoding="utf-8")

		run = extract_function_block(badass_src, "MONSTERINFO_RUN(badass_run)")
		self.assertIn("&badass_move_idle_closed", run)
		self.assertIn("&badass_move_activate", run)
		self.assertIn("AI_STAND_GROUND", run)

		sight = extract_function_block(badass_src, "MONSTERINFO_SIGHT(badass_sight)")
		self.assertIn("active_move != &badass_move_activate", sight)

		stand = extract_function_block(badass_src, "MONSTERINFO_STAND(badass_stand)")
		self.assertIn("&badass_move_activate", stand)

		pain = extract_function_block(badass_src, "PAIN(badass_pain)")
		self.assertIn("&badass_move_activate", pain)
		self.assertIn("M_ShouldReactToPain(self, mod)", pain)

		die = extract_function_block(badass_src, "DIE(badass_die)")
		self.assertIn("sound_death", die)

		spawn = extract_function_block(badass_src, "SP_monster_badass")
		self.assertIn('sound_death.assign("tank/death.wav")', spawn)

		deact = badass_src.split("badass_frames_deactivate[] = {", 1)[1].split("};", 1)[0]
		self.assertIn("ai_stand", deact)
		self.assertNotIn("ai_move", deact)

	def test_kigrax_exits_sight_and_scan_loops_and_uses_valid_engine_audio(self) -> None:
		kigrax_src = (SRC / "m_kigrax.cpp").read_text(encoding="utf-8")

		self.assertIn(
			"MMOVE_T(kigrax_move_scan) = { KIGRAX_FRAME_SCAN_FIRST, KIGRAX_FRAME_SCAN_LAST, kigrax_frames_scan, kigrax_stand };",
			kigrax_src,
		)
		self.assertIn(
			"MMOVE_T(kigrax_move_sight) = { KIGRAX_FRAME_SIGHT_FIRST, KIGRAX_FRAME_SIGHT_LAST, kigrax_frames_sight, kigrax_run };",
			kigrax_src,
		)

		stand = extract_function_block(kigrax_src, "MONSTERINFO_STAND(kigrax_stand)")
		self.assertIn("M_SetAnimation(self, &kigrax_move_stand);", stand)

		sight = extract_function_block(kigrax_src, "MONSTERINFO_SIGHT(kigrax_sight)")
		self.assertIn("AI_STAND_GROUND", sight)

		dead = extract_function_block(kigrax_src, "kigrax_dead")
		self.assertIn("self->monsterinfo.engine_sound = 0;", dead)

		spawn = extract_function_block(kigrax_src, "SP_monster_kigrax")
		self.assertNotIn('"kigrax/', spawn)
		self.assertIn('"hover/hovidle1.wav"', spawn)
		self.assertIn("self->monsterinfo.engine_sound = sound_idle;", spawn)
		self.assertNotIn("self->s.sound = sound_idle;", spawn)

	def test_monster_deatomizer_fire_sound_flash_and_soldier_precaches(self) -> None:
		monster_src = (SRC / "g_monster.cpp").read_text(encoding="utf-8")
		mfire = extract_function_block(monster_src, "monster_fire_deatom")
		self.assertIn('"deatom/dfire.wav"', mfire)
		self.assertIn("MZ_NUKE4", mfire)
		self.assertNotIn("monster_muzzleflash(", mfire)

		soldier_src = (SRC / "m_soldier.cpp").read_text(encoding="utf-8")
		deatom_spawn = extract_function_block(soldier_src, "SP_monster_soldier_deatom")
		self.assertIn('"models/objects/deatom/tris.md2"', deatom_spawn)
		self.assertIn('"deatom/dfire.wav"', deatom_spawn)
		self.assertIn('"deatom/dfly.wav"', deatom_spawn)
		self.assertIn('"deatom/dimpact.wav"', deatom_spawn)


if __name__ == "__main__":
	unittest.main()
