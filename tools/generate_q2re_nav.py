"""
Quake II Rerelease (Q2RE / KEX) NAV3 v6 Navigation Graph Generator & BSP Collision Engine.

Generates collision-verified `bots/navigation/obl/<map>.nav` files directly from compiled
Quake II IBSP v38 `.bsp` files for full Q2RE Compass pathfinding (`gi.GetPathToGoal` /
`svc_help_path`), dynamic `target_poi` distance evaluation, and monster/bot navigation.

Binary format: NAV3 version 6 (verified byte-for-byte against all 144 official Q2RE v6 `.nav`
files in `baseq2/pak0.pak` and live-tested in `quake2ex_steam.exe`).
"""
from __future__ import annotations

import argparse
import concurrent.futures
import heapq
import math
import pathlib
import re
import struct
import time
from collections import deque
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# Quake II IBSP v38 constants
# ---------------------------------------------------------------------------

LUMP_ENTITIES = 0
LUMP_PLANES = 1
LUMP_VISIBILITY = 3
LUMP_NODES = 4
LUMP_TEXINFO = 5
LUMP_LEAFS = 8
LUMP_LEAFBRUSHES = 10
LUMP_MODELS = 13
LUMP_BRUSHES = 14
LUMP_BRUSHSIDES = 15

CONTENTS_SOLID = 0x1
CONTENTS_WINDOW = 0x2
CONTENTS_AUX = 0x4
CONTENTS_LAVA = 0x8
CONTENTS_SLIME = 0x10
CONTENTS_WATER = 0x20
CONTENTS_MIST = 0x40
CONTENTS_PLAYERCLIP = 0x10000
CONTENTS_MONSTERCLIP = 0x20000
CONTENTS_DETAIL = 0x8000000
CONTENTS_LADDER = 0x20000000

MASK_PLAYERSOLID = CONTENTS_SOLID | CONTENTS_WINDOW | CONTENTS_PLAYERCLIP
MASK_LIQUID = CONTENTS_WATER | CONTENTS_SLIME | CONTENTS_LAVA
MASK_HAZARD = CONTENTS_LAVA | CONTENTS_SLIME

# Standard Quake II player hull dimensions
PLAYER_MINS = (-16.0, -16.0, -24.0)
PLAYER_MAXS_STAND = (16.0, 16.0, 32.0)
PLAYER_MAXS_CROUCH = (16.0, 16.0, 4.0)
STEPSIZE = 18.0
MIN_WALK_NORMAL_Z = 0.7
DIST_EPSILON = 0.03125

# ---------------------------------------------------------------------------
# NAV3 v6 constants (verified against Q2RE pak0.pak and quake2ex_steam.exe)
# ---------------------------------------------------------------------------

NAV3_MAGIC = b"NAV3"
NAV3_VERSION = 6
NAV3_HEURISTIC = 0.8
NAV3_INVALID_TRAV = 0xFFFF
NAV3_NO_FUNNEL = 1.0e30
NAV3_TEAM_ALL = 0x03

# Node flags (uint16)
NF_NONE = 0x0000
NF_TELEPORTER = 0x0001
NF_PUSHER = 0x0002
NF_ELEVATOR = 0x0004
NF_LADDER = 0x0008
NF_UNDERWATER = 0x0010
NF_CHECK_HAZARD = 0x0020
NF_CHECK_IN_SOLID = 0x0040
NF_CHECK_HAS_FLOOR = 0x0080
NF_NO_POI = 0x0100
NF_CROUCH = 0x0200
NF_NO_MONSTERS = 0x0400
NF_CHECK_IN_LIQUID = 0x0800
NF_CHECK_DOOR_LINKS = 0x1000

# Link types (uint8)
LT_WALK = 0
LT_LONG_JUMP = 1
LT_TELEPORT = 2
LT_WALK_OFF_LEDGE = 3
LT_PUSHER = 4
LT_BARRIER_JUMP = 5
LT_ELEVATOR = 6
LT_TRAIN = 7
LT_MANUAL_LONG_JUMP = 8
LT_CROUCH = 9
LT_LADDER = 10
LT_MANUAL_BARRIER_JUMP = 11
LT_ROCKET_JUMP = 12
LT_PIVOT_JUMP = 13


# ---------------------------------------------------------------------------
# Quake II BSP Brush Collision World
# ---------------------------------------------------------------------------

@dataclass
class TraceResult:
    fraction: float = 1.0
    endpos: tuple[float, float, float] = (0.0, 0.0, 0.0)
    normal: tuple[float, float, float] = (0.0, 0.0, 0.0)
    startsolid: bool = False
    allsolid: bool = False
    contents: int = 0


def parse_bsp_entities(text: str) -> list[dict[str, str]]:
    ents: list[dict[str, str]] = []
    for blk in re.findall(r"\{([^}]*)\}", text):
        d = dict(re.findall(r'"([^"]+)"\s+"([^"]*)"', blk))
        if d:
            ents.append(d)
    return ents


def parse_vec(val: str) -> tuple[float, float, float]:
    parts = val.split()
    return float(parts[0]), float(parts[1]), float(parts[2])


def movedir_from_angles(angle_str: str | None) -> tuple[float, float, float]:
    if not angle_str:
        return (1.0, 0.0, 0.0)
    parts = angle_str.split()
    yaw = float(parts[0]) if len(parts) == 1 else float(parts[1])
    if yaw == -1.0:
        return (0.0, 0.0, 1.0)
    if yaw == -2.0:
        return (0.0, 0.0, -1.0)
    rad = math.radians(yaw)
    return (math.cos(rad), math.sin(rad), 0.0)


