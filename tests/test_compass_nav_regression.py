"""
Regression tests verifying full Quake II Rerelease (Q2RE) Compass & NAV3 v6 navigation
support across all 23 Reblivion campaign maps.
"""
from __future__ import annotations

import math
import pathlib
import re
import sys
import unittest
from collections import deque

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import generate_q2re_nav as nav  # noqa: E402


def parse_map_entities(text: str) -> list[dict[str, str]]:
    entities: list[dict[str, str]] = []
    depth = 0
    cur: dict[str, str] | None = None
    kv_re = re.compile(r'^\s*"([^"]+)"\s+"([^"]*)"\s*$')
    for line in text.splitlines():
        s = line.strip()
        if s == "{":
            depth += 1
            if depth == 1:
                cur = {}
        elif s == "}":
            if depth == 1 and cur is not None:
                entities.append(cur)
                cur = None
            depth -= 1
        elif depth == 1 and cur is not None:
            m = kv_re.match(line)
            if m:
                cur[m.group(1)] = m.group(2)
    return entities

MAP_DIR = REPO_ROOT / "src" / "maps" / "obl"
BSP_DIR = REPO_ROOT / "pack" / "maps" / "obl"
NAV_DIR = REPO_ROOT / "pack" / "bots" / "navigation" / "obl"

CAMPAIGN_MAPS = tuple(nav.CAMPAIGN_MAPS)
MAX_PAK_PATH = 56

SPAWNFLAG_POI_NEAREST = 1
SPAWNFLAG_POI_DUMMY = 2
SPAWNFLAG_POI_DYNAMIC = 4
SPAWNFLAG_POI_DISABLED = 8


def _bfs_reachable(num_nodes: int, adj: list[list[int]], start: int) -> set[int]:
    seen = {start}
    q = deque([start])
    while q:
        u = q.popleft()
        for v in adj[u]:
            if v not in seen:
                seen.add(v)
                q.append(v)
    return seen


def _nearest_node_in_kex_search(
    origins: list[tuple[float, float, float]],
    pos: tuple[float, float, float],
    radius: float = 1024.0,
    max_dz: float = 128.0,
) -> int | None:
    best_idx: int | None = None
    best_d2 = float("inf")
    px, py, pz = pos
    r2 = radius * radius
    for idx, (nx, ny, nz) in enumerate(origins):
        dz = abs(nz - pz)
        if dz > max_dz:
            continue
        dx = nx - px
        dy = ny - py
        d2 = dx * dx + dy * dy
        if d2 <= r2:
            score = d2 + dz * dz
            if score < best_d2:
                best_d2 = score
                best_idx = idx
    return best_idx


class TestCompassNavRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.worlds: dict[str, nav.Q2BSPWorld] = {}
        cls.map_ents: dict[str, list[dict[str, str]]] = {}
        cls.nav_parsed: dict[str, dict] = {}
        for name in CAMPAIGN_MAPS:
            bsp_path = BSP_DIR / f"{name}.bsp"
            map_path = MAP_DIR / f"{name}.map"
            nav_path = NAV_DIR / f"{name}.nav"
            cls.worlds[name] = nav.Q2BSPWorld(bsp_path)
            cls.map_ents[name] = parse_map_entities(map_path.read_text(encoding="utf-8"))
            if nav_path.is_file():
                cls.nav_parsed[name] = nav.Nav3Graph.parse_bytes(nav_path.read_bytes())

    def test_all_23_campaign_nav_files_exist_and_fit_pak_limit(self) -> None:
        self.assertEqual(len(CAMPAIGN_MAPS), 23)
        for name in CAMPAIGN_MAPS:
            nav_path = NAV_DIR / f"{name}.nav"
            with self.subTest(map=name):
                self.assertTrue(nav_path.is_file(), f"Missing NAV3 file: {nav_path}")
                rel_pak_path = f"bots/navigation/obl/{name}.nav"
                self.assertLess(
                    len(rel_pak_path.encode("ascii")),
                    MAX_PAK_PATH,
                    f"NAV PAK path exceeds 56-byte limit: {rel_pak_path}",
                )

    def test_nav3_v6_binary_structure_and_kex_invariants(self) -> None:
        for name in CAMPAIGN_MAPS:
            with self.subTest(map=name):
                self.assertIn(name, self.nav_parsed)
                parsed = self.nav_parsed[name]
                world = self.worlds[name]

                self.assertEqual(parsed["version"], 6)
                self.assertGreater(parsed["heuristic"], 0.0)
                self.assertLessEqual(parsed["heuristic"], 1.0)

                nodes = parsed["nodes"]
                origins = parsed["origins"]
                links = parsed["links"]
                travs = parsed["traversals"]
                conds = parsed["conds"]

                nn = len(nodes)
                nl = len(links)
                nt = len(travs)
                self.assertGreaterEqual(nn, 50, f"{name}.nav has unexpectedly few nodes ({nn})")
                self.assertGreaterEqual(nl, nn, f"{name}.nav has fewer links than nodes")

                # Map link index -> condLink and src node
                cond_by_link: dict[int, tuple[int, tuple[float, ...]]] = {}
                for lidx, midx, *bb in conds:
                    self.assertLess(lidx, nl, f"{name}.nav condLink out-of-range linkIndex {lidx}")
                    self.assertGreaterEqual(midx, 1, f"{name}.nav condLink invalid modelIndex {midx}")
                    self.assertLessEqual(
                        midx,
                        len(world.models),
                        f"{name}.nav condLink modelIndex {midx} exceeds BSP submodel count",
                    )
                    self.assertLessEqual(bb[0], bb[3])
                    self.assertLessEqual(bb[1], bb[4])
                    self.assertLessEqual(bb[2], bb[5])
                    cond_by_link[lidx] = (midx, tuple(bb))

                for ni, (flags, cnt, first, rad) in enumerate(nodes):
                    self.assertGreaterEqual(cnt, 1, f"{name}.nav node {ni} has 0 outgoing links")
                    self.assertLessEqual(first + cnt, nl, f"{name}.nav node {ni} link slice out of bounds")
                    self.assertGreaterEqual(rad, 4)
                    self.assertLessEqual(rad, 64)
                    ox, oy, oz = origins[ni]
                    self.assertTrue(all(math.isfinite(c) for c in (ox, oy, oz)))

                    ladder_links = 0
                    for li in range(first, first + cnt):
                        dst, lt, tf, ti = links[li]
                        self.assertLess(dst, nn, f"{name}.nav link {li} invalid dst {dst}")
                        self.assertNotEqual(dst, ni, f"{name}.nav link {li} is self-loop on node {ni}")
                        self.assertLessEqual(lt, 13, f"{name}.nav link {li} invalid linkType {lt}")
                        self.assertEqual(tf, nav.NAV3_TEAM_ALL, f"{name}.nav link {li} bad teamFlags {tf}")
                        if ti != nav.NAV3_INVALID_TRAV:
                            self.assertLess(ti, nt, f"{name}.nav link {li} traversalIndex {ti} out of bounds")

                        if lt == nav.LT_LADDER:
                            ladder_links += 1
                            self.assertTrue(flags & nav.NF_LADDER, f"{name}.nav ladder link missing NF_LADDER")
                            self.assertFalse(flags & nav.NF_UNDERWATER, f"{name}.nav ladder node marked underwater")
                            self.assertNotEqual(ti, nav.NAV3_INVALID_TRAV, f"{name}.nav ladder link missing traversal")
                            tr = travs[ti]
                            nx, ny, _nz = tr[9], tr[10], tr[11]
                            self.assertGreater(nx * nx + ny * ny, 0.25, f"{name}.nav ladder normal degenerate")
                        elif lt == nav.LT_ELEVATOR:
                            self.assertTrue(flags & nav.NF_ELEVATOR, f"{name}.nav elevator link missing NF_ELEVATOR")
                            self.assertNotEqual(ti, nav.NAV3_INVALID_TRAV, f"{name}.nav elevator link missing traversal")
                            self.assertIn(li, cond_by_link, f"{name}.nav elevator link missing condLink")
                            bsp_midx = cond_by_link[li][0] - 1
                            ent = world.ent_by_model.get(bsp_midx, {})
                            self.assertIn(
                                ent.get("classname"),
                                ("func_plat", "func_plat2", "func_door"),
                                f"{name}.nav elevator condLink points to unexpected entity {ent.get('classname')}",
                            )
                        elif lt == nav.LT_TRAIN:
                            self.assertNotEqual(ti, nav.NAV3_INVALID_TRAV, f"{name}.nav train link missing traversal")
                            self.assertIn(li, cond_by_link, f"{name}.nav train link missing condLink")
                            bsp_midx = cond_by_link[li][0] - 1
                            ent = world.ent_by_model.get(bsp_midx, {})
                            self.assertIn(
                                ent.get("classname"),
                                ("func_train", "func_door"),
                                f"{name}.nav train condLink points to unexpected entity {ent.get('classname')}",
                            )
                        elif lt == nav.LT_TELEPORT:
                            self.assertTrue(flags & nav.NF_TELEPORTER, f"{name}.nav teleport link missing NF_TELEPORTER")
                            self.assertFalse(
                                nodes[dst][0] & nav.NF_TELEPORTER,
                                f"{name}.nav teleport link targets another NF_TELEPORTER node",
                            )
                        elif lt == nav.LT_PUSHER:
                            self.assertTrue(flags & nav.NF_PUSHER, f"{name}.nav pusher link missing NF_PUSHER")

                    self.assertLessEqual(ladder_links, 1, f"{name}.nav node {ni} has >1 ladder link")

    def test_100_percent_spawn_to_poi_nav_reachability(self) -> None:
        for name in CAMPAIGN_MAPS:
            with self.subTest(map=name):
                parsed = self.nav_parsed[name]
                world = self.worlds[name]
                nodes = parsed["nodes"]
                origins = parsed["origins"]
                links = parsed["links"]

                adj: list[list[int]] = [[] for _ in range(len(nodes))]
                for ni, (_flags, cnt, first, _rad) in enumerate(nodes):
                    for li in range(first, first + cnt):
                        adj[ni].append(links[li][0])

                spawns = [
                    nav.parse_vec(e["origin"])
                    for e in world.entities
                    if e.get("classname") == "info_player_start" and "origin" in e
                ]
                pois = [
                    (e.get("targetname", ""), nav.parse_vec(e["origin"]))
                    for e in world.entities
                    if e.get("classname") == "target_poi" and "origin" in e
                ]
                self.assertGreaterEqual(len(spawns), 1, f"{name} has no info_player_start")
                self.assertGreaterEqual(len(pois), 1, f"{name} has no target_poi")

                poi_nodes: list[tuple[str, int]] = []
                for tn, pp in pois:
                    p_idx = _nearest_node_in_kex_search(origins, pp)
                    self.assertIsNotNone(
                        p_idx,
                        f"{name}: target_poi {tn!r} at {pp} has no NAV3 node within KEX nodeSearch bounds",
                    )
                    poi_nodes.append((tn, p_idx))  # type: ignore[arg-type]

                for sp in spawns:
                    s_idx = _nearest_node_in_kex_search(origins, sp)
                    self.assertIsNotNone(
                        s_idx,
                        f"{name}: info_player_start at {sp} has no NAV3 node within KEX nodeSearch bounds",
                    )
                    reach = _bfs_reachable(len(nodes), adj, s_idx)  # type: ignore[arg-type]
                    for tn, p_idx in poi_nodes:
                        self.assertIn(
                            p_idx,
                            reach,
                            f"{name}: target_poi {tn!r} (node {p_idx}) unreachable from spawn {sp} (node {s_idx})",
                        )

    def test_campaign_poi_chains_teams_triggers_and_bsp_parity(self) -> None:
        total_pois = 0
        for name in CAMPAIGN_MAPS:
            with self.subTest(map=name):
                world = self.worlds[name]
                map_ents = self.map_ents[name]

                map_pois = [e for e in map_ents if e.get("classname") == "target_poi"]
                bsp_pois = [e for e in world.entities if e.get("classname") == "target_poi"]
                self.assertEqual(len(map_pois), len(bsp_pois), f"{name}: .map vs .bsp target_poi count mismatch")
                self.assertGreaterEqual(len(map_pois), 1)
                total_pois += len(map_pois)

                # Verify exact attribute parity between .map and .bsp POIs
                def poi_sig(e: dict[str, str]) -> tuple[str, str, str, str, str]:
                    return (
                        e.get("targetname", ""),
                        e.get("origin", ""),
                        e.get("count", ""),
                        e.get("spawnflags", ""),
                        e.get("team", ""),
                    )

                self.assertEqual(
                    sorted(poi_sig(e) for e in map_pois),
                    sorted(poi_sig(e) for e in bsp_pois),
                    f"{name}: .map vs .bsp target_poi metadata mismatch",
                )

                # Collect all fired targets and killtargets across the map
                fired_targets: set[str] = set()
                killtargets: set[str] = set()
                for e in map_ents:
                    for key in ("target", "deathtarget", "pathtarget", "combattarget"):
                        val = e.get(key)
                        if val:
                            fired_targets.add(val)
                    kt = e.get("killtarget")
                    if kt:
                        killtargets.add(kt)

                self.assertTrue(
                    any(e.get("classname") == "trigger_always" and e.get("target") == "obl_poi_init" for e in map_ents),
                    f"{name}: missing trigger_always -> obl_poi_init",
                )
                self.assertTrue(
                    any(e.get("targetname") == "obl_poi_init" for e in map_pois),
                    f"{name}: missing target_poi named obl_poi_init",
                )

                teams: dict[str, list[dict[str, str]]] = {}
                for poi in map_pois:
                    tn = poi.get("targetname", "")
                    self.assertTrue(tn, f"{name}: target_poi missing targetname")
                    self.assertGreaterEqual(int(poi.get("count", "0")), 1, f"{name}: POI {tn} missing stage count")
                    ox, oy, oz = nav.parse_vec(poi["origin"])
                    self.assertTrue(
                        world.is_open_air(ox, oy, oz),
                        f"{name}: target_poi {tn} at {poi['origin']} not in true brush open air",
                    )
                    team = poi.get("team")
                    if team:
                        teams.setdefault(team, []).append(poi)
                    else:
                        self.assertIn(
                            tn,
                            fired_targets,
                            f"{name}: unteamed target_poi {tn!r} is never targeted by any entity",
                        )

                # Verify teamed DYNAMIC POI groups have a permanent DUMMY anchor and killtarget cleanup
                for team_name, members in teams.items():
                    self.assertTrue(
                        any(m.get("targetname", "") in fired_targets for m in members),
                        f"{name}: POI team {team_name!r} is never activated",
                    )
                    dummies = [m for m in members if int(m.get("spawnflags", "0")) & SPAWNFLAG_POI_DUMMY]
                    actives = [m for m in members if not (int(m.get("spawnflags", "0")) & SPAWNFLAG_POI_DUMMY)]
                    self.assertEqual(
                        len(dummies),
                        1,
                        f"{name}: POI team {team_name!r} should have exactly 1 DUMMY member",
                    )
                    self.assertGreaterEqual(
                        len(actives),
                        2,
                        f"{name}: POI team {team_name!r} should have at least 2 active members",
                    )
                    for m in actives:
                        self.assertIn(
                            m.get("targetname", ""),
                            killtargets,
                            f"{name}: active teamed POI {m.get('targetname')!r} is never removed by killtarget",
                        )

        self.assertGreaterEqual(total_pois, 100, f"Expected full campaign POI coverage, got only {total_pois}")

    def test_rotating_done_uses_moveinfo_endfunc_save_tag(self) -> None:
        g_func_src = (REPO_ROOT / "src" / "g_func.cpp").read_text(encoding="utf-8")
        self.assertIn(
            "MOVEINFO_ENDFUNC(rotating_done)",
            g_func_src,
            "rotating_done must use MOVEINFO_ENDFUNC so obl/research1 and obl/harvester2 do not trip save tag 17",
        )
        self.assertNotIn("THINK(rotating_done)", g_func_src)


if __name__ == "__main__":
    unittest.main()
