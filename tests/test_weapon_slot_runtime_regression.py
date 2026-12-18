import re
from pathlib import Path
import unittest


REPO_ROOT = Path(__file__).resolve().parent.parent
G_CMDS_SOURCE = REPO_ROOT / "src" / "g_cmds.cpp"
G_ITEMS_SOURCE = REPO_ROOT / "src" / "g_items.cpp"


def extract_function_block(source: str, function_name: str) -> str:
	pattern = re.compile(rf"\b{re.escape(function_name)}\s*\(")
	search_start = 0
	match = None
	while True:
		found = pattern.search(source, search_start)
		if not found:
			raise AssertionError(f"Function {function_name} not found")
		idx = found.start()
		brace_idx = source.find("{", idx)
		semi_idx = source.find(";", idx)
		if brace_idx != -1 and (semi_idx == -1 or brace_idx < semi_idx):
			match = idx
			start = brace_idx + 1
			break
		search_start = found.end()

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


class WeaponSlotRuntimeRegressionTest(unittest.TestCase):
	@classmethod
	def setUpClass(cls) -> None:
		cls.g_cmds_source = G_CMDS_SOURCE.read_text(encoding="utf-8")
		cls.g_items_source = G_ITEMS_SOURCE.read_text(encoding="utf-8")

	def test_plasma_rifle_stays_on_hyperblaster_chain(self) -> None:
		start = self.g_items_source.index('/* id */ IT_WEAPON_PHALANX,')
		end = self.g_items_source.index("// RAFAEL", start)
		item_block = self.g_items_source[start:end]

		self.assertIn('/* classname */ "weapon_plasma_rifle",', item_block)
		self.assertIn('/* use_name */  "Plasma Rifle",', item_block)
		self.assertIn("/* chain */ IT_WEAPON_HYPERBLASTER,", item_block)
		self.assertNotIn("/* chain */ IT_WEAPON_MACHINEGUN,", item_block)

	def test_machinegun_use_no_longer_toggles_to_plasma_rifle(self) -> None:
		use_block = extract_function_block(self.g_cmds_source, "Cmd_Use_f")

		self.assertNotIn('!Q_strcasecmp(s, "Machinegun")', use_block)
		self.assertNotIn('Cmd_Use_TogglePair(ent, &s, "Plasma Rifle");', use_block)
		self.assertNotIn('!Q_strcasecmp(s, "Plasma Rifle")', use_block)
		self.assertNotIn('Cmd_Use_TogglePair(ent, &s, "Machinegun");', use_block)
		self.assertNotIn('!Q_strcasecmp(s, "Deatomizer")', use_block)
		self.assertNotIn('Cmd_Use_TogglePair(ent, &s, "HyperBlaster");', use_block)
		self.assertNotIn('"Obliterator"', use_block)

		deatom_start = self.g_items_source.index("/* id */ IT_WEAPON_DISRUPTOR,")
		deatom_end = self.g_items_source.index("// ROGUE WEAPONS", deatom_start)
		deatom_block = self.g_items_source[deatom_start:deatom_end]
		self.assertIn("/* chain */ IT_WEAPON_HYPERBLASTER,", deatom_block)


if __name__ == "__main__":
	unittest.main()