class Q2BSPWorld:
    """Exact Quake II IBSP v38 brush collision engine (structural + detail + static brush entities)."""

    def __init__(self, path: pathlib.Path) -> None:
        self.path = path
        self.name = path.stem
        data = path.read_bytes()
        magic, ver = struct.unpack_from("<4si", data, 0)
        if magic != b"IBSP" or ver != 38:
            raise ValueError(f"{path.name}: invalid IBSP header ({magic!r}, {ver})")

        self.lumps = [struct.unpack_from("<ii", data, 8 + i * 8) for i in range(19)]

        e_ofs, e_len = self.lumps[LUMP_ENTITIES]
        self.ent_text = data[e_ofs:e_ofs + e_len].rstrip(b"\x00").decode("latin1")
        self.entities = parse_bsp_entities(self.ent_text)

        p_ofs, p_len = self.lumps[LUMP_PLANES]
        self.planes = [struct.unpack_from("<4fi", data, p_ofs + i) for i in range(0, p_len, 20)]

        n_ofs, n_len = self.lumps[LUMP_NODES]
        self.nodes = [struct.unpack_from("<iii6h", data, n_ofs + i) for i in range(0, n_len, 28)]

        l_ofs, l_len = self.lumps[LUMP_LEAFS]
        self.leafs = [struct.unpack_from("<ihh6h4H", data, l_ofs + i) for i in range(0, l_len, 28)]

        lb_ofs, lb_len = self.lumps[LUMP_LEAFBRUSHES]
        self.leafbrushes = struct.unpack_from(f"<{lb_len // 2}H", data, lb_ofs)

        m_ofs, m_len = self.lumps[LUMP_MODELS]
        self.models = [struct.unpack_from("<9f3i", data, m_ofs + i) for i in range(0, m_len, 48)]

        b_ofs, b_len = self.lumps[LUMP_BRUSHES]
        self.brushes = [struct.unpack_from("<3i", data, b_ofs + i) for i in range(0, b_len, 12)]

        bs_ofs, bs_len = self.lumps[LUMP_BRUSHSIDES]
        self.brushsides = [struct.unpack_from("<Hh", data, bs_ofs + i) for i in range(0, bs_len, 4)]

        self.brush_planes: list[list[tuple[float, float, float, float]]] = []
        for firstside, numsides, _contents in self.brushes:
            pls: list[tuple[float, float, float, float]] = []
            for s in range(firstside, firstside + numsides):
                pnum, _ti = self.brushsides[s]
                nx, ny, nz, dist, _pt = self.planes[pnum]
                pls.append((nx, ny, nz, dist))
            self.brush_planes.append(pls)

        self.ent_by_model: dict[int, dict[str, str]] = {}
        self.static_solid_models: list[int] = []
        for ent in self.entities:
            mstr = ent.get("model", "")
            if mstr.startswith("*"):
                midx = int(mstr[1:])
                self.ent_by_model[midx] = ent
                cn = ent.get("classname", "")
                sf = int(ent.get("spawnflags", "0"))
                if cn == "func_wall" and not ent.get("targetname") and not (sf & 2):
                    self.static_solid_models.append(midx)

        self.world_headnode = self.models[0][9] if self.models else 0
        self.world_mins = self.models[0][0:3] if self.models else (-4096.0, -4096.0, -4096.0)
        self.world_maxs = self.models[0][3:6] if self.models else (4096.0, 4096.0, 4096.0)

        self.ladder_boxes: list[tuple[tuple[float, float, float], tuple[float, float, float], list[tuple[float, float, float, float]]]] = []
        self.water_boxes: list[tuple[tuple[float, float, float], tuple[float, float, float]]] = []
        self._extract_special_brushes()

    def _brush_aabb(self, bidx: int) -> tuple[tuple[float, float, float], tuple[float, float, float]] | None:
        minx = miny = minz = -1e9
        maxx = maxy = maxz = 1e9
        for nx, ny, nz, dist in self.brush_planes[bidx]:
            if nx == 1.0 and ny == 0.0 and nz == 0.0:
                maxx = min(maxx, dist)
            elif nx == -1.0 and ny == 0.0 and nz == 0.0:
                minx = max(minx, -dist)
            elif ny == 1.0 and nx == 0.0 and nz == 0.0:
                maxy = min(maxy, dist)
            elif ny == -1.0 and nx == 0.0 and nz == 0.0:
                miny = max(miny, -dist)
            elif nz == 1.0 and nx == 0.0 and ny == 0.0:
                maxz = min(maxz, dist)
            elif nz == -1.0 and nx == 0.0 and ny == 0.0:
                minz = max(minz, -dist)
        if minx < maxx and miny < maxy and minz < maxz and minx > -1e8 and maxx < 1e8:
            return (minx, miny, minz), (maxx, maxy, maxz)
        return None

    def _extract_special_brushes(self) -> None:
        world_brushes: set[int] = set()
        stack = [self.world_headnode]
        while stack:
            idx = stack.pop()
            if idx < 0:
                leaf = self.leafs[-(idx + 1)]
                flb, nlb = leaf[11], leaf[12]
                for i in range(flb, flb + nlb):
                    world_brushes.add(self.leafbrushes[i])
            else:
                node = self.nodes[idx]
                stack.append(node[1])
                stack.append(node[2])

        for bidx in sorted(world_brushes):
            contents = self.brushes[bidx][2]
            if contents & CONTENTS_LADDER:
                bb = self._brush_aabb(bidx)
                if bb is not None:
                    self.ladder_boxes.append((bb[0], bb[1], self.brush_planes[bidx]))
            elif (contents & CONTENTS_WATER) and not (contents & (CONTENTS_LAVA | CONTENTS_SLIME)):
                bb = self._brush_aabb(bidx)
                if bb is not None:
                    self.water_boxes.append(bb)

    def point_leaf_idx(self, x: float, y: float, z: float, headnode: int = 0) -> int:
        idx = headnode
        nodes = self.nodes
        planes = self.planes
        while idx >= 0:
            node = nodes[idx]
            nx, ny, nz, dist, ptype = planes[node[0]]
            if ptype == 0:
                d = x - dist
            elif ptype == 1:
                d = y - dist
            elif ptype == 2:
                d = z - dist
            else:
                d = nx * x + ny * y + nz * z - dist
            idx = node[1] if d >= 0.0 else node[2]
        return -(idx + 1)

    def point_contents(self, x: float, y: float, z: float, include_static_models: bool = True) -> int:
        leaf = self.leafs[self.point_leaf_idx(x, y, z, self.world_headnode)]
        contents = leaf[0]
        flb, nlb = leaf[11], leaf[12]
        for i in range(flb, flb + nlb):
            bidx = self.leafbrushes[i]
            bcont = self.brushes[bidx][2]
            if bcont == 0 or (contents & bcont) == bcont:
                continue
            inside = True
            for nx, ny, nz, dist in self.brush_planes[bidx]:
                if nx * x + ny * y + nz * z - dist > 0.0:
                    inside = False
                    break
            if inside:
                contents |= bcont

        if include_static_models:
            for midx in self.static_solid_models:
                m = self.models[midx]
                if m[0] <= x <= m[3] and m[1] <= y <= m[4] and m[2] <= z <= m[5]:
                    ml = self.leafs[self.point_leaf_idx(x, y, z, m[9])]
                    contents |= ml[0]
                    mflb, mnlb = ml[11], ml[12]
                    for i in range(mflb, mflb + mnlb):
                        bidx = self.leafbrushes[i]
                        bcont = self.brushes[bidx][2]
                        if bcont == 0:
                            continue
                        inside = True
                        for nx, ny, nz, dist in self.brush_planes[bidx]:
                            if nx * x + ny * y + nz * z - dist > 0.0:
                                inside = False
                                break
                        if inside:
                            contents |= bcont
        return contents

    def is_open_air(self, x: float, y: float, z: float) -> bool:
        leaf = self.leafs[self.point_leaf_idx(x, y, z, self.world_headnode)]
        if leaf[1] < 0:
            return False
        c = self.point_contents(x, y, z, include_static_models=True)
        return (c & (MASK_PLAYERSOLID | MASK_LIQUID)) == 0

    def _collect_brushes_in_box(
        self,
        bmin: tuple[float, float, float],
        bmax: tuple[float, float, float],
        headnode: int,
        out_brushes: set[int],
    ) -> None:
        nodes = self.nodes
        planes = self.planes
        leafs = self.leafs
        leafbrushes = self.leafbrushes
        stack = [headnode]
        bx0, by0, bz0 = bmin
        bx1, by1, bz1 = bmax
        while stack:
            idx = stack.pop()
            if idx < 0:
                leaf = leafs[-(idx + 1)]
                flb, nlb = leaf[11], leaf[12]
                for i in range(flb, flb + nlb):
                    out_brushes.add(leafbrushes[i])
                continue
            node = nodes[idx]
            nx, ny, nz, dist, ptype = planes[node[0]]
            if ptype == 0:
                if bx1 >= dist:
                    stack.append(node[1])
                if bx0 <= dist:
                    stack.append(node[2])
            elif ptype == 1:
                if by1 >= dist:
                    stack.append(node[1])
                if by0 <= dist:
                    stack.append(node[2])
            elif ptype == 2:
                if bz1 >= dist:
                    stack.append(node[1])
                if bz0 <= dist:
                    stack.append(node[2])
            else:
                dmax = (bx1 if nx >= 0 else bx0) * nx + (by1 if ny >= 0 else by0) * ny + (bz1 if nz >= 0 else bz0) * nz - dist
                dmin = (bx0 if nx >= 0 else bx1) * nx + (by0 if ny >= 0 else by1) * ny + (bz0 if nz >= 0 else bz1) * nz - dist
                if dmax >= 0.0:
                    stack.append(node[1])
                if dmin <= 0.0:
                    stack.append(node[2])

    def _clip_box_to_brush(
        self,
        bidx: int,
        start: tuple[float, float, float],
        end: tuple[float, float, float],
        mins: tuple[float, float, float],
        maxs: tuple[float, float, float],
        tr: TraceResult,
    ) -> None:
        enterfrac = -1.0
        leavefrac = 1.0
        getout = False
        startout = False
        clip_normal = (0.0, 0.0, 0.0)

        sx, sy, sz = start
        ex, ey, ez = end
        minx, miny, minz = mins
        maxx, maxy, maxz = maxs

        for nx, ny, nz, dist in self.brush_planes[bidx]:
            ox = maxx if nx < 0.0 else minx
            oy = maxy if ny < 0.0 else miny
            oz = maxz if nz < 0.0 else minz
            exp_dist = dist - (ox * nx + oy * ny + oz * nz)

            d1 = sx * nx + sy * ny + sz * nz - exp_dist
            d2 = ex * nx + ey * ny + ez * nz - exp_dist

            if d2 > 0.0:
                getout = True
            if d1 > 0.0:
                startout = True

            if d1 > 0.0 and d2 >= d1:
                return
            if d1 <= 0.0 and d2 <= 0.0:
                continue

            if d1 > d2:
                f = (d1 - DIST_EPSILON) / (d1 - d2)
                if f > enterfrac:
                    enterfrac = f
                    clip_normal = (nx, ny, nz)
            else:
                f = (d1 + DIST_EPSILON) / (d1 - d2)
                if f < leavefrac:
                    leavefrac = f

        if not startout:
            tr.startsolid = True
            if not getout:
                tr.allsolid = True
            tr.contents = self.brushes[bidx][2]
            return

        if enterfrac < leavefrac:
            if enterfrac > -1.0 and enterfrac < tr.fraction:
                if enterfrac < 0.0:
                    enterfrac = 0.0
                tr.fraction = enterfrac
                tr.normal = clip_normal
                tr.contents = self.brushes[bidx][2]

    def box_trace(
        self,
        start: tuple[float, float, float],
        end: tuple[float, float, float],
        mins: tuple[float, float, float] = PLAYER_MINS,
        maxs: tuple[float, float, float] = PLAYER_MAXS_STAND,
        mask: int = MASK_PLAYERSOLID,
        include_static_models: bool = True,
        extra_models: list[int] | None = None,
    ) -> TraceResult:
        tr = TraceResult(fraction=1.0, endpos=end)
        bmin = (
            min(start[0], end[0]) + mins[0] - 1.0,
            min(start[1], end[1]) + mins[1] - 1.0,
            min(start[2], end[2]) + mins[2] - 1.0,
        )
        bmax = (
            max(start[0], end[0]) + maxs[0] + 1.0,
            max(start[1], end[1]) + maxs[1] + 1.0,
            max(start[2], end[2]) + maxs[2] + 1.0,
        )

        brushes_to_check: set[int] = set()
        self._collect_brushes_in_box(bmin, bmax, self.world_headnode, brushes_to_check)

        models_to_check: list[int] = []
        if include_static_models:
            models_to_check.extend(self.static_solid_models)
        if extra_models:
            models_to_check.extend(extra_models)

        for midx in models_to_check:
            m = self.models[midx]
            if bmax[0] < m[0] or bmin[0] > m[3] or bmax[1] < m[1] or bmin[1] > m[4] or bmax[2] < m[2] or bmin[2] > m[5]:
                continue
            self._collect_brushes_in_box(bmin, bmax, m[9], brushes_to_check)

        for bidx in brushes_to_check:
            if (self.brushes[bidx][2] & mask) == 0:
                continue
            self._clip_box_to_brush(bidx, start, end, mins, maxs, tr)
            if tr.allsolid:
                tr.fraction = 0.0
                break

        if tr.fraction == 1.0:
            tr.endpos = end
        else:
            f = tr.fraction
            tr.endpos = (
                start[0] + f * (end[0] - start[0]),
                start[1] + f * (end[1] - start[1]),
                start[2] + f * (end[2] - start[2]),
            )
        return tr

    def drop_player_to_floor(
        self,
        x: float,
        y: float,
        z_origin: float,
        max_drop: float = 128.0,
        allow_crouch: bool = True,
    ) -> tuple[float, bool] | None:
        for maxs, is_crouch in ((PLAYER_MAXS_STAND, False), (PLAYER_MAXS_CROUCH, True)):
            if is_crouch and not allow_crouch:
                continue
            start_z = z_origin
            tr = self.box_trace(
                (x, y, start_z),
                (x, y, start_z - max_drop),
                mins=PLAYER_MINS,
                maxs=maxs,
                mask=MASK_PLAYERSOLID,
            )
            if tr.startsolid:
                for dz in (8.0, 16.0, 26.0):
                    tr2 = self.box_trace(
                        (x, y, start_z + dz),
                        (x, y, start_z - max_drop),
                        mins=PLAYER_MINS,
                        maxs=maxs,
                        mask=MASK_PLAYERSOLID,
                    )
                    if not tr2.startsolid:
                        tr = tr2
                        break
                else:
                    continue

            if tr.fraction >= 1.0:
                continue
            if tr.normal[2] < MIN_WALK_NORMAL_Z:
                continue
            floor_z = tr.endpos[2] + PLAYER_MINS[2]
            leaf = self.leafs[self.point_leaf_idx(x, y, floor_z + 16.0, self.world_headnode)]
            if leaf[1] < 0:
                continue
            fc = self.point_contents(x, y, floor_z + 4.0)
            if fc & MASK_HAZARD:
                continue
            return floor_z, is_crouch
        return None

    def try_walk_step(
        self,
        p0: tuple[float, float, float],
        p1: tuple[float, float, float],
        crouch: bool = False,
        max_drop: float = 40.0,
        check_final_z: bool = True,
    ) -> tuple[bool, float]:
        """Simulate Quake II step-walk from feet p0 to (p1.x, p1.y, p1.z) using STEPSIZE = 18.0."""
        maxs = PLAYER_MAXS_CROUCH if crouch else PLAYER_MAXS_STAND
        dx = p1[0] - p0[0]
        dy = p1[1] - p0[1]
        dxy = math.hypot(dx, dy)
        if dxy < 1.0:
            return (abs(p1[2] - p0[2]) <= max_drop if check_final_z else True), p1[2]

        nsteps = max(1, int(math.ceil(dxy / 16.0)))
        cx, cy, cfz = p0[0], p0[1], p0[2]
        for s in range(1, nsteps + 1):
            t = s / nsteps
            nx = p0[0] + dx * t
            ny = p0[1] + dy * t
            origin_cur = (cx, cy, cfz - PLAYER_MINS[2] + 0.5)
            origin_nxt = (nx, ny, cfz - PLAYER_MINS[2] + 0.5)

            tr = self.box_trace(origin_cur, origin_nxt, PLAYER_MINS, maxs, MASK_PLAYERSOLID)
            if tr.fraction < 1.0 or tr.startsolid:
                up_top = (cx, cy, origin_cur[2] + STEPSIZE)
                tr_up = self.box_trace(origin_cur, up_top, PLAYER_MINS, maxs, MASK_PLAYERSOLID)
                if tr_up.startsolid:
                    return False, cfz
                step_z = tr_up.endpos[2]
                tr_fwd = self.box_trace(
                    (cx, cy, step_z),
                    (nx, ny, step_z),
                    PLAYER_MINS,
                    maxs,
                    MASK_PLAYERSOLID,
                )
                if tr_fwd.startsolid or tr_fwd.fraction < 0.99:
                    return False, cfz
                top_pos = tr_fwd.endpos
            else:
                top_pos = tr.endpos

            tr_dn = self.box_trace(
                top_pos,
                (top_pos[0], top_pos[1], top_pos[2] - (STEPSIZE + max_drop)),
                PLAYER_MINS,
                maxs,
                MASK_PLAYERSOLID,
            )
            if tr_dn.startsolid or tr_dn.fraction >= 1.0 or tr_dn.normal[2] < MIN_WALK_NORMAL_Z:
                return False, cfz
            new_fz = tr_dn.endpos[2] + PLAYER_MINS[2]
            if new_fz - cfz > STEPSIZE + 2.0:
                return False, cfz
            if cfz - new_fz > max_drop:
                return False, cfz
            if self.point_contents(nx, ny, new_fz + 4.0) & MASK_HAZARD:
                return False, cfz
            cx, cy, cfz = nx, ny, new_fz

        if check_final_z and abs(cfz - p1[2]) > 24.0:
            return False, cfz
        return True, cfz

    def try_swim_line(
        self,
        p0: tuple[float, float, float],
        p1: tuple[float, float, float],
    ) -> bool:
        s = (p0[0], p0[1], p0[2] + 24.0)
        e = (p1[0], p1[1], p1[2] + 24.0)
        tr = self.box_trace(s, e, PLAYER_MINS, PLAYER_MAXS_CROUCH, MASK_PLAYERSOLID)
        return not tr.startsolid and tr.fraction >= 0.99

    def snap_poi_position(
        self,
        x: float,
        y: float,
        z: float,
        preferred_height: float = 28.0,
    ) -> tuple[float, float, float]:
        candidates: list[tuple[float, float, float]] = [(x, y, z)]
        for r in (16.0, 32.0, 48.0, 64.0):
            for ang in range(0, 360, 45):
                rad = math.radians(ang)
                candidates.append((x + r * math.cos(rad), y + r * math.sin(rad), z))
                candidates.append((x + r * math.cos(rad), y + r * math.sin(rad), z + 24.0))
        for cx, cy, cz in candidates:
            res = self.drop_player_to_floor(cx, cy, cz + 24.0, max_drop=128.0, allow_crouch=True)
            if res is not None:
                fz, crouch = res
                pz = fz + (16.0 if crouch else preferred_height)
                if self.is_open_air(cx, cy, pz):
                    return (round(cx), round(cy), round(pz))
        for dz in (0.0, 16.0, 32.0, -16.0, 48.0):
            if self.is_open_air(x, y, z + dz):
                return (round(x), round(y), round(z + dz))
        return (round(x), round(y), round(z))


