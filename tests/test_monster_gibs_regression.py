"""Validate the packaged Oblivion monster models without needing a game installation."""
from collections import Counter
from pathlib import Path
import re
import struct
import unittest


ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "pack"
MONSTERS = PACK / "models/monsters"
PARTS = {
    "badass": {"torso", "larm", "rarm", "lleg", "rleg", "pipe", "coupler"},
    "cyborg": {"blade", "gun", "foot", "pelvis", "chest", "head"},
    "kigrax": {"lclaw", "rclaw", "lshell", "rshell", "core", "head"},
    "soldier_deatom": {"arm", "gun", "chest", "head"},
    "spider": {"leg", "pelvis", "larm", "rarm", "chest", "head"},
}
HEADER = struct.Struct("<4s16i")


def skins(data):
    header = HEADER.unpack_from(data)
    return [data[offset:offset+64].split(b"\0")[0].decode("ascii")
            for offset in range(header[11], header[11] + header[5] * 64, 64)]


def pcx_size(path):
    x0, y0, x1, y1 = struct.unpack_from("<4H", path.read_bytes(), 4)
    return x1 - x0 + 1, y1 - y0 + 1


def source(monster):
    return (ROOT / "src" / f"m_{monster.split('_')[0]}.cpp").read_text(encoding="utf8")


class MonsterGibsTest(unittest.TestCase):
    def test_runtime_sets_match_pack(self):
        for monster, parts in PARTS.items():
            with self.subTest(monster=monster):
                code = source(monster)
                models = set(re.findall(rf'"models/monsters/{monster}/gibs/(\w+)\.md2"', code))
                self.assertEqual(models, parts)
                self.assertEqual({p.stem for p in (MONSTERS / monster / "gibs").glob("*.md2")}, parts)
                if monster == "badass":
                    self.assertIn("gi.modelindex(def.model)", code)
                    self.assertIn("PrecacheGibs(badass_debris)", code)
                    continue
                # ThrowGib reuses self for the head. No other piece can follow it.
                body = re.search(rf"\b{monster}_gibs = \{{(.*?)\n\s*\}};", code, re.S)[1]
                self.assertEqual(body.count("GIB_HEAD"), 1)
                self.assertRegex(body, r'/head\.md2", GIB_HEAD \}\s*$')
                self.assertNotIn("GIB_SKINNED", body)
                self.assertRegex(code, rf"PrecacheGibs\([^;]*\b{monster}_gibs\b")
                self.assertRegex(code, rf"ThrowGibs\(self, damage, [^;]*\b{monster}_gibs\b")

    def test_pain_pairs(self):
        for monster in PARTS:
            with self.subTest(monster=monster):
                normal, pain = skins((MONSTERS / monster / "tris.md2").read_bytes())[-2:]
                if monster == "soldier_deatom":
                    self.assertEqual(pain, "models/monsters/soldier/skin_deatomp.pcx")
                    self.assertIn("self->monsterinfo.setskin = soldier_setskin;", source(monster))
                else:
                    self.assertEqual(pain, f"models/monsters/{monster}/pain.pcx")
                    self.assertIn("self->monsterinfo.setskin = M_SetPainSkin;", source(monster))
                self.assertEqual(pcx_size(PACK / normal), pcx_size(PACK / pain))
                self.assertNotEqual((PACK / normal).read_bytes(), (PACK / pain).read_bytes())

    def test_kigrax_skin_slot_preserves_geometry_animation_and_commands(self):
        model = Path("models/monsters/kigrax/tris.md2")
        before = (ROOT / "references/Oblivion-reverse/pack" / model).read_bytes()
        after = (PACK / model).read_bytes()
        old, new = HEADER.unpack_from(before), HEADER.unpack_from(after)
        self.assertEqual(skins(after), skins(before) + ["models/monsters/kigrax/pain.pcx"])
        self.assertEqual(old[6:11], new[6:11])
        self.assertEqual(tuple(n + 64 for n in old[12:]), new[12:])
        self.assertEqual(before[old[12]:], after[new[12]:])

    def test_md2_geometry_and_skins(self):
        for monster, parts in PARTS.items():
            for part in sorted(parts):
                with self.subTest(monster=monster, part=part):
                    path = MONSTERS / monster / "gibs" / (part + ".md2")
                    data = path.read_bytes()
                    (magic, version, w, h, stride, _, nv, ns, nt, nc, nf,
                     _, st, tris, frames, commands, end) = HEADER.unpack_from(data)
                    self.assertEqual((magic, version, end), (b"IDP2", 8, len(data)))
                    animated = monster == "badass" and part not in ("pipe", "coupler")
                    self.assertEqual(nf, 5 if animated else 1)
                    self.assertEqual(stride, 40 + 4 * nv)
                    self.assertEqual(frames + stride * nf, commands)
                    self.assertEqual(commands + nc * 4, end)
                    self.assertEqual(data[-4:], bytes(4))
                    self.assertEqual(skins(data), [path.with_suffix(".pcx").relative_to(PACK).as_posix()])
                    self.assertEqual(pcx_size(path.with_suffix(".pcx")), (w, h))
                    self.assertEqual(tris - st, 4 * ns)
                    for u, v in struct.iter_unpack("<hh", data[st:tris]):
                        self.assertTrue(0 <= u < w and 0 <= v < h)
                    edges = Counter()
                    self.assertEqual(frames - tris, 12 * nt)
                    for a, b, c, i, j, k in struct.iter_unpack("<6H", data[tris:frames]):
                        self.assertLess(max(a, b, c), nv)
                        self.assertLess(max(i, j, k), ns)
                        self.assertEqual(len({a, b, c}), 3)
                        edges.update([(a, b), (b, c), (c, a)])
                    # No missing caps, mismatched winding or duplicate triangles.
                    self.assertTrue(edges)
                    for (a, b), count in edges.items():
                        self.assertEqual((count, edges[b, a]), (1, 1))
                    for offset in range(frames, commands, stride):
                        vertices = data[offset+40:offset+stride]
                        self.assertLess(max(vertices[3::4]), 162)
                        self.assertEqual(len(set(zip(vertices[::4], vertices[1::4], vertices[2::4]))), nv)


if __name__ == "__main__":
    unittest.main()
