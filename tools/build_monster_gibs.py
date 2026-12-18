"""Export Oblivion's damaged MD2 parts. Run with Python 3.10+, NumPy and Pillow.

The cuts below refer to vertex numbers in the shipped Oblivion meshes. The
animated Badass pieces keep their original world-relative pivots. All other
pieces rotate about local origins for ThrowGibs. No retail assets are needed.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import re
import struct

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / "pack/models/monsters"
NORMAL_TABLE = ROOT / "references/Oblivion-reverse/references/source-code/Quake-2-master/client/anorms.h"
HEADER = struct.Struct("<4s16i")
FLESH, METAL = 0, 1


def read_model(name, frames):
    data = (MODELS / (name + ".md2")).read_bytes()
    (magic, version, w, h, stride, skins, nv, ns, nt, _, nf,
     skin_offset, st_offset, tri_offset, frame_offset, _, _) = HEADER.unpack_from(data)
    if magic != b"IDP2" or version != 8 or max(frames) >= nf:
        raise ValueError(name)
    # Use the pain skin, including the Deatomizer's own slot 7.
    start = skin_offset + 64 * (skins - 1)
    skin = ROOT / "pack" / data[start:start + 64].partition(b"\0")[0].decode("ascii")
    pixels = np.array(Image.open(skin))
    glow_path = skin.with_name(skin.stem + "_glow.png")
    glow = np.array(Image.open(glow_path)) if glow_path.exists() else None
    uv = np.frombuffer(data, "<i2", 2 * ns, st_offset).reshape(-1, 2)
    # Kigrax has a 640x154 PCX and a logical MD2 size of 832x200.
    uv = ((uv + 0.5) * pixels.shape[::-1] / [w, h]).astype(int)
    tris = np.frombuffer(data, "<u2", 6 * nt, tri_offset).reshape(-1, 6)
    xyz = []
    for frame in frames:
        offset = frame_offset + frame * stride
        scale, origin = np.frombuffer(data, "<f4", 6, offset).reshape(2, 3)
        packed = np.frombuffer(data, "u1", nv * 4, offset + 40).reshape(-1, 4)
        xyz.append(packed[:, :3] * scale + origin)
    return np.array(xyz, dtype=float), tris[:, :3], uv[tris[:, 3:]], pixels, glow


def unit(v):
    return v / np.maximum(1e-9, np.linalg.norm(v, axis=-1, keepdims=True))


def write_model(path, xyz, faces, st, pixels, glow):
    """Write indexed triangles, per-frame normal indices and the GL command list."""
    height, width = pixels.shape
    skin_name = path.relative_to(ROOT / "pack").with_suffix(".pcx").as_posix()
    skin = Image.frombytes("P", (width, height), pixels.tobytes())
    skin.putpalette(Image.open(ROOT / "pack/pics/colormap.pcx").getpalette())
    path.parent.mkdir(exist_ok=True)
    skin.save(path.with_suffix(".pcx"))
    if glow is not None and glow[:, :, 3].any():
        Image.fromarray(glow).save(path.with_name(path.stem + "_glow.png"))

    uv, indices = np.unique(st.reshape(-1, 2), axis=0, return_inverse=True)
    triangles = np.column_stack([faces, indices.reshape(-1, 3)]).astype("<u2")
    normals = np.array([list(map(float, row.split(",")))
                        for row in re.findall(r"\{([-\d. ,]+)\}", NORMAL_TABLE.read_text())])
    frames = bytearray()
    for i, points in enumerate(xyz):
        a, b, c = points[faces].transpose(1, 0, 2)
        # MD2 uses clockwise winding. Average normals across texture seams.
        face_normals = unit(np.cross(c - a, b - a))
        vertex_normals = np.zeros_like(points)
        for corners in faces.T:
            np.add.at(vertex_normals, corners, face_normals)
        encoded = (vertex_normals @ normals.T).argmax(axis=1)
        minimum = points.min(axis=0)
        scale = np.maximum(np.ptp(points, axis=0), 0.001) / 255
        packed = np.rint((points - minimum) / scale)
        frames.extend(struct.pack("<6f16s", *scale, *minimum, f"gib{i + 1}".encode()))
        frames.extend(np.column_stack([packed, encoded]).astype("u1").tobytes())

    commands = bytearray()
    for verts, texcoords in zip(faces, (st + 0.5) / [width, height]):
        commands.extend(struct.pack("<i", 3))
        for vertex, coord in zip(verts, texcoords):
            commands.extend(struct.pack("<ffi", *coord, vertex))
    commands.extend(struct.pack("<i", 0))
    nv = xyz.shape[1]
    chunks = [struct.pack("<64s", skin_name.encode("ascii")), uv.astype("<i2").tobytes(),
              triangles.tobytes(), frames, commands]
    offsets = np.cumsum([HEADER.size] + list(map(len, chunks)))
    header = HEADER.pack(b"IDP2", 8, width, height, 40 + nv * 4, 1, nv, len(uv),
                         len(faces), len(commands) // 4, len(xyz), *offsets)
    path.write_bytes(header + b"".join(chunks))


def pack_charts(st, materials, textures, glow):
    """Pack connected UV islands with a one-texel gutter, retaining indexed texels."""
    groups = {}
    for triangle, material in zip(st, materials):
        keys = [(material, *point) for point in triangle]
        related = {key for k in keys for key in groups.get(k, ())}
        related.update(keys)
        for key in related:
            groups[key] = related

    charts = {}
    for i, (triangle, material) in enumerate(zip(st, materials)):
        key = (material, *triangle[0])
        charts.setdefault(min(groups[key]), []).append(i)
    islands = []
    for indices in charts.values():
        lo = st[indices].min(axis=(0, 1)) - 1
        hi = st[indices].max(axis=(0, 1)) + 2
        islands.append((hi - lo, lo, indices))
    islands.sort(key=lambda item: -item[0][1])

    area = sum(w * h for (w, h), _, _ in islands)
    width = max(max(d[0] for d, _, _ in islands), int(np.sqrt(area)))
    width = (width + 7) & ~7
    packed = np.empty_like(st)
    x = y = height = 0
    placements = []
    for (w, h), offset, indices in islands:
        if x + w > width:
            x, y = 0, height
        packed[indices] = st[indices] - offset + [x, y]
        placements.append((x, y, w, h, offset, materials[indices[0]]))
        x += w
        height = max(height, y + h)
    pixels = np.zeros(((height + 3) & ~3, width), dtype=np.uint8)
    emission = np.zeros((*pixels.shape, 4), dtype=np.uint8) if glow is not None else None
    for x, y, w, h, (u, v), material in placements:
        pixels[y:y+h, x:x+w] = textures[material][v:v+h, u:u+w]
        if material == 0 and glow is not None:
            emission[y:y+h, x:x+w] = glow[v:v+h, u:u+w]
    # Palette entry 255 is transparent on the client. A few legacy highlights
    # use it even on solid armour.
    pixels[pixels == 255] = 15
    return packed, pixels, emission


def weld(xyz, faces, tolerance):
    """UV seams are split in several sources. Weld only coincident trajectories."""
    remap = np.arange(xyz.shape[1])
    for i in np.unique(faces):
        distances = np.linalg.norm(xyz[:, :i+1] - xyz[:, i:i+1], axis=2)
        remap[i] = np.where(distances.max(axis=0) < tolerance)[0][0]
    return remap[faces]


def boundaries(faces):
    edges = Counter(zip(faces.ravel(), faces[:, [1, 2, 0]].ravel()))
    unmatched = edges - Counter({(b, a): n for (a, b), n in edges.items()})
    while unmatched:
        start, end = next(iter(unmatched))
        loop = [start]
        del unmatched[start, end]
        while end != start:
            loop.append(end)
            next_edge = next(edge for edge in unmatched if edge[0] == end)
            del unmatched[next_edge]
            end = next_edge[1]
        yield loop


def seal(xyz, faces, st, skin, glow, material, detail):
    """Close exposed joints with a torn lip, a recessed socket or a bone stump."""
    parts = [xyz]
    triangles = faces.tolist()
    coords = list(st)
    sources = [0] * len(faces)
    atlas = np.array(Image.open(Path(__file__).with_name("monster_damage.png")))
    joint = atlas[:64, material * 64:(material + 1) * 64]
    textures = [skin, joint[::2, ::2], joint]
    for loop in boundaries(faces):
        ring = xyz[:, loop]
        mid = ring.mean(axis=1)
        rays = ring - mid[:, None]
        axis = unit(np.cross(rays, np.roll(rays, -1, axis=1)).sum(axis=1))
        radius = np.mean(np.linalg.norm(rays[0], axis=1))
        tile = 1
        n = len(loop)
        angle = np.arange(n) * (2 * np.pi / n)
        radial = np.stack([np.cos(angle), np.sin(angle)], axis=1)
        uv = 16 + np.rint(14 * radial).astype(int)
        rim = list(loop)

        def add(t, texture):
            triangles.append(t)
            coords.append(texture)
            sources.append(tile)

        def extrude(points, new_uv):
            nonlocal rim, uv
            base = sum(p.shape[1] for p in parts)
            parts.append(points)
            for i in range(n):
                j = (i + 1) % n
                add([rim[j], rim[i], base+i], [uv[j], uv[i], new_uv[i]])
                add([rim[j], base+i, base+j], [uv[j], new_uv[i], new_uv[j]])
            rim, uv = list(range(base, base + n)), new_uv

        # Retain the joint's local axes through all five boss explosion frames.
        if radius > 1.2 and n >= 4:
            depth = min(3, radius) * (0.13 + 0.16 * np.sin(angle * 2.7 + 1.2))
            lip = mid[:, None] + rays * 0.76 + axis[:, None] * depth[:, None]
            extrude(lip, 16 + np.rint(11 * radial).astype(int))
        if detail and radius > 1.4 and n >= 4:
            # An off-centre, snapped shaft. Its last edge is deliberately uneven.
            shaft = axis[:, None] * min(radius, 3.5)
            offset = mid[:, None] + rays[:, :1] * 0.18
            extrude(offset + rays * 0.29 + shaft * 0.16,
                    16 + np.rint(5 * radial).astype(int))
            end = offset + rays * 0.20 + shaft * (0.91 + 0.26 * np.cos(angle))[:, None]
            mid = end.mean(axis=1)
            # Map the torn end to the ivory fragment or hydraulic piston.
            tile = 2
            center_uv = [46, 10] if material == FLESH else [38, 32]
            uv = center_uv + np.rint(8 * radial).astype(int)
            extrude(end, center_uv + np.rint(3 * radial).astype(int))
        elif material == METAL:
            mid -= axis * radius * 0.16
        else:
            mid += axis * min(radius, 4) * 0.28
        center = sum(p.shape[1] for p in parts)
        parts.append(mid[:, None])
        center_uv = uv.mean(axis=0).round().astype(int)
        for i in range(n):
            add([rim[i], rim[i-1], center], [uv[i], uv[i-1], center_uv])
    packed, pixels, emission = pack_charts(np.asarray(coords), sources, textures, glow)
    return np.concatenate(parts, axis=1), np.asarray(triangles), packed, pixels, emission


def pose(points, angles, upright):
    # Yaw, pitch, roll put the long axis of the weapon/limb along the ground.
    for (a, b), radians in zip([(0, 1), (0, 2), (1, 2)], np.radians(angles)):
        c, s = np.cos(radians), np.sin(radians)
        points[:, [a, b]] = points[:, [a, b]] @ [[c, s], [-s, c]]
    points -= (points.min(axis=0) + points.max(axis=0)) / 2
    if upright:
        points[:, 2] -= points[:, 2].min() + 0.5


class Model:
    def __init__(self, monster, frame=0, source="tris"):
        self.monster = monster
        frames = [frame] if source == "tris" else range(5)
        self.xyz, self.f, self.st, self.skin, self.glow = read_model(f"{monster}/{source}", frames)

    def between(self, start, end):
        """Triangles touching an inclusive range of source vertices."""
        return ((self.f >= start) & (self.f <= end)).any(axis=1)

    def part(self, name, mask, material=METAL, *, detail=False, angles=(), upright=False):
        animated = len(self.xyz) > 1
        f = weld(self.xyz, self.f[mask], 0.28 if animated else 0.001)
        xyz, faces, st, pixels, glow = seal(self.xyz, f, self.st[mask], self.skin,
                                             self.glow, material, detail)
        used, indices = np.unique(faces, return_inverse=True)
        xyz = xyz[:, used]
        if not animated:
            pose(xyz[0], angles, upright)
        path = MODELS / self.monster / "gibs" / (name + ".md2")
        write_model(path, xyz, indices.reshape(-1, 3), st, pixels, glow)


def cyborg():
    m = Model("cyborg", 125)
    cut = m.between
    # The two forearms are interleaved in the source. Split at the shoulder
    # sockets and retain the blade on the right and the two hoses on the head.
    left = m.xyz[0, m.f, 1].mean(axis=1) > 0
    m.part("blade", cut(80, 90) | (cut(179, 238) & ~left), angles=(0, 86), upright=True)
    m.part("gun", cut(179, 238) & left, detail=True, angles=(0, -90), upright=True)
    m.part("foot", cut(0, 39), angles=(0, 75))
    m.part("pelvis", cut(91, 110) | cut(143, 162) | cut(239, 294), angles=(0, 65))
    m.part("chest", cut(295, 359), FLESH)
    m.part("head", cut(360, 399) | cut(111, 142), FLESH, detail=True)


def kigrax():
    m = Model("kigrax")
    cut = m.between
    # Each talon in the original has a redundant internal triangle at its tip.
    keep = ~np.isin(m.f, [261, 271, 262, 276, 281, 280,
                          287, 288, 297, 302, 306, 307]).all(axis=1)
    m.part("lclaw", (cut(41, 52) | cut(129, 140) | cut(259, 284)) & keep, FLESH, detail=True)
    m.part("rclaw", (cut(85, 128) | cut(141, 152) | cut(285, 310)) & keep, FLESH)
    m.part("lshell", cut(167, 179) | cut(193, 225), angles=(0, 0, 90), upright=True)
    m.part("rshell", cut(180, 192) | cut(226, 258), angles=(0, 0, -90), upright=True)
    m.part("core", cut(0, 40) | cut(153, 166), FLESH, angles=(0, 0, 90))
    neck = np.isin(m.f, [325, 326, 327, 328]).all(axis=1)
    m.part("head", cut(311, 408) & ~neck, FLESH, detail=True)


def spider():
    m = Model("spider")
    cut = m.between
    skull = ((m.f >= 106) & (m.f <= 117)).all(axis=1)
    m.part("head", skull, FLESH, detail=True)
    m.part("chest", (m.f < 118).all(axis=1) & ~cut(86, 105) & ~skull, FLESH)
    m.part("pelvis", cut(270, 293), detail=True)
    knee = np.isin(m.f, [310, 311, 316, 317]).all(axis=1)
    m.part("leg", cut(306, 317) & ~knee, detail=True, angles=(-45, 54), upright=True)
    # Use the dual firing pose to keep the launch tubes clear of the chassis.
    arms = Model("spider", 91)
    arms.part("larm", arms.between(194, 269), angles=(0, 0, 90), upright=True)
    arms.part("rarm", arms.between(118, 193), angles=(0, 0, -90), upright=True)


def soldier():
    m = Model("soldier_deatom")
    cut = m.between
    m.part("gun", cut(33, 55), FLESH, angles=(-16, 7, 90), upright=True)
    shoulder = np.isin(m.f, [69, 70, 71, 72, 89]).any(axis=1)
    m.part("arm", cut(56, 99) & ~shoulder, FLESH, detail=True, angles=(0, 0, 80))
    m.part("chest", cut(163, 190) & ~cut(165, 166), FLESH)
    neck = np.isin(m.f, [193, 207, 208, 211, 225, 226]).all(axis=1)
    m.part("head", cut(191, 226) & ~neck, FLESH, detail=True)


def badass():
    for name in ("torso", "larm", "rarm", "lleg", "rleg"):
        m = Model("badass", source="gib_" + name)
        # The right rocket pod tore away from its swivel mount.
        mask = ~np.isin(m.f, [6, 24]).any(axis=1) if name == "rarm" else np.ones(len(m.f), dtype=bool)
        m.part(name, mask)
    m = Model("badass", 36)
    m.part("pipe", m.between(520, 527) | m.between(537, 544), angles=(0, 0, -30), upright=True)
    m.part("coupler", m.between(202, 216) | m.between(236, 239) |
           m.between(432, 438) | m.between(465, 481), detail=True)


if __name__ == "__main__":
    cyborg()
    kigrax()
    spider()
    soldier()
    badass()