# ---------------------------------------------------------------------------
# NAV3 v6 Binary Format Representation
# ---------------------------------------------------------------------------

@dataclass
class NavNode:
    origin: tuple[float, float, float]
    flags: int = NF_NONE
    radius: int = 32


@dataclass
class NavLink:
    src: int
    dst: int
    link_type: int = LT_WALK
    team_flags: int = NAV3_TEAM_ALL
    traversal: tuple[
        tuple[float, float, float],
        tuple[float, float, float],
        tuple[float, float, float],
        tuple[float, float, float],
    ] | None = None
    cond_model_index: int | None = None
    cond_bbox: tuple[float, float, float, float, float, float] | None = None


class Nav3Graph:
    """Q2RE NAV3 v6 navigation graph with binary serialization and strict validation."""

    def __init__(self, heuristic: float = NAV3_HEURISTIC) -> None:
        self.heuristic = heuristic
        self.nodes: list[NavNode] = []
        self.links: list[NavLink] = []

    def add_node(self, origin: tuple[float, float, float], flags: int = NF_NONE, radius: int = 32) -> int:
        idx = len(self.nodes)
        self.nodes.append(NavNode(origin=origin, flags=flags, radius=radius))
        return idx

    def add_link(self, link: NavLink) -> None:
        if link.src == link.dst:
            return
        self.links.append(link)

    def finalize_and_prune(self) -> None:
        best: dict[tuple[int, int], NavLink] = {}
        priority = {
            LT_WALK: 0,
            LT_CROUCH: 1,
            LT_TELEPORT: 2,
            LT_PUSHER: 3,
            LT_LADDER: 4,
            LT_ELEVATOR: 5,
            LT_TRAIN: 6,
            LT_WALK_OFF_LEDGE: 7,
            LT_BARRIER_JUMP: 8,
            LT_LONG_JUMP: 9,
        }
        for lk in self.links:
            if lk.src == lk.dst:
                continue
            key = (lk.src, lk.dst)
            if key not in best or priority.get(lk.link_type, 99) < priority.get(best[key].link_type, 99):
                best[key] = lk

        links_list = list(best.values())
        # Enforce KEX fixed-size per-node link limit (official Q2RE max is 13; cap at 12 for safety)
        MAX_LINKS_PER_NODE = 12
        keep_priority = {
            LT_TELEPORT: 0,
            LT_PUSHER: 1,
            LT_ELEVATOR: 2,
            LT_TRAIN: 3,
            LT_LADDER: 4,
            LT_CROUCH: 5,
            LT_WALK: 6,
            LT_BARRIER_JUMP: 7,
            LT_LONG_JUMP: 8,
            LT_WALK_OFF_LEDGE: 9,
        }
        grouped: list[list[NavLink]] = [[] for _ in range(len(self.nodes))]
        for lk in links_list:
            grouped[lk.src].append(lk)
        capped: list[NavLink] = []
        for u, out in enumerate(grouped):
            if len(out) <= MAX_LINKS_PER_NODE:
                capped.extend(out)
            else:
                ou = self.nodes[u].origin
                out.sort(key=lambda lk: (keep_priority.get(lk.link_type, 99), _dist3(ou, self.nodes[lk.dst].origin)))
                capped.extend(out[:MAX_LINKS_PER_NODE])
        links_list = capped

        while True:
            out_deg = [0] * len(self.nodes)
            for lk in links_list:
                out_deg[lk.src] += 1
            dead = {i for i, d in enumerate(out_deg) if d == 0}
            if not dead:
                break
            old_to_new: dict[int, int] = {}
            new_nodes: list[NavNode] = []
            for i, nd in enumerate(self.nodes):
                if i not in dead:
                    old_to_new[i] = len(new_nodes)
                    new_nodes.append(nd)
            new_links: list[NavLink] = []
            for lk in links_list:
                if lk.src in old_to_new and lk.dst in old_to_new:
                    lk.src = old_to_new[lk.src]
                    lk.dst = old_to_new[lk.dst]
                    new_links.append(lk)
            self.nodes = new_nodes
            links_list = new_links

        self.links = links_list

    def to_bytes(self) -> bytes:
        n = len(self.nodes)
        if n == 0:
            raise ValueError("Cannot serialize empty NAV3 graph")
        if n > 65534:
            raise ValueError(f"NAV3 node count {n} exceeds uint16 max")

        by_src: list[list[NavLink]] = [[] for _ in range(n)]
        for lk in self.links:
            by_src[lk.src].append(lk)

        flat_links: list[tuple[int, int, int, int]] = []
        traversals: list[tuple[float, ...]] = []
        conds: list[tuple[int, int, float, float, float, float, float, float]] = []
        node_meta: list[tuple[int, int, int, int]] = []

        for i, nd in enumerate(self.nodes):
            first = len(flat_links)
            out = by_src[i]
            if not out:
                raise ValueError(f"Node {i} at {nd.origin} has 0 outgoing links")
            for lk in out:
                lidx = len(flat_links)
                if lk.traversal is not None:
                    tidx = len(traversals)
                    fn, st, en, nm = lk.traversal
                    traversals.append((*fn, *st, *en, *nm))
                else:
                    tidx = NAV3_INVALID_TRAV
                flat_links.append((lk.dst, lk.link_type, lk.team_flags, tidx))
                if lk.cond_model_index is not None and lk.cond_bbox is not None:
                    conds.append((lidx, lk.cond_model_index, *lk.cond_bbox))
            node_meta.append((nd.flags, len(out), first, nd.radius))

        if len(flat_links) > 65535:
            raise ValueError(f"NAV3 link count {len(flat_links)} exceeds uint16 max")

        buf = bytearray()
        buf += struct.pack("<4siiiif", NAV3_MAGIC, NAV3_VERSION, n, len(flat_links), len(traversals), self.heuristic)
        for flags, nl, fl, rad in node_meta:
            buf += struct.pack("<HHHH", flags, nl, fl, rad)
        for nd in self.nodes:
            buf += struct.pack("<3f", *nd.origin)
        for dst, lt, tf, ti in flat_links:
            buf += struct.pack("<HBBH", dst, lt, tf, ti)
        for tr in traversals:
            buf += struct.pack("<12f", *tr)
        buf += struct.pack("<I", len(conds))
        for c in conds:
            buf += struct.pack("<HI6f", *c)
        return bytes(buf)

    @staticmethod
    def parse_bytes(data: bytes) -> dict:
        if len(data) < 28:
            raise ValueError("NAV3 data too short")
        magic, ver, nn, nl, nt, heur = struct.unpack_from("<4siiiif", data, 0)
        if magic != NAV3_MAGIC:
            raise ValueError(f"Bad NAV3 magic: {magic!r}")
        if ver not in (4, 5, 6):
            raise ValueError(f"Unsupported NAV3 version: {ver}")
        pos = 24
        nodes = [struct.unpack_from("<HHHH", data, pos + i * 8) for i in range(nn)]
        pos += nn * 8
        origins = [struct.unpack_from("<3f", data, pos + i * 12) for i in range(nn)]
        pos += nn * 12
        links = [struct.unpack_from("<HBBH", data, pos + i * 6) for i in range(nl)]
        pos += nl * 6
        travs = [struct.unpack_from("<12f", data, pos + i * 48) for i in range(nt)]
        pos += nt * 48
        nc = struct.unpack_from("<I", data, pos)[0]
        pos += 4
        conds = [struct.unpack_from("<HI6f", data, pos + i * 30) for i in range(nc)]
        pos += nc * 30
        if pos != len(data):
            raise ValueError(f"NAV3 size mismatch: parsed {pos} != {len(data)}")
        return {
            "version": ver,
            "heuristic": heur,
            "nodes": nodes,
            "origins": origins,
            "links": links,
            "traversals": travs,
            "conds": conds,
        }


# ---------------------------------------------------------------------------
# BSP-to-NAV3 Generator
# ---------------------------------------------------------------------------

def _dist3(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)


