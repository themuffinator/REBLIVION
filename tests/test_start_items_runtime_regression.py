import json
import re
from pathlib import Path
import unittest


REPO_ROOT = Path(__file__).resolve().parent.parent
G_ITEMS_SOURCE = REPO_ROOT / "src" / "g_items.cpp"
G_SPAWN_SOURCE = REPO_ROOT / "src" / "g_spawn.cpp"
P_CLIENT_SOURCE = REPO_ROOT / "src" / "p_client.cpp"
MAPDB_PATH = REPO_ROOT / "pack" / "mapdb.json"
OBSTART_PATH = REPO_ROOT / "pack" / "obstart.cfg"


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


def parse_item_pickups(g_items_source: str) -> dict[str, str]:
	items: dict[str, str] = {}
	for match in re.finditer(
		r'/\*\s*classname\s*\*/\s*"([^"]+)"\s*,\s*/\*\s*pickup\s*\*/\s*([A-Za-z0-9_]+)\s*,',
		g_items_source,
	):
		items[match.group(1)] = match.group(2)
	return items


def parse_default_start_items_table(g_spawn_source: str) -> dict[str, str]:
	constants: dict[str, str] = {}
	for match in re.finditer(
		r'static\s+constexpr\s+const\s+char\s*\*\s*(OBLIVION_START_ITEMS_[A-Z0-9_]+)\s*=\s*"([^"]+)"\s*;',
		g_spawn_source,
	):
		constants[match.group(1)] = match.group(2)

	table_start = g_spawn_source.index("kOblivionDefaultStartItems[]")
	table_end = g_spawn_source.index("};", table_start)
	table_block = g_spawn_source[table_start:table_end]

	entries: dict[str, str] = {}
	for match in re.finditer(r'\{\s*"([^"]+)"\s*,\s*([A-Z0-9_]+|"[^"]+")\s*\}', table_block):
		mapname = match.group(1)
		raw_value = match.group(2)
		if raw_value.startswith('"'):
			value = raw_value.strip('"')
		else:
			if raw_value not in constants:
				raise AssertionError(f"Unknown constant {raw_value} for {mapname}")
			value = constants[raw_value]
		entries[mapname] = value

	return entries


def parse_start_items_tokens(start_items: str) -> list[tuple[str, int | None]]:
	tokens: list[tuple[str, int | None]] = []
	for raw in start_items.split(";"):
		part = raw.strip()
		if not part:
			continue
		fields = part.split()
		if len(fields) == 1:
			tokens.append((fields[0], None))
		elif len(fields) == 2:
			tokens.append((fields[0], int(fields[1])))
		else:
			raise AssertionError(f"Malformed start_items entry: {part!r}")
	return tokens


