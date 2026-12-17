"""Regression coverage for the Oblivion-style weapon / powerup wheel icon set.

The rerelease wheels (and Q2REX graphical obituaries) load ``pics/wheel/<icon>.png``
and ``pics/wheel/<icon>_selected.png``.  Every item that can appear on a wheel must
ship both, as 24x24 RGBA art drawn in the green Oblivion HUD palette, otherwise the
engine falls back to stock Quake II art or draws nothing.
"""
import re
import struct
import sys
import unittest
import zlib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import build_wheel_icons as wheel  # noqa: E402

WHEEL_DIR = REPO_ROOT / "pack" / "pics" / "wheel"


def read_png_rgba(path: Path):
    """Minimal stdlib PNG decoder for 8-bit RGBA / RGB / paletted images."""
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", f"{path} is not a PNG"
    pos, idat, plte, trns = 8, b"", None, None
    width = height = depth = ctype = None
    while pos < len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            width, height, depth, ctype = struct.unpack(">IIBB", body[:10])
        elif kind == b"PLTE":
            plte = [tuple(body[i:i + 3]) for i in range(0, len(body), 3)]
        elif kind == b"tRNS":
            trns = body
        elif kind == b"IDAT":
            idat += body
    assert depth == 8 or ctype == 3, f"{path}: unsupported bit depth {depth}"
    channels = {6: 4, 2: 3, 3: 1, 0: 1, 4: 2}[ctype]
    bits_pp = channels * depth
    stride = (width * bits_pp + 7) // 8
    bpp = max(1, bits_pp // 8)
    raw = zlib.decompress(idat)
    rows, prev = [], bytearray(stride)
    for y in range(height):
        ftype = raw[y * (stride + 1)]
        line = bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            a = line[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            if ftype == 1:
                line[i] = (line[i] + a) & 0xFF
            elif ftype == 2:
                line[i] = (line[i] + b) & 0xFF
            elif ftype == 3:
                line[i] = (line[i] + ((a + b) >> 1)) & 0xFF
            elif ftype == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 0xFF
        rows.append(bytes(line))
        prev = line
    pixels = []
    for line in rows:
        for x in range(width):
            if ctype == 6:
                pixels.append(tuple(line[x * 4:x * 4 + 4]))
            elif ctype == 2:
                pixels.append(tuple(line[x * 3:x * 3 + 3]) + (255,))
            elif ctype == 3:
                idx = (line[x * depth // 8] >> (8 - depth - (x * depth) % 8)) & ((1 << depth) - 1)
                alpha = trns[idx] if trns and idx < len(trns) else 255
                pixels.append(plte[idx] + (alpha,))
            else:
                v = line[x]
                pixels.append((v, v, v, 255))
    return width, height, pixels


class WheelIconSetRegression(unittest.TestCase):
    def test_every_wheel_item_has_base_and_selected_icon(self):
        icons = wheel.wheel_icons_from_source()
        self.assertTrue({"w_pistol", "w_hellfury", "w_deatom", "w_rtdu", "a_dod", "p_compass"} <= icons)
        for icon in sorted(icons):
            with self.subTest(icon=icon):
                self.assertIn(icon, wheel.WHEEL_ICONS, "add the icon to tools/build_wheel_icons.py")
                for suffix in ("", "_selected"):
                    path = WHEEL_DIR / f"{icon}{suffix}.png"
                    self.assertTrue(path.exists(), f"missing {path.relative_to(REPO_ROOT)}")
                    w, h, _ = read_png_rgba(path)
                    self.assertEqual((w, h), (wheel.ICON_SIZE, wheel.ICON_SIZE))

    def test_icons_use_green_oblivion_palette(self):
        for icon in sorted(wheel.WHEEL_ICONS):
            with self.subTest(icon=icon):
                _, _, px = read_png_rgba(WHEEL_DIR / f"{icon}.png")
                opaque = [p[:3] for p in px if p[3]]
                self.assertTrue(opaque, "icon is empty")
                self.assertTrue(any(p[3] == 0 for p in px), "icon needs a transparent background")
                lit = [p for p in opaque if max(p) >= 40]  # ignore black / near-black outline shades
                greenish = sum(1 for r, g, b in lit if g >= r and g >= b)
                self.assertTrue(lit, "icon has no green fill")
                self.assertGreaterEqual(greenish / len(lit), 0.9, "icon is not in the green Oblivion style")
                self.assertTrue(any(max(p) < 16 for p in opaque), "icon lost its black outline")

    def test_pcx_sourced_icons_match_oblivion_hud_art(self):
        for icon, kind in sorted(wheel.WHEEL_ICONS.items()):
            if kind != "pcx":
                continue
            with self.subTest(icon=icon):
                self.assertTrue((wheel.PICS_DIR / f"{icon}.pcx").exists())

    def test_selected_variant_is_brighter(self):
        for icon in sorted(wheel.WHEEL_ICONS):
            with self.subTest(icon=icon):
                _, _, base = read_png_rgba(WHEEL_DIR / f"{icon}.png")
                _, _, sel = read_png_rgba(WHEEL_DIR / f"{icon}_selected.png")
                self.assertEqual([p[3] for p in base], [p[3] for p in sel], "selected must keep the silhouette")
                lum = lambda pixels: sum(p[1] for p in pixels if p[3])
                self.assertGreater(lum(sel), lum(base))

    def test_wheel_icons_ship_in_pak(self):
        text = (REPO_ROOT / "tools" / "make_pak.py").read_text(encoding="utf-8")
        self.assertNotRegex(text, re.compile(r"[\"']pics/wheel", re.I))


if __name__ == "__main__":
    unittest.main()