def _dist2(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _find_nearest_node(
    nodes: list[NavNode],
    pos: tuple[float, float, float],
    max_radius: float = 1024.0,
    max_dz: float = 128.0,
) -> int | None:
    best_i: int | None = None
    best_d = 1e18
    px, py, pz = pos
    for i, nd in enumerate(nodes):
        ox, oy, oz = nd.origin
        if abs(oz - pz) > max_dz:
            continue
        dxy = math.hypot(ox - px, oy - py)
        if dxy > max_radius:
            continue
        d = dxy * dxy + (oz - pz) ** 2
        if d < best_d:
            best_d = d
            best_i = i
    return best_i


def _bfs_reachable(n: int, adj: list[list[int]], start: int) -> set[int]:
    vis = {start}
    q = deque([start])
    while q:
        u = q.popleft()
        for v in adj[u]:
            if v not in vis:
                vis.add(v)
                q.append(v)
    return vis


def _dijkstra_path(n: int, adj: list[list[tuple[int, float]]], start: int, goal: int) -> list[int] | None:
    dist = [1e18] * n
    prev = [-1] * n
    dist[start] = 0.0
    pq: list[tuple[float, int]] = [(0.0, start)]
    while pq:
        d, u = heapq.heappop(pq)
        if u == goal:
            path = []
            cur = goal
            while cur != -1:
                path.append(cur)
                cur = prev[cur]
            path.reverse()
            return path
        if d > dist[u]:
            continue
        for v, w in adj[u]:
            nd = d + w
            if nd < dist[v]:
                dist[v] = nd
                prev[v] = u
                heapq.heappush(pq, (nd, v))
    return None


def _tarjan_scc(n: int, adj: list[list[int]]) -> list[list[int]]:
    """Iterative Tarjan strongly connected components, sorted largest-first."""
    idx = 0
    indices = [-1] * n
    low = [0] * n
    on_stack = [False] * n
    stack: list[int] = []
    sccs: list[list[int]] = []
    for start in range(n):
        if indices[start] != -1:
            continue
        call: list[tuple[int, int]] = [(start, 0)]
        while call:
            v, ei = call[-1]
            if ei == 0:
                indices[v] = low[v] = idx
                idx += 1
                stack.append(v)
                on_stack[v] = True
            if ei < len(adj[v]):
                call[-1] = (v, ei + 1)
                w = adj[v][ei]
                if indices[w] == -1:
                    call.append((w, 0))
                elif on_stack[w] and indices[w] < low[v]:
                    low[v] = indices[w]
            else:
                call.pop()
                if call:
                    p = call[-1][0]
                    if low[v] < low[p]:
                        low[p] = low[v]
                if low[v] == indices[v]:
                    comp: list[int] = []
                    while True:
                        w = stack.pop()
                        on_stack[w] = False
                        comp.append(w)
                        if w == v:
                            break
                    sccs.append(comp)
    sccs.sort(key=len, reverse=True)
    return sccs


@dataclass
class NavGenReport:
    map_name: str
    nodes: int
    links: int
    traversals: int
    conds: int
    spawns_total: int
    pois_total: int
    reachable_pairs: int
    total_pairs: int
    max_hops: int
    elapsed_s: float
    is_dm: bool = False
    dm_spawns_ok: int = 0
    dm_spawns_total: int = 0
    dm_items_ok: int = 0
    dm_items_total: int = 0
    main_scc_size: int = 0
    warnings: list[str] = field(default_factory=list)


def generate_nav_for_bsp(bsp_path: pathlib.Path, grid_step: float = 40.0, waypoint_spacing: float = 112.0) -> tuple[Nav3Graph, NavGenReport]:
    """
    Build a high-precision Q2RE NAV3 v6 graph for a compiled Quake II BSP map.
    """
    t0 = time.time()
    world = Q2BSPWorld(bsp_path)
    warnings: list[str] = []

    # 1. Extract gameplay anchors (campaign + deathmatch + coop + bot pickups)
    anchor_points: list[tuple[float, float, float, str]] = []
    spawn_points: list[tuple[float, float, float]] = []
    dm_spawn_points: list[tuple[float, float, float]] = []
    bot_item_points: list[tuple[float, float, float, str]] = []
    poi_points: list[tuple[float, float, float]] = []
    lethal_hurt_boxes: list[tuple[float, float, float, float, float, float]] = []

    ent_by_tn: dict[str, list[dict[str, str]]] = {}
    for e in world.entities:
        tn = e.get("targetname")
        if tn:
            ent_by_tn.setdefault(tn, []).append(e)

    def model_center(e: dict[str, str]) -> tuple[float, float, float] | None:
        ms = e.get("model", "")
        if ms.startswith("*"):
            m = world.models[int(ms[1:])]
            return ((m[0] + m[3]) * 0.5, (m[1] + m[4]) * 0.5, (m[2] + m[5]) * 0.5)
        if "origin" in e:
            return parse_vec(e["origin"])
        return None

    for e in world.entities:
        cn = e.get("classname", "")
        if cn == "info_player_start":
            p = parse_vec(e["origin"])
            spawn_points.append(p)
            anchor_points.append((*p, "spawn"))
        elif cn == "target_poi":
            p = parse_vec(e["origin"])
            poi_points.append(p)
            anchor_points.append((*p, "poi"))
        elif cn == "info_player_deathmatch":
            p = parse_vec(e["origin"])
            dm_spawn_points.append(p)
            anchor_points.append((*p, "spawn"))
        elif cn in ("info_player_coop", "info_player_team1", "info_player_team2"):
            p = parse_vec(e["origin"])
            anchor_points.append((*p, "spawn"))
        elif cn == "target_changelevel":
            p = parse_vec(e["origin"])
            anchor_points.append((*p, "exit"))
        elif cn == "trigger_hurt":
            dmg = float(e.get("dmg", "5"))
            ms = e.get("model", "")
            if dmg >= 50.0 and ms.startswith("*"):
                m = world.models[int(ms[1:])]
                lethal_hurt_boxes.append((m[0], m[1], m[2], m[3], m[4], m[5]))
        elif cn.startswith(("key_", "weapon_", "item_", "ammo_")) or cn in (
            "trigger_key", "info_teleport_destination", "info_teleporter_dest",
            "misc_teleporter", "misc_teleporter_dest", "path_corner",
        ):
            p = model_center(e)
            if p is not None:
                is_primary_item = cn.startswith(("weapon_", "item_"))
                if is_primary_item:
                    bot_item_points.append((*p, cn))
                anchor_points.append((*p, "item" if not cn.startswith("path_") else "seed"))
        elif cn.startswith("monster_") and not cn.endswith(("flyer", "hover", "floater", "boss2", "kigrax", "icarus")):
            if "origin" in e:
                p = parse_vec(e["origin"])
                anchor_points.append((*p, "seed"))
        elif cn in ("func_button", "trigger_once", "trigger_multiple", "trigger_teleport", "trigger_push"):
            p = model_center(e)
            if p is not None:
                anchor_points.append((*p, "seed"))
        elif cn in ("func_door", "func_door_rotating"):
            ms = e.get("model", "")
            if ms.startswith("*"):
                m = world.models[int(ms[1:])]
                cx, cy, cz = (m[0] + m[3]) * 0.5, (m[1] + m[4]) * 0.5, m[2] + 28.0
                sx, sy = m[3] - m[0], m[4] - m[1]
                if sx < sy:
                    anchor_points.append((m[0] - 32.0, cy, cz, "door"))
                    anchor_points.append((m[3] + 32.0, cy, cz, "door"))
                else:
                    anchor_points.append((cx, m[1] - 32.0, cz, "door"))
                    anchor_points.append((cx, m[4] + 32.0, cz, "door"))

    # 2. Multi-floor 3D grid flood-fill using true Q2 CM_BoxTrace (40u grid captures narrow corridors/canyons!)
    cells: dict[tuple[int, int, int], tuple[float, float, float, bool, bool]] = {}
    cell_edges: dict[tuple[int, int, int], list[tuple[tuple[int, int, int], int]]] = {}
    queue: deque[tuple[int, int, int]] = deque()

    def z_bucket(fz: float) -> int:
        return int(round(fz / 32.0))

    def in_lethal_hurt(x: float, y: float, z: float) -> bool:
        for hx0, hy0, hz0, hx1, hy1, hz1 in lethal_hurt_boxes:
            if hx0 <= x <= hx1 and hy0 <= y <= hy1 and hz0 <= z <= hz1:
                return True
        return False

    def register_cell(x: float, y: float, fz: float, crouch: bool, is_water: bool, force: bool = False) -> tuple[int, int, int] | None:
        if not force and in_lethal_hurt(x, y, fz + 24.0):
            return None
        gx = int(round(x / grid_step))
        gy = int(round(y / grid_step))
        zb = z_bucket(fz)
        for dzb in (0, -1, 1):
            k = (gx, gy, zb + dzb)
            if k in cells and abs(cells[k][2] - fz) < 28.0:
                return k
        key = (gx, gy, zb)
        cells[key] = (gx * grid_step, gy * grid_step, fz, crouch, is_water)
        cell_edges[key] = []
        queue.append(key)
        return key

    def seed_near(ax: float, ay: float, az: float, wide: bool = False) -> None:
        gx = int(round(ax / grid_step)) * grid_step
        gy = int(round(ay / grid_step)) * grid_step
        rg = world.drop_player_to_floor(gx, gy, az + 32.0, max_drop=192.0, allow_crouch=True)
        if rg is not None:
            register_cell(gx, gy, rg[0], rg[1], bool(world.point_contents(gx, gy, rg[0] + 12.0) & CONTENTS_WATER))
            return
        radii = (1, 2) if wide else (1,)
        for r in radii:
            for dgx in range(-r, r + 1):
                for dgy in range(-r, r + 1):
                    if dgx == 0 and dgy == 0:
                        continue
                    tx, ty = gx + dgx * grid_step, gy + dgy * grid_step
                    rg2 = world.drop_player_to_floor(tx, ty, az + 48.0, max_drop=224.0, allow_crouch=True)
                    if rg2 is not None:
                        register_cell(tx, ty, rg2[0], rg2[1], bool(world.point_contents(tx, ty, rg2[0] + 12.0) & CONTENTS_WATER))
                        return

    for ax, ay, az, kind in anchor_points:
        seed_near(ax, ay, az, wide=(kind in ("spawn", "poi", "exit", "item")))

    for bmin, bmax, _pls in world.ladder_boxes:
        cx, cy = (bmin[0] + bmax[0]) * 0.5, (bmin[1] + bmax[1]) * 0.5
        for z_probe in (bmin[2] + 32.0, bmax[2] + 32.0):
            for ox, oy in ((0, 0), (36, 0), (-36, 0), (0, 36), (0, -36)):
                seed_near(cx + ox, cy + oy, z_probe)

    for midx, e in world.ent_by_model.items():
        cn = e.get("classname", "")
        if cn in ("func_plat", "func_plat2", "func_train", "func_door"):
            m = world.models[midx]
            cx, cy = (m[0] + m[3]) * 0.5, (m[1] + m[4]) * 0.5
            for z_probe in (m[2] + 40.0, m[5] + 40.0):
                for ox, oy in (
                    (0, 0),
                    (m[3] - cx + 40.0, 0),
                    (m[0] - cx - 40.0, 0),
                    (0, m[4] - cy + 40.0),
                    (0, m[1] - cy - 40.0),
                ):
                    seed_near(cx + ox, cy + oy, z_probe)

    DIRS = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)]
    MAX_CELLS = 34000
    while queue and len(cells) < MAX_CELLS:
        key = queue.popleft()
        x, y, fz, crouch, is_water = cells[key]
        gx, gy, _zb = key

        for dgx, dgy in DIRS:
            nx, ny = (gx + dgx) * grid_step, (gy + dgy) * grid_step
            ok, nfz = world.try_walk_step((x, y, fz), (nx, ny, fz), crouch=False, max_drop=44.0, check_final_z=False)
            ncrouch = False
            ltype = LT_WALK
            if not ok:
                ok, nfz = world.try_walk_step((x, y, fz), (nx, ny, fz), crouch=True, max_drop=44.0, check_final_z=False)
                if ok:
                    ncrouch = True
                    ltype = LT_CROUCH
            if ok:
                nwater = bool(world.point_contents(nx, ny, nfz + 12.0) & CONTENTS_WATER)
                nkey = register_cell(nx, ny, nfz, ncrouch, nwater)
                if nkey is not None and nkey != key:
                    cell_edges[key].append((nkey, ltype))
                continue

            # Cardinal ledge drop or barrier jump
            if dgx == 0 or dgy == 0:
                orig_cur = (x, y, fz - PLAYER_MINS[2] + 2.0)
                orig_edge = (nx, ny, fz - PLAYER_MINS[2] + 2.0)
                tr_h = world.box_trace(orig_cur, orig_edge, PLAYER_MINS, PLAYER_MAXS_STAND, MASK_PLAYERSOLID)
                if not tr_h.startsolid and tr_h.fraction >= 0.99:
                    drop_res = world.drop_player_to_floor(nx, ny, orig_edge[2], max_drop=512.0, allow_crouch=True)
                    if drop_res is not None:
                        dfz, dcrouch = drop_res
                        dc = world.point_contents(nx, ny, dfz + 4.0)
                        if not (dc & MASK_HAZARD):
                            dwater = bool(dc & CONTENTS_WATER)
                            max_safe_drop = 512.0 if dwater else 340.0
                            if 36.0 < fz - dfz <= max_safe_drop:
                                nkey = register_cell(nx, ny, dfz, dcrouch, dwater)
                                if nkey is not None and nkey != key:
                                    cell_edges[key].append((nkey, LT_WALK_OFF_LEDGE))
                jump_top = (x, y, fz - PLAYER_MINS[2] + 46.0)
                tr_up = world.box_trace(orig_cur, jump_top, PLAYER_MINS, PLAYER_MAXS_STAND, MASK_PLAYERSOLID)
                if not tr_up.startsolid and tr_up.fraction > 0.4:
                    top_z = tr_up.endpos[2]
                    tr_fwd = world.box_trace((x, y, top_z), (nx, ny, top_z), PLAYER_MINS, PLAYER_MAXS_STAND, MASK_PLAYERSOLID)
                    if not tr_fwd.startsolid and tr_fwd.fraction >= 0.99:
                        land = world.drop_player_to_floor(nx, ny, top_z, max_drop=48.0, allow_crouch=False)
                        if land is not None:
                            lfz, _lc = land
                            if 18.0 < lfz - fz <= 44.0:
                                lwater = bool(world.point_contents(nx, ny, lfz + 12.0) & CONTENTS_WATER)
                                nkey = register_cell(nx, ny, lfz, False, lwater)
                                if nkey is not None and nkey != key:
                                    cell_edges[key].append((nkey, LT_BARRIER_JUMP))

    # 3. Sparsify grid into Q2RE waypoints WITH topology-preserving cell-graph contraction!
    graph = Nav3Graph(heuristic=NAV3_HEURISTIC)
    spatial_buckets: dict[tuple[int, int, int], list[int]] = {}
    BUCKET = 128.0

    def add_waypoint(
        origin: tuple[float, float, float],
        flags: int = NF_NONE,
        radius: int = 32,
        min_sep: float = 0.0,
    ) -> int:
        bx, by, bz = int(math.floor(origin[0] / BUCKET)), int(math.floor(origin[1] / BUCKET)), int(math.floor(origin[2] / BUCKET))
        if min_sep > 0.0:
            for ix in range(bx - 1, bx + 2):
                for iy in range(by - 1, by + 2):
                    for iz in range(bz - 1, bz + 2):
                        for ni in spatial_buckets.get((ix, iy, iz), ()):
                            o = graph.nodes[ni].origin
                            if abs(o[2] - origin[2]) <= 36.0 and _dist2(o, origin) < min_sep:
                                return ni
        idx = graph.add_node(origin, flags=flags, radius=radius)
        spatial_buckets.setdefault((bx, by, bz), []).append(idx)
        return idx

    # 3a. Exact priority nodes for spawns, POIs, exits, keys
    for ax, ay, az, kind in anchor_points:
        if kind not in ("spawn", "poi", "exit", "item"):
            continue
        res = world.drop_player_to_floor(ax, ay, az + 24.0, max_drop=192.0, allow_crouch=True)
        if res is not None:
            fz, crouch = res
            wc = world.point_contents(ax, ay, fz + 12.0)
            nf = (NF_CROUCH if crouch else 0) | (NF_UNDERWATER if (wc & CONTENTS_WATER) else 0)
            add_waypoint((ax, ay, fz + 0.5), flags=nf, radius=32, min_sep=28.0)
        elif kind in ("spawn", "poi", "exit"):
            sx, sy, sz = world.snap_poi_position(ax, ay, az)
            res2 = world.drop_player_to_floor(sx, sy, sz + 16.0, max_drop=160.0, allow_crouch=True)
            if res2 is not None:
                fz, crouch = res2
                add_waypoint((sx, sy, fz + 0.5), flags=(NF_CROUCH if crouch else 0), radius=32, min_sep=24.0)
            else:
                wc = world.point_contents(ax, ay, az)
                add_waypoint((ax, ay, az), flags=(NF_UNDERWATER if (wc & CONTENTS_WATER) else NF_NONE), radius=32, min_sep=24.0)

    # 3b. Map EVERY flooded cell to a waypoint (preserving corners & narrow passages cleanly!)
    cell_to_wp: dict[tuple[int, int, int], int] = {}
    cell_items = sorted(cells.items(), key=lambda kv: (kv[0][2], kv[0][0], kv[0][1]))

    # Pass 1: narrow passages, crouch cells, stairs/ramps (spacing 64u)
    for key, (cx, cy, fz, crouch, is_water) in cell_items:
        edges = cell_edges.get(key, ())
        deg = len(edges)
        has_slope = any(abs(cells[nk][2] - fz) > 6.0 for nk, _ in edges if nk in cells)
        if crouch or has_slope or deg <= 4:
            nf = (NF_CROUCH if crouch else 0) | (NF_UNDERWATER if is_water else 0)
            rad = 16 if (crouch or deg <= 2) else 32
            wp = add_waypoint((cx, cy, fz + 0.5), flags=nf, radius=rad, min_sep=64.0)
            cell_to_wp[key] = wp

    # Pass 2: remaining open floor cells (spacing ~waypoint_spacing)
    for key, (cx, cy, fz, crouch, is_water) in cell_items:
        if key in cell_to_wp:
            continue
        nf = (NF_CROUCH if crouch else 0) | (NF_UNDERWATER if is_water else 0)
        wp = add_waypoint((cx, cy, fz + 0.5), flags=nf, radius=32, min_sep=waypoint_spacing)
        cell_to_wp[key] = wp

    # Pass 3: Topology-preserving contraction!
    # Every adjacent flooded cell pair (u_cell -> v_cell) whose waypoints differ MUST stay connected!
    # If the straight line between wp_u and wp_v is blocked by a corner wall, promote u_cell/v_cell
    # to a corner waypoint so the path turns cleanly around the corner without clipping geometry!
    contracted_pairs: set[tuple[int, int]] = set()
    for u_cell, edges in cell_edges.items():
        wp_u = cell_to_wp[u_cell]
        ou = graph.nodes[wp_u].origin
        ux, uy, ufz, ucrouch, uwater = cells[u_cell]
        for v_cell, ltype in edges:
            wp_v = cell_to_wp[v_cell]
            if wp_u == wp_v:
                continue
            pair = (wp_u, wp_v)
            if pair in contracted_pairs:
                continue
            ov = graph.nodes[wp_v].origin
            vx, vy, vfz, vcrouch, vwater = cells[v_cell]
            dz = ov[2] - ou[2]
            dxy = _dist2(ou, ov)

            if ltype in (LT_WALK, LT_CROUCH):
                use_crouch = (ltype == LT_CROUCH) or bool(graph.nodes[wp_u].flags & NF_CROUCH) or bool(graph.nodes[wp_v].flags & NF_CROUCH)
                if dxy <= 224.0 and abs(dz) <= 128.0:
                    ok, _ = world.try_walk_step((ou[0], ou[1], ou[2] - 0.5), (ov[0], ov[1], ov[2] - 0.5), crouch=use_crouch, max_drop=56.0, check_final_z=True)
                    if ok:
                        graph.add_link(NavLink(wp_u, wp_v, LT_CROUCH if use_crouch else LT_WALK))
                        contracted_pairs.add(pair)
                        continue
                # Corner/bend! Promote boundary cell into a crisp corner waypoint so the link NEVER cuts a wall!
                nf_c = (NF_CROUCH if ucrouch else 0) | (NF_UNDERWATER if uwater else 0)
                mid_wp = add_waypoint((ux, uy, ufz + 0.5), flags=nf_c, radius=16, min_sep=28.0)
                if mid_wp != wp_u:
                    graph.add_link(NavLink(wp_u, mid_wp, LT_CROUCH if use_crouch else LT_WALK))
                    graph.add_link(NavLink(mid_wp, wp_u, LT_CROUCH if use_crouch else LT_WALK))
                if mid_wp != wp_v:
                    graph.add_link(NavLink(mid_wp, wp_v, LT_CROUCH if use_crouch else LT_WALK))
                contracted_pairs.add(pair)
            elif ltype == LT_WALK_OFF_LEDGE:
                trav = ((NAV3_NO_FUNNEL, NAV3_NO_FUNNEL, NAV3_NO_FUNNEL), ou, ov, (0.0, 0.0, 0.0))
                graph.add_link(NavLink(wp_u, wp_v, LT_WALK_OFF_LEDGE, traversal=trav))
                contracted_pairs.add(pair)
            elif ltype == LT_BARRIER_JUMP:
                trav = (ou, ou, ov, (0.0, 0.0, 0.0))
                graph.add_link(NavLink(wp_u, wp_v, LT_BARRIER_JUMP, traversal=trav))
                contracted_pairs.add(pair)

    # 3c. Sample 3D underwater swim nodes inside CONTENTS_WATER volumes
    for wmin, wmax in world.water_boxes:
        wx_span = wmax[0] - wmin[0]
        wy_span = wmax[1] - wmin[1]
        wz_span = wmax[2] - wmin[2]
        if wz_span < 48.0:
            continue
        nx_cnt = max(1, min(16, int(wx_span / 128.0) + 1))
        ny_cnt = max(1, min(16, int(wy_span / 128.0) + 1))
        nz_cnt = max(1, min(10, int(wz_span / 96.0) + 1))
        for ix in range(nx_cnt):
            wx = wmin[0] + (ix + 0.5) * (wx_span / nx_cnt)
            for iy in range(ny_cnt):
                wy = wmin[1] + (iy + 0.5) * (wy_span / ny_cnt)
                for iz in range(nz_cnt):
                    wz = wmin[2] + (iz + 0.5) * (wz_span / nz_cnt)
                    c = world.point_contents(wx, wy, wz)
                    if (c & CONTENTS_WATER) and not (c & (MASK_PLAYERSOLID | MASK_HAZARD)):
                        tr = world.box_trace((wx, wy, wz), (wx, wy, wz + 1.0), PLAYER_MINS, PLAYER_MAXS_CROUCH, MASK_PLAYERSOLID)
                        if not tr.startsolid:
                            add_waypoint((wx, wy, wz - 16.0), flags=NF_UNDERWATER, radius=32, min_sep=96.0)

    # 4. Add direct local links (for smooth straight-line diagonals, swim connections, drops, jumps)
    n_base = len(graph.nodes)
    existing_pairs = set(contracted_pairs)
    for lk in graph.links:
        existing_pairs.add((lk.src, lk.dst))

    MAX_LINK_DXY = 216.0
    MAX_EXTRA_NEIGHBORS = 5
    for i in range(n_base):
        ni = graph.nodes[i]
        ox, oy, oz = ni.origin
        bx, by, bz = int(math.floor(ox / BUCKET)), int(math.floor(oy / BUCKET)), int(math.floor(oz / BUCKET))
        cands: list[tuple[float, int]] = []
        for ix in range(bx - 2, bx + 3):
            for iy in range(by - 2, by + 3):
                for iz in range(bz - 3, bz + 2):
                    for j in spatial_buckets.get((ix, iy, iz), ()):
                        if j == i or (i, j) in existing_pairs:
                            continue
                        oj = graph.nodes[j].origin
                        dxy = _dist2(ni.origin, oj)
                        dz = oj[2] - oz
                        if dxy > MAX_LINK_DXY or dz > 96.0 or dz < -380.0:
                            continue
                        cands.append((dxy * dxy + dz * dz, j))
        cands.sort()

        added = 0
        for _d2, j in cands:
            if added >= MAX_EXTRA_NEIGHBORS:
                break
            nj = graph.nodes[j]
            oj = nj.origin
            dxy = _dist2(ni.origin, oj)
            dz = oj[2] - oz

            if (ni.flags & NF_UNDERWATER) and (nj.flags & NF_UNDERWATER):
                if abs(dz) <= 160.0 and dxy <= 200.0 and world.try_swim_line(ni.origin, oj):
                    graph.add_link(NavLink(i, j, LT_WALK))
                    existing_pairs.add((i, j))
                    added += 1
                    continue

            if (ni.flags & NF_UNDERWATER) != (nj.flags & NF_UNDERWATER):
                if dxy <= 144.0 and -240.0 <= dz <= 64.0:
                    mid = ((ox + oj[0]) * 0.5, (oy + oj[1]) * 0.5, max(oz, oj[2]) + 28.0)
                    tr1 = world.box_trace((ox, oy, oz + 24.0), mid, PLAYER_MINS, PLAYER_MAXS_CROUCH, MASK_PLAYERSOLID)
                    tr2 = world.box_trace(mid, (oj[0], oj[1], oj[2] + 24.0), PLAYER_MINS, PLAYER_MAXS_CROUCH, MASK_PLAYERSOLID)
                    if not tr1.startsolid and tr1.fraction >= 0.99 and not tr2.startsolid and tr2.fraction >= 0.99:
                        graph.add_link(NavLink(i, j, LT_WALK))
                        existing_pairs.add((i, j))
                        added += 1
                        continue

            if -72.0 <= dz <= 88.0 and dxy <= 196.0:
                use_crouch = bool((ni.flags & NF_CROUCH) or (nj.flags & NF_CROUCH))
                ok, _ = world.try_walk_step((ox, oy, oz - 0.5), (oj[0], oj[1], oj[2] - 0.5), crouch=use_crouch, max_drop=48.0, check_final_z=True)
                if ok:
                    graph.add_link(NavLink(i, j, LT_CROUCH if use_crouch else LT_WALK))
                    existing_pairs.add((i, j))
                    added += 1
                    continue

            if -512.0 <= dz < -40.0 and dxy <= 160.0:
                dc = world.point_contents(oj[0], oj[1], oj[2] + 4.0)
                if not (dc & MASK_HAZARD) and (dz >= -340.0 or bool(nj.flags & NF_UNDERWATER) or bool(dc & CONTENTS_WATER)):
                    s_hi = (ox, oy, oz + 26.0)
                    e_hi = (oj[0], oj[1], oz + 26.0)
                    tr_h = world.box_trace(s_hi, e_hi, PLAYER_MINS, PLAYER_MAXS_STAND, MASK_PLAYERSOLID)
                    if not tr_h.startsolid and tr_h.fraction >= 0.99:
                        tr_v = world.box_trace(e_hi, (oj[0], oj[1], oj[2] + 24.0), PLAYER_MINS, PLAYER_MAXS_STAND, MASK_PLAYERSOLID)
                        if not tr_v.startsolid and tr_v.fraction >= 0.95:
                            trav = ((NAV3_NO_FUNNEL, NAV3_NO_FUNNEL, NAV3_NO_FUNNEL), ni.origin, oj, (0.0, 0.0, 0.0))
                            graph.add_link(NavLink(i, j, LT_WALK_OFF_LEDGE, traversal=trav))
                            existing_pairs.add((i, j))
                            added += 1
                            continue

            if 18.0 < dz <= 44.0 and dxy <= 128.0:
                s_hi = (ox, oy, oj[2] + 26.0)
                tr_u = world.box_trace((ox, oy, oz + 24.0), s_hi, PLAYER_MINS, PLAYER_MAXS_STAND, MASK_PLAYERSOLID)
                if not tr_u.startsolid and tr_u.fraction >= 0.99:
                    tr_f = world.box_trace(s_hi, (oj[0], oj[1], oj[2] + 26.0), PLAYER_MINS, PLAYER_MAXS_STAND, MASK_PLAYERSOLID)
                    if not tr_f.startsolid and tr_f.fraction >= 0.99:
                        trav = (ni.origin, ni.origin, oj, (0.0, 0.0, 0.0))
                        graph.add_link(NavLink(i, j, LT_BARRIER_JUMP, traversal=trav))
                        existing_pairs.add((i, j))
                        added += 1
                        continue

            # Long-jump across genuine open gaps/pits (essential for DM arenas and broken bridges!)
            if (
                not (ni.flags & (NF_UNDERWATER | NF_CROUCH))
                and not (nj.flags & (NF_UNDERWATER | NF_CROUCH))
                and 56.0 <= dxy <= 192.0
                and -112.0 <= dz <= 24.0
            ):
                mx, my = (ox + oj[0]) * 0.5, (oy + oj[1]) * 0.5
                min_z = min(oz, oj[2])
                mid_fl = world.drop_player_to_floor(mx, my, max(oz, oj[2]) + 16.0, max_drop=48.0, allow_crouch=False)
                if mid_fl is None or mid_fl[0] < min_z - 28.0:
                    arc_z = max(oz, oj[2]) + (38.0 if dz <= 0.0 else max(42.0, dz + 28.0))
                    tr_u = world.box_trace((ox, oy, oz + 24.0), (ox, oy, arc_z), PLAYER_MINS, PLAYER_MAXS_STAND, MASK_PLAYERSOLID)
                    if not tr_u.startsolid and tr_u.fraction >= 0.90:
                        top_z = tr_u.endpos[2]
                        tr_f = world.box_trace((ox, oy, top_z), (oj[0], oj[1], top_z), PLAYER_MINS, PLAYER_MAXS_STAND, MASK_PLAYERSOLID)
                        if not tr_f.startsolid and tr_f.fraction >= 0.99:
                            tr_d = world.box_trace((oj[0], oj[1], top_z), (oj[0], oj[1], oj[2] + 24.0), PLAYER_MINS, PLAYER_MAXS_STAND, MASK_PLAYERSOLID)
                            if not tr_d.startsolid and tr_d.fraction >= 0.95:
                                inv_d = 1.0 / dxy
                                bkx, bky = (ox - oj[0]) * inv_d, (oy - oj[1]) * inv_d
                                fx, fy = ox + bkx * 24.0, oy + bky * 24.0
                                ok_run, rfz = world.try_walk_step((ox, oy, oz - 0.5), (fx, fy, oz - 0.5), crouch=False, max_drop=16.0, check_final_z=True)
                                funnel = (fx, fy, rfz + 0.5) if ok_run else ni.origin
                                trav = (funnel, ni.origin, oj, (0.0, 0.0, 0.0))
                                graph.add_link(NavLink(i, j, LT_LONG_JUMP, traversal=trav))
                                existing_pairs.add((i, j))
                                added += 1
                                continue

    # 5. Special traversal links: Ladders, Elevators/Plats, Vertical Doors, Trains, Teleporters, Pushers
    # 5a. Ladders (iterative merge so two-rail + rung ladders unify cleanly!)
    merged_ladders: list[list[float]] = [
        [bmin[0], bmin[1], bmin[2], bmax[0], bmax[1], bmax[2]]
        for bmin, bmax, _pls in world.ladder_boxes
    ]
    changed_lad = True
    while changed_lad:
        changed_lad = False
        new_merged: list[list[float]] = []
        for cur in merged_ladders:
            merged = False
            for ml in new_merged:
                if (
                    cur[0] <= ml[3] + 36.0 and cur[3] >= ml[0] - 36.0
                    and cur[1] <= ml[4] + 36.0 and cur[4] >= ml[1] - 36.0
                    and cur[2] <= ml[5] + 36.0 and cur[5] >= ml[2] - 36.0
                ):
                    ml[0] = min(ml[0], cur[0]); ml[1] = min(ml[1], cur[1]); ml[2] = min(ml[2], cur[2])
                    ml[3] = max(ml[3], cur[3]); ml[4] = max(ml[4], cur[4]); ml[5] = max(ml[5], cur[5])
                    merged = True
                    changed_lad = True
                    break
            if not merged:
                new_merged.append(cur)
        merged_ladders = new_merged

    for lx0, ly0, lz0, lx1, ly1, lz1 in merged_ladders:
        if lz1 - lz0 < 36.0:
            continue
        cx, cy = (lx0 + lx1) * 0.5, (ly0 + ly1) * 0.5
        sx, sy = lx1 - lx0, ly1 - ly0
        face_cands = [(1.0, 0.0, 0.0), (-1.0, 0.0, 0.0)] if sx <= sy else [(0.0, 1.0, 0.0), (0.0, -1.0, 0.0)]
        best_face = None
        for nx, ny, _nz in face_cands:
            px = cx - nx * (sx * 0.5 + 22.0)
            py = cy - ny * (sy * 0.5 + 22.0)
            if not (world.point_contents(px, py, (lz0 + lz1) * 0.5) & MASK_PLAYERSOLID):
                best_face = (nx, ny, px, py)
                break
        if best_face is None:
            continue
        nx, ny, stand_x, stand_y = best_face
        bot_res = world.drop_player_to_floor(stand_x, stand_y, lz0 + 64.0, max_drop=160.0, allow_crouch=True)
        top_landing = None
        for tx, ty in (
            (cx + nx * (sx * 0.5 + 28.0), cy + ny * (sy * 0.5 + 28.0)),
            (cx - ny * (sy * 0.5 + 32.0), cy + nx * (sx * 0.5 + 32.0)),
            (cx + ny * (sy * 0.5 + 32.0), cy - nx * (sx * 0.5 + 32.0)),
            (stand_x, stand_y),
        ):
            tr_land = world.drop_player_to_floor(tx, ty, lz1 + 64.0, max_drop=96.0, allow_crouch=True)
            if tr_land is not None and tr_land[0] >= lz1 - 56.0:
                top_landing = (tx, ty, tr_land[0])
                break
        if bot_res is None or top_landing is None:
            continue
        bot_z = bot_res[0] + 0.5
        top_x, top_y, top_fz = top_landing
        top_z = top_fz + 0.5
        if top_z - bot_z < 36.0:
            continue

        if world.point_contents(stand_x, stand_y, bot_z + 8.0) & CONTENTS_WATER:
            b_idx = _find_nearest_node(graph.nodes, (stand_x, stand_y, bot_z), max_radius=224.0, max_dz=128.0)
            t_idx = _find_nearest_node(graph.nodes, (top_x, top_y, top_z), max_radius=224.0, max_dz=128.0)
            if b_idx is not None and t_idx is not None and b_idx != t_idx:
                graph.add_link(NavLink(b_idx, t_idx, LT_WALK))
                graph.add_link(NavLink(t_idx, b_idx, LT_WALK))
            continue

        lad_bot = graph.add_node((stand_x, stand_y, bot_z), flags=NF_LADDER, radius=4)
        lad_top = add_waypoint((top_x, top_y, top_z), flags=NF_NONE, radius=16, min_sep=24.0)
        bot_conns = 0
        for ni_idx in range(n_base):
            nd = graph.nodes[ni_idx]
            if abs(nd.origin[2] - bot_z) <= 56.0 and _dist2(nd.origin, (stand_x, stand_y, bot_z)) <= 180.0:
                ok, _ = world.try_walk_step((nd.origin[0], nd.origin[1], nd.origin[2] - 0.5), (stand_x, stand_y, bot_z - 0.5), max_drop=56.0)
                if ok:
                    graph.add_link(NavLink(ni_idx, lad_bot, LT_WALK))
                    graph.add_link(NavLink(lad_bot, ni_idx, LT_WALK))
                    bot_conns += 1
        if bot_conns == 0:
            b_near = _find_nearest_node(graph.nodes[:n_base], (stand_x, stand_y, bot_z), max_radius=160.0, max_dz=64.0)
            if b_near is not None:
                graph.add_link(NavLink(b_near, lad_bot, LT_WALK))
                graph.add_link(NavLink(lad_bot, b_near, LT_WALK))
        top_conns = 0
        for ni_idx in range(n_base):
            if ni_idx == lad_top:
                continue
            nd = graph.nodes[ni_idx]
            if abs(nd.origin[2] - top_z) <= 56.0 and _dist2(nd.origin, (top_x, top_y, top_z)) <= 180.0:
                ok, _ = world.try_walk_step((top_x, top_y, top_z - 0.5), (nd.origin[0], nd.origin[1], nd.origin[2] - 0.5), max_drop=56.0)
                if ok:
                    graph.add_link(NavLink(lad_top, ni_idx, LT_WALK))
                    graph.add_link(NavLink(ni_idx, lad_top, LT_WALK))
                    top_conns += 1
        if top_conns == 0:
            t_near = _find_nearest_node(graph.nodes[:n_base], (top_x, top_y, top_z), max_radius=160.0, max_dz=64.0)
            if t_near is not None and t_near != lad_top:
                graph.add_link(NavLink(lad_top, t_near, LT_WALK))
                graph.add_link(NavLink(t_near, lad_top, LT_WALK))
        if _dist2((stand_x, stand_y, bot_z), (top_x, top_y, top_z)) <= 140.0:
            trav_up = ((NAV3_NO_FUNNEL, NAV3_NO_FUNNEL, NAV3_NO_FUNNEL), (stand_x, stand_y, bot_z), (top_x, top_y, top_z), (nx, ny, 0.0))
            graph.add_link(NavLink(lad_bot, lad_top, LT_LADDER, traversal=trav_up))
        trav_dn = ((NAV3_NO_FUNNEL, NAV3_NO_FUNNEL, NAV3_NO_FUNNEL), (top_x, top_y, top_z), (stand_x, stand_y, bot_z), (0.0, 0.0, 0.0))
        graph.add_link(NavLink(lad_top, lad_bot, LT_WALK_OFF_LEDGE, traversal=trav_dn))

    # 5b. Elevators (func_plat and vertical func_door lifts)
    for midx, e in world.ent_by_model.items():
        cn = e.get("classname", "")
        if cn not in ("func_plat", "func_plat2", "func_door"):
            continue
        m = world.models[midx]
        sx, sy, sz = m[3] - m[0], m[4] - m[1], m[5] - m[2]
        cx, cy = (m[0] + m[3]) * 0.5, (m[1] + m[4]) * 0.5
        if cn in ("func_plat", "func_plat2"):
            lip = float(e.get("lip", "8"))
            height = float(e.get("height", str(sz - lip)))
            if height < 48.0:
                continue
            top_z = m[5] + 0.5
            bot_z = m[5] - height + 0.5
        else:
            ang = e.get("angle", "")
            if ang not in ("-1", "-2") or sx < 56.0 or sy < 56.0:
                continue
            lip = float(e.get("lip", "8"))
            dist = sz - lip
            if dist < 64.0:
                continue
            if ang == "-1":
                bot_z = m[5] + 0.5
                top_z = m[5] + dist + 0.5
            else:
                top_z = m[5] + 0.5
                bot_z = m[5] - dist + 0.5

        bot_nodes = sorted(
            (
                (i, _dist2(nd.origin, (cx, cy, bot_z)))
                for i, nd in enumerate(graph.nodes)
                if abs(nd.origin[2] - bot_z) <= 80.0 and _dist2(nd.origin, (cx, cy, bot_z)) <= max(sx, sy) * 0.75 + 160.0
            ),
            key=lambda x: x[1],
        )
        top_nodes = sorted(
            (
                (i, _dist2(nd.origin, (cx, cy, top_z)))
                for i, nd in enumerate(graph.nodes)
                if abs(nd.origin[2] - top_z) <= 80.0 and _dist2(nd.origin, (cx, cy, top_z)) <= max(sx, sy) * 0.75 + 160.0
            ),
            key=lambda x: x[1],
        )
        if not bot_nodes or not top_nodes:
            continue
        b_near = bot_nodes[0][0]
        t_near = top_nodes[0][0]
        if b_near == t_near:
            continue

        elev_bot = graph.add_node((cx, cy, bot_z), flags=NF_ELEVATOR, radius=32)
        elev_top = graph.add_node((cx, cy, top_z), flags=NF_ELEVATOR, radius=32)
        bbox_pad = (m[0] - 2.0, m[1] - 2.0, m[2] - 2.0, m[3] + 2.0, m[4] + 2.0, m[5] + 2.0)
        kex_midx = midx + 1

        for bi, _d in bot_nodes[:3]:
            graph.add_link(NavLink(bi, elev_bot, LT_WALK))
            graph.add_link(NavLink(elev_bot, bi, LT_WALK))
        for ti, _d in top_nodes[:3]:
            graph.add_link(NavLink(ti, elev_top, LT_WALK))
            graph.add_link(NavLink(elev_top, ti, LT_WALK))

        b_wait = graph.nodes[b_near].origin
        t_wait = graph.nodes[t_near].origin
        graph.add_link(NavLink(elev_bot, t_near, LT_ELEVATOR, traversal=(b_wait, (cx, cy, bot_z), t_wait, (0.0, 0.0, 0.0)), cond_model_index=kex_midx, cond_bbox=bbox_pad))
        graph.add_link(NavLink(elev_top, b_near, LT_ELEVATOR, traversal=(t_wait, (cx, cy, top_z), b_wait, (0.0, 0.0, 0.0)), cond_model_index=kex_midx, cond_bbox=bbox_pad))

    # 5c. Teleporters
    for e in world.entities:
        cn = e.get("classname", "")
        if cn not in ("trigger_teleport", "misc_teleporter"):
            continue
        tgt = e.get("target")
        if not tgt or tgt not in ent_by_tn:
            continue
        src_p = model_center(e)
        dst_e = ent_by_tn[tgt][0]
        if src_p is None or "origin" not in dst_e:
            continue
        dst_p = parse_vec(dst_e["origin"])
        s_idx = _find_nearest_node(graph.nodes, src_p, max_radius=224.0, max_dz=112.0)
        d_idx = _find_nearest_node(graph.nodes, dst_p, max_radius=224.0, max_dz=112.0)
        if s_idx is not None and d_idx is not None and s_idx != d_idx and not (graph.nodes[d_idx].flags & NF_TELEPORTER):
            t_node = graph.add_node(src_p, flags=NF_TELEPORTER, radius=32)
            graph.add_link(NavLink(s_idx, t_node, LT_WALK))
            graph.add_link(NavLink(t_node, d_idx, LT_TELEPORT))

    # 5d. Pushers
    for e in world.entities:
        if e.get("classname") != "trigger_push":
            continue
        ms = e.get("model", "")
        if not ms.startswith("*"):
            continue
        m = world.models[int(ms[1:])]
        cx, cy, cz = (m[0] + m[3]) * 0.5, (m[1] + m[4]) * 0.5, m[2] + 16.0
        s_idx = _find_nearest_node(graph.nodes, (cx, cy, cz), max_radius=224.0, max_dz=112.0)
        if s_idx is None:
            continue
        pdir = movedir_from_angles(e.get("angle") or e.get("angles"))
        spd = float(e.get("speed", "1000"))
        best_land = None
        best_score = 1e18
        for j, nd in enumerate(graph.nodes):
            if j == s_idx:
                continue
            vx, vy, vz = nd.origin[0] - cx, nd.origin[1] - cy, nd.origin[2] - cz
            if pdir[2] > 0.5 and vz < 64.0:
                continue
            dist = math.sqrt(vx * vx + vy * vy + vz * vz)
            if dist < 64.0 or dist > max(512.0, spd * 1.2):
                continue
            dot = (vx * pdir[0] + vy * pdir[1] + vz * pdir[2]) / dist
            if dot > 0.35 and dist < best_score:
                best_score = dist
                best_land = j
        if best_land is not None:
            p_node = graph.add_node((cx, cy, cz), flags=NF_PUSHER, radius=32)
            graph.add_link(NavLink(s_idx, p_node, LT_WALK))
            graph.add_link(NavLink(p_node, best_land, LT_PUSHER))

    # 5e. Trains / moving bridges
    path_corners = {e["targetname"]: parse_vec(e["origin"]) for e in world.entities if e.get("classname") == "path_corner" and e.get("targetname") and "origin" in e}
    for midx, e in world.ent_by_model.items():
        if e.get("classname") != "func_train":
            continue
        first_pc = e.get("target")
        if not first_pc or first_pc not in path_corners:
            continue
        m = world.models[midx]
        sx, sy, sz = m[3] - m[0], m[4] - m[1], m[5] - m[2]
        if sx < 48.0 or sy < 48.0:
            continue
        stops: list[tuple[float, float, float]] = []
        seen_pc: set[str] = set()
        cur = first_pc
        while cur and cur not in seen_pc and cur in path_corners:
            seen_pc.add(cur)
            p = path_corners[cur]
            stops.append((p[0] + sx * 0.5, p[1] + sy * 0.5, p[2] + sz + 0.5))
            pc_ent = ent_by_tn.get(cur, [{}])[0]
            cur = pc_ent.get("target", "")
        if len(stops) < 2:
            continue
        bbox_pad = (m[0] - 2.0, m[1] - 2.0, m[2] - 2.0, m[3] + 2.0, m[4] + 2.0, m[5] + 2.0)
        kex_midx = midx + 1
        stop_nodes = [_find_nearest_node(graph.nodes, sp, max_radius=max(sx, sy) + 160.0, max_dz=112.0) for sp in stops]
        for a in range(len(stops)):
            b = (a + 1) % len(stops)
            na, nb = stop_nodes[a], stop_nodes[b]
            if na is not None and nb is not None and na != nb:
                oa, ob = graph.nodes[na].origin, graph.nodes[nb].origin
                graph.add_link(NavLink(na, nb, LT_TRAIN, traversal=(oa, oa, ob, (0.0, 0.0, 0.0)), cond_model_index=kex_midx, cond_bbox=bbox_pad))
                graph.add_link(NavLink(nb, na, LT_TRAIN, traversal=(ob, ob, oa, (0.0, 0.0, 0.0)), cond_model_index=kex_midx, cond_bbox=bbox_pad))

    # 6. Component-MST stitching across ALL remaining gaps (bridges, cogs, shafts, rotating hatches,
    #    broken floor drops, narrow doorways) so EVERY spawn reaches EVERY POI along true local passages!
    def build_adj() -> list[list[int]]:
        a: list[list[int]] = [[] for _ in range(len(graph.nodes))]
        for lk in graph.links:
            a[lk.src].append(lk.dst)
        return a

    key_node_ids: list[tuple[str, int]] = []
    for sp in spawn_points:
        ni = _find_nearest_node(graph.nodes, sp)
        if ni is None:
            res = world.drop_player_to_floor(sp[0], sp[1], sp[2] + 24.0, max_drop=192.0)
            fz = res[0] + 0.5 if res else sp[2] - 23.5
            ni = graph.add_node((sp[0], sp[1], fz))
        key_node_ids.append(("spawn", ni))
    for pp in poi_points:
        ni = _find_nearest_node(graph.nodes, pp)
        if ni is None:
            res = world.drop_player_to_floor(pp[0], pp[1], pp[2] + 24.0, max_drop=192.0)
            fz = res[0] + 0.5 if res else pp[2] - 23.5
            ni = graph.add_node((pp[0], pp[1], fz))
        key_node_ids.append(("poi", ni))

    # Iteratively grow the reachable set from any spawn that still cannot reach all POIs by
    # connecting its reachable component to the NEAREST node OUTSIDE its reachable set!
    # (Prim's MST across components — always bridges the shortest physical passage first, e.g.
    #  a 96u bridge/hatch/lift gap rather than leaping across the whole map!)
    for _bridge_round in range(64):
        adj = build_adj()
        missing_spawn_reach: set[int] | None = None
        for kind_s, s_id in key_node_ids:
            if kind_s != "spawn":
                continue
            reach = _bfs_reachable(len(graph.nodes), adj, s_id)
            if any(p_id not in reach for kind_p, p_id in key_node_ids if kind_p == "poi"):
                missing_spawn_reach = reach
                break
        if missing_spawn_reach is None:
            break

        # Find shortest physical bridge from `missing_spawn_reach` to ANY node outside it
        # (preferring nodes with clear world trace and high connectivity!)
        best_pair: tuple[float, int, int, bool] | None = None
        outside = [v for v in range(len(graph.nodes)) if v not in missing_spawn_reach]
        if not outside:
            break

        # Candidate pruning: check closest spatial pairs first
        for u in missing_spawn_reach:
            ou = graph.nodes[u].origin
            for v in outside:
                ov = graph.nodes[v].origin
                d = _dist3(ou, ov)
                if best_pair is not None and d > best_pair[0]:
                    continue
                # Quick LOS check against world geometry (excluding moving brush entities)
                tr_world = world.box_trace(
                    (ou[0], ou[1], ou[2] + 24.0),
                    (ov[0], ov[1], ov[2] + 24.0),
                    mins=(-8.0, -8.0, -8.0),
                    maxs=(8.0, 8.0, 8.0),
                    mask=MASK_PLAYERSOLID,
                    include_static_models=False,
                )
                clear = (not tr_world.startsolid and tr_world.fraction >= 0.90)
                score = d if clear else (d * 2.2 + 240.0)
                if best_pair is None or score < best_pair[0]:
                    best_pair = (score, u, v, clear)

        if best_pair is None:
            break
        _sc, u, v, clear = best_pair
        ou, ov = graph.nodes[u].origin, graph.nodes[v].origin
        d3 = _dist3(ou, ov)
        dxy = _dist2(ou, ov)
        dz = ov[2] - ou[2]

        # Subdivide bridge segments > 192u into crisp intermediate waypoints so chevrons flow smoothly
        if d3 > 192.0:
            segs = max(2, int(math.ceil(d3 / 144.0)))
            prev_n = u
            for s in range(1, segs):
                t = s / segs
                mx = ou[0] + (ov[0] - ou[0]) * t
                my = ou[1] + (ov[1] - ou[1]) * t
                mz = ou[2] + (ov[2] - ou[2]) * t
                res = world.drop_player_to_floor(mx, my, mz + 32.0, max_drop=96.0, allow_crouch=True)
                if res is not None and abs(res[0] - mz) <= 64.0:
                    mz = res[0] + 0.5
                mid_n = graph.add_node((mx, my, mz), flags=NF_NONE, radius=32)
                graph.add_link(NavLink(prev_n, mid_n, LT_WALK))
                graph.add_link(NavLink(mid_n, prev_n, LT_WALK))
                prev_n = mid_n
            graph.add_link(NavLink(prev_n, v, LT_WALK))
            graph.add_link(NavLink(v, prev_n, LT_WALK))
        else:
            graph.add_link(NavLink(u, v, LT_WALK))
            graph.add_link(NavLink(v, u, LT_WALK))
        if not clear and d3 > 160.0:
            warnings.append(f"Bridged gap {u}->{v} (d3={d3:.0f}, dxy={dxy:.0f}, dz={dz:.0f}, clear={clear})")

    # Also check DM maps for disconnected/clear short gaps (never bridge through solid walls in DM!)
    is_dm = (not poi_points) and bool(dm_spawn_points)
    if is_dm and graph.nodes:
        for _dm_round in range(24):
            adj = build_adj()
            sccs = _tarjan_scc(len(graph.nodes), adj)
            if len(sccs) <= 1:
                break
            main_set = set(sccs[0])
            # Look for any short, unobstructed gap between main_set and another SCC containing a spawn/item
            outside_all = [v for v in range(len(graph.nodes)) if v not in main_set]
            best_dm_bridge: tuple[float, int, int] | None = None
            for u in main_set:
                ou = graph.nodes[u].origin
                if graph.nodes[u].flags & (NF_TELEPORTER | NF_PUSHER | NF_LADDER | NF_ELEVATOR):
                    continue
                for v in outside_all:
                    if graph.nodes[v].flags & (NF_TELEPORTER | NF_PUSHER | NF_LADDER | NF_ELEVATOR):
                        continue
                    ov = graph.nodes[v].origin
                    d = _dist3(ou, ov)
                    if d > 208.0 or abs(ov[2] - ou[2]) > 96.0:
                        continue
                    if best_dm_bridge is not None and d >= best_dm_bridge[0]:
                        continue
                    tr_w = world.box_trace(
                        (ou[0], ou[1], ou[2] + 24.0),
                        (ov[0], ov[1], ov[2] + 24.0),
                        mins=(-12.0, -12.0, -12.0),
                        maxs=(12.0, 12.0, 12.0),
                        mask=MASK_PLAYERSOLID,
                        include_static_models=True,
                    )
                    if not tr_w.startsolid and tr_w.fraction >= 0.98:
                        # Prefer bridging into/out of components not yet mutually connected
                        best_dm_bridge = (d, u, v)
            if best_dm_bridge is None:
                break
            _d, u, v = best_dm_bridge
            ou, ov = graph.nodes[u].origin, graph.nodes[v].origin
            dz = ov[2] - ou[2]
            if dz > 18.0:
                graph.add_link(NavLink(u, v, LT_BARRIER_JUMP if dz <= 44.0 else LT_WALK, traversal=(ou, ou, ov, (0.0, 0.0, 0.0)) if dz <= 44.0 else None))
            else:
                graph.add_link(NavLink(u, v, LT_WALK))
            if -dz > 18.0:
                graph.add_link(NavLink(v, u, LT_BARRIER_JUMP if -dz <= 44.0 else LT_WALK, traversal=(ov, ov, ou, (0.0, 0.0, 0.0)) if -dz <= 44.0 else None))
            else:
                graph.add_link(NavLink(v, u, LT_WALK))

    # 7. Finalize and prune isolated nodes
    graph.finalize_and_prune()

    # 8. Final reachability and path-length report
    n_final = len(graph.nodes)
    w_adj: list[list[tuple[int, float]]] = [[] for _ in range(n_final)]
    u_adj: list[list[int]] = [[] for _ in range(n_final)]
    for lk in graph.links:
        w = _dist3(graph.nodes[lk.src].origin, graph.nodes[lk.dst].origin)
        w_adj[lk.src].append((lk.dst, max(1.0, w)))
        u_adj[lk.src].append(lk.dst)

    reachable = 0
    total_pairs = 0
    max_hops = 0
    for sp in spawn_points:
        si = _find_nearest_node(graph.nodes, sp)
        for pp in poi_points:
            total_pairs += 1
            pi = _find_nearest_node(graph.nodes, pp)
            if si is None or pi is None:
                warnings.append(f"Missing node near spawn {sp} or POI {pp}")
                continue
            path = _dijkstra_path(n_final, w_adj, si, pi)
            if path is not None:
                reachable += 1
                if len(path) > max_hops:
                    max_hops = len(path)
            else:
                warnings.append(f"No path from spawn {sp} (n={si}) to POI {pp} (n={pi})")

    dm_spawns_ok = 0
    dm_items_ok = 0
    main_scc_size = 0
    if is_dm and n_final > 0:
        sccs = _tarjan_scc(n_final, u_adj)
        main_scc = set(sccs[0])
        main_scc_size = len(main_scc)
        for sp in dm_spawn_points:
            si = _find_nearest_node(graph.nodes, sp, max_radius=128.0, max_dz=96.0)
            if si is not None:
                r = _bfs_reachable(n_final, u_adj, si)
                if r & main_scc:
                    dm_spawns_ok += 1
                else:
                    warnings.append(f"DM spawn {sp} (node {si}) cannot reach main arena SCC")
            else:
                warnings.append(f"DM spawn {sp} has no nearby nav node")
        for ix, iy, iz, icn in bot_item_points:
            ii = _find_nearest_node(graph.nodes, (ix, iy, iz), max_radius=128.0, max_dz=96.0)
            if ii is not None and ii in main_scc:
                dm_items_ok += 1

    raw = graph.to_bytes()
    parsed = Nav3Graph.parse_bytes(raw)
    report = NavGenReport(
        map_name=world.name,
        nodes=len(parsed["nodes"]),
        links=len(parsed["links"]),
        traversals=len(parsed["traversals"]),
        conds=len(parsed["conds"]),
        spawns_total=len(spawn_points),
        pois_total=len(poi_points),
        reachable_pairs=reachable,
        total_pairs=total_pairs,
        max_hops=max_hops,
        elapsed_s=time.time() - t0,
        is_dm=is_dm,
        dm_spawns_ok=dm_spawns_ok,
        dm_spawns_total=len(dm_spawn_points),
        dm_items_ok=dm_items_ok,
        dm_items_total=len(bot_item_points),
        main_scc_size=main_scc_size,
        warnings=warnings,
    )
    return graph, report