def simulate_loadout(start_items: str) -> tuple[dict[str, int], dict[str, int], int]:
	max_ammo = {
		"ammo_bullets": 200,
		"ammo_shells": 100,
		"ammo_rockets": 50,
		"ammo_grenades": 50,
		"ammo_cells": 200,
		"ammo_slugs": 50,
		"ammo_rifleplasma": 50,
		"ammo_pistolplasma": 50,
		"ammo_mines": 25,
		"ammo_detpack": 10,
		"ammo_dod": 2,
	}
	inventory: dict[str, int] = {
		"weapon_plasma_pistol": 1,
		"ammo_pistolplasma": 50,
	}
	rifle_regen = 0

	def add_ammo(name: str, amount: int) -> None:
		cap = max_ammo[name]
		cur = inventory.get(name, 0)
		if cur + amount > cap:
			raise AssertionError(f"Loadout overflows {name}: {cur} + {amount} > {cap}")
		inventory[name] = cur + amount

	armor_max = {
		"item_armor_jacket": (25, 50),
		"item_armor_combat": (50, 100),
		"item_armor_body": (100, 200),
	}

	for item_name, count in parse_start_items_tokens(start_items):
		effective = 1 if count is None else count
		if item_name == "item_bandolier":
			max_ammo["ammo_bullets"] = max(max_ammo["ammo_bullets"], 250)
			max_ammo["ammo_shells"] = max(max_ammo["ammo_shells"], 150)
			max_ammo["ammo_cells"] = max(max_ammo["ammo_cells"], 250)
			max_ammo["ammo_slugs"] = max(max_ammo["ammo_slugs"], 75)
			max_ammo["ammo_rifleplasma"] = max(max_ammo["ammo_rifleplasma"], 75)
			max_ammo["ammo_pistolplasma"] = max(max_ammo["ammo_pistolplasma"], 250)
			add_ammo("ammo_bullets", 50)
			add_ammo("ammo_shells", 10)
		elif item_name == "item_pack":
			max_ammo["ammo_bullets"] = max(max_ammo["ammo_bullets"], 300)
			max_ammo["ammo_shells"] = max(max_ammo["ammo_shells"], 200)
			max_ammo["ammo_rockets"] = max(max_ammo["ammo_rockets"], 100)
			max_ammo["ammo_grenades"] = max(max_ammo["ammo_grenades"], 100)
			max_ammo["ammo_cells"] = max(max_ammo["ammo_cells"], 300)
			max_ammo["ammo_slugs"] = max(max_ammo["ammo_slugs"], 100)
			max_ammo["ammo_rifleplasma"] = max(max_ammo["ammo_rifleplasma"], 100)
			max_ammo["ammo_pistolplasma"] = max(max_ammo["ammo_pistolplasma"], 300)
			add_ammo("ammo_bullets", 50)
			add_ammo("ammo_shells", 10)
			add_ammo("ammo_cells", 50)
			add_ammo("ammo_grenades", 5)
			add_ammo("ammo_rockets", 5)
			add_ammo("ammo_slugs", 10)
			add_ammo("ammo_rifleplasma", 50)
			add_ammo("ammo_pistolplasma", 100)
		elif item_name == "ammo_rifleplasma":
			for _ in range(effective):
				max_ammo["ammo_rifleplasma"] += 50
				rifle_regen += 1
				add_ammo("ammo_rifleplasma", 50)
		elif item_name in max_ammo:
			add_ammo(item_name, effective)
		elif item_name in armor_max:
			base, cap = armor_max[item_name]
			amount = base if count is None else count
			if amount <= 0 or amount > cap:
				raise AssertionError(f"Invalid armor count {amount} for {item_name} (max {cap})")
			inventory[item_name] = amount
		elif item_name == "weapon_rtdu":
			inventory[item_name] = 200
		elif item_name.startswith("key_"):
			inventory[item_name] = inventory.get(item_name, 0) + effective
		else:
			inventory[item_name] = inventory.get(item_name, 0) + 1

	return inventory, max_ammo, rifle_regen