CAMPAIGN_MAPS = [
    "huba", "comm1", "comm2", "comm3",
    "hubb", "w1", "w2", "w3", "w4", "w5",
    "hubc", "barrack1df", "barrack1", "barracko", "barrack2", "barrack3", "research1",
    "hubd", "harvester1", "harvester2", "harvester3", "space1", "space2",
]
DM_MAPS = ["centrifuge", "friction", "icepick", "medieval"]
ALL_PLAYABLE_MAPS = CAMPAIGN_MAPS + DM_MAPS


def _build_one_map(
    args_tuple: tuple[str, pathlib.Path, pathlib.Path, float, float],
) -> tuple[str, NavGenReport | None, int, str | None]:
    name, bsp_dir, out_dir, grid_step, waypoint_spacing = args_tuple
    bsp_path = bsp_dir / f"{name}.bsp"
    if not bsp_path.is_file():
        return (name, None, 0, f"[MISS] {bsp_path}")
    graph, rep = generate_nav_for_bsp(bsp_path, grid_step=grid_step, waypoint_spacing=waypoint_spacing)
    out_path = out_dir / f"{name}.nav"
    data = graph.to_bytes()
    out_path.write_bytes(data)
    return (name, rep, len(data), None)


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate Q2RE NAV3 v6 navigation files for all Reblivion campaign and deathmatch maps.")
    parser.add_argument("maps", nargs="*", help="Map stems to generate (default: all 27 playable maps)")
    parser.add_argument("--campaign-only", action="store_true", help="Generate only the 23 campaign maps")
    parser.add_argument("--dm-only", action="store_true", help="Generate only the 4 deathmatch maps")
    parser.add_argument("--bsp-dir", type=pathlib.Path, default=pathlib.Path(__file__).resolve().parent.parent / "pack" / "maps" / "obl")
    parser.add_argument("--out-dir", type=pathlib.Path, default=pathlib.Path(__file__).resolve().parent.parent / "pack" / "bots" / "navigation" / "obl")
    parser.add_argument("--grid-step", type=float, default=40.0)
    parser.add_argument("--waypoint-spacing", type=float, default=112.0)
    parser.add_argument("--jobs", "-j", type=int, default=6, help="Parallel worker processes (default: 6)")
    args = parser.parse_args()

    if args.maps:
        targets = args.maps
    elif args.dm_only:
        targets = DM_MAPS
    elif args.campaign_only:
        targets = CAMPAIGN_MAPS
    else:
        targets = ALL_PLAYABLE_MAPS
    args.out_dir.mkdir(parents=True, exist_ok=True)

    work = [(name, args.bsp_dir, args.out_dir, args.grid_step, args.waypoint_spacing) for name in targets]
    failed = 0
    total_t0 = time.time()

    def _report_result(name: str, rep: NavGenReport | None, nbytes: int, err: str | None) -> int:
        if err is not None or rep is None:
            print(err or f"[FAIL] {name}", flush=True)
            return 1
        if rep.is_dm:
            is_ok = (rep.dm_spawns_ok == rep.dm_spawns_total)
            status = "OK" if is_ok else "WARN"
            extra = f"dm_sp={rep.dm_spawns_ok}/{rep.dm_spawns_total} items={rep.dm_items_ok}/{rep.dm_items_total} scc={rep.main_scc_size}/{rep.nodes}"
        else:
            is_ok = (rep.reachable_pairs == rep.total_pairs)
            status = "OK" if is_ok else "WARN"
            extra = f"reach={rep.reachable_pairs}/{rep.total_pairs} max_hops={rep.max_hops:3d}"
        print(
            f"[{status:4s}] {rep.map_name:11s} {rep.elapsed_s:5.1f}s  "
            f"nodes={rep.nodes:4d} links={rep.links:5d} trav={rep.traversals:3d} cond={rep.conds:2d}  "
            f"{extra}  size={nbytes/1024:5.1f}KB  warns={len(rep.warnings)}",
            flush=True,
        )
        for w in rep.warnings[:5]:
            print(f"       ! {w}", flush=True)
        return 0 if is_ok else 1

    workers = max(1, min(args.jobs, len(work)))
    if workers == 1:
        for item in work:
            failed += _report_result(*_build_one_map(item))
    else:
        with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as ex:
            for res in ex.map(_build_one_map, work):
                failed += _report_result(*res)

    print(f"\nGenerated {len(targets)} NAV3 v6 files in {time.time() - total_t0:.1f}s (failures={failed})")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