class StartItemsRuntimeRegressionTest(unittest.TestCase):
	@classmethod
	def setUpClass(cls) -> None:
		cls.g_items_source = G_ITEMS_SOURCE.read_text(encoding="utf-8")
		cls.g_spawn_source = G_SPAWN_SOURCE.read_text(encoding="utf-8")
		cls.p_client_source = P_CLIENT_SOURCE.read_text(encoding="utf-8")
		cls.mapdb = json.loads(MAPDB_PATH.read_text(encoding="utf-8"))
		cls.obstart = OBSTART_PATH.read_text(encoding="utf-8")
		cls.item_pickups = parse_item_pickups(cls.g_items_source)
		cls.default_start_items = parse_default_start_items_table(cls.g_spawn_source)

	def test_all_oblivion_campaign_maps_have_direct_start_loadouts(self) -> None:
		campaign_maps = {
			entry["bsp"]
			for entry in self.mapdb["maps"]
			if entry.get("episode") == "oblivion"
			and entry.get("unit") is not None
			and not entry["bsp"].endswith(".cin")
		}
		dm_maps = {
			entry["bsp"]
			for entry in self.mapdb["maps"]
			if entry.get("episode") == "oblivion" and entry.get("dm")
		}

		expected = campaign_maps | {"obl/shield1"}
		self.assertEqual(expected, set(self.default_start_items.keys()))
		self.assertTrue(dm_maps.isdisjoint(self.default_start_items.keys()))
		self.assertNotIn("obl/base1a", self.default_start_items)

	def test_mapdb_unit_entries_match_direct_start_hub_loadouts(self) -> None:
		unit_entries = {
			entry["bsp"]: entry
			for entry in self.mapdb["maps"]
			if entry.get("episode") == "oblivion" and entry.get("sp")
		}

		expected_units = {
			"*obintro.cin+obl/huba": "obl/huba",
			"*obl/hubb": "obl/hubb",
			"*obl/hubc": "obl/hubc",
			"*obl/hubd": "obl/hubd",
		}
		self.assertEqual(set(expected_units.keys()), set(unit_entries.keys()))

		for bsp, hub_map in expected_units.items():
			entry = unit_entries[bsp]
			self.assertTrue(entry.get("coop"), f"{bsp} should be enabled for coop")
			self.assertIn("start_items", entry, f"{bsp} is missing start_items in mapdb.json")
			self.assertEqual(
				self.default_start_items[hub_map],
				entry["start_items"],
				f"mapdb.json start_items for {bsp} drifted from {hub_map}",
			)

	def test_all_start_item_tokens_are_valid_pickup_items_and_usable(self) -> None:
		weapon_ammo_req = {
			"weapon_shotgun": ("ammo_shells", 1),
			"weapon_supershotgun": ("ammo_shells", 2),
			"weapon_machinegun": ("ammo_bullets", 1),
			"weapon_chaingun": ("ammo_bullets", 1),
			"weapon_grenadelauncher": ("ammo_grenades", 1),
			"weapon_rocketlauncher": ("ammo_rockets", 1),
			"weapon_hellfury": ("ammo_rockets", 4),
			"weapon_hyperblaster": ("ammo_cells", 1),
			"weapon_plasma_rifle": ("ammo_rifleplasma", 5),
			"weapon_railgun": ("ammo_slugs", 1),
			"weapon_deatomizer": ("ammo_cells", 10),
			"weapon_bfg": ("ammo_cells", 50),
		}

		for mapname, loadout in self.default_start_items.items():
			with self.subTest(mapname=mapname):
				tokens = parse_start_items_tokens(loadout)
				self.assertGreater(len(tokens), 0)
				for item_name, count in tokens:
					self.assertIn(item_name, self.item_pickups, f"Unknown item {item_name} in {mapname}")
					self.assertNotEqual("nullptr", self.item_pickups[item_name], f"Non-pickup item {item_name} in {mapname}")
					if count is not None:
						self.assertGreater(count, 0, f"Non-positive count for {item_name} in {mapname}")

				inventory, _, rifle_regen = simulate_loadout(loadout)
				for weapon_name, (ammo_name, required) in weapon_ammo_req.items():
					if inventory.get(weapon_name, 0) > 0:
						self.assertGreaterEqual(
							inventory.get(ammo_name, 0),
							required,
							f"{mapname} grants {weapon_name} without enough {ammo_name}",
						)
				if inventory.get("weapon_plasma_rifle", 0) > 0:
					self.assertGreaterEqual(
						rifle_regen,
						1,
						f"{mapname} grants Plasma Rifle without rifle plasma regen upgrade",
					)

	def test_hubd_grants_two_power_cubes_for_hangar_lift(self) -> None:
		inventory, _, _ = simulate_loadout(self.default_start_items["obl/hubd"])
		self.assertEqual(2, inventory.get("key_power_cube", 0))

		harvester_inv, _, _ = simulate_loadout(self.default_start_items["obl/harvester1"])
		self.assertEqual(0, harvester_inv.get("key_power_cube", 0))

	def test_g_spawn_precaches_level_start_items_and_uses_default_fallback(self) -> None:
		precache_block = extract_function_block(self.g_spawn_source, "G_PrecacheStartItems")
		self.assertIn("G_PrecacheStartItemsList(g_start_items->string);", precache_block)
		self.assertIn("G_PrecacheStartItemsList(level.start_items);", precache_block)

		worldspawn_block = extract_function_block(self.g_spawn_source, "SP_worldspawn")
		self.assertIn("else if (!deathmatch->integer)", worldspawn_block)
		self.assertIn("level.start_items = G_DefaultStartItemsForMap(level.mapname);", worldspawn_block)
		self.assertIn("PrecacheItem(GetItemByIndex(IT_WEAPON_ETF_RIFLE));", worldspawn_block)

	def test_p_client_start_item_precedence_and_count_handling(self) -> None:
		give_block = extract_function_block(self.p_client_source, "Player_GiveStartItems")
		self.assertIn("if ((item->flags & IF_KEY) || item->id == IT_AMMO_MAGSLUG)", give_block)
		self.assertIn("((item->flags & IF_ARMOR) && item->armor_info && !has_count) ? 0 : count", give_block)

		pref_block = extract_function_block(self.p_client_source, "Player_FindPreferredStartWeapon")
		self.assertIn("if (item->flags & IF_AMMO)", pref_block)
		self.assertIn("return best ? best : best_ammo_weapon;", pref_block)

		init_block = extract_function_block(self.p_client_source, "InitClientPersistant")
		self.assertIn("if (*g_start_items->string)", init_block)
		self.assertIn("preferred_start_weapon = Player_FindPreferredStartWeapon(ent, g_start_items->string);", init_block)
		self.assertIn("else if (level.start_items && *level.start_items)", init_block)
		self.assertIn("preferred_start_weapon = Player_FindPreferredStartWeapon(ent, level.start_items);", init_block)

	def test_obstart_clears_stale_start_items(self) -> None:
		self.assertIn('set g_start_items ""', self.obstart)


if __name__ == "__main__":
	unittest.main()
