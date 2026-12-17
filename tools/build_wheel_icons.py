"""Build the Oblivion-style weapon / powerup wheel icon set for the Quake II rerelease.

The rerelease (KEX / Q2REX) weapon wheel, powerup ("inventory") wheel and graphical
obituaries look up ``pics/wheel/<icon>.png`` and ``pics/wheel/<icon>_selected.png``
for every item's ``icon`` name.  Without overrides the engine falls back to the
stock Quake II art (or nothing at all for Oblivion-only icons such as ``w_pistol``).

Icon sources:

* ``pcx``       - Oblivion already ships a HUD icon ``pack/pics/<icon>.pcx``.  The
                  wheel icon is a pixel-exact conversion (palette index 255 becomes
                  transparent), exactly how id built the stock wheel set from the
                  stock HUD icons.
* ``generated`` - No Oblivion art exists.  New art was generated with Nano Banana from
                  an Oblivion style sheet plus a subject reference, then quantized here
                  onto the Oblivion HUD palette/grid (``quantize`` command).  The 24x24
                  result is committed under ``pack/pics/wheel``.

``_selected`` variants are always derived from the base icon by shifting the green
ramp brighter, mirroring how the stock set derives warm-tinted selected icons.

Usage::

    python tools/build_wheel_icons.py build              # pcx conversions + all selected variants
    python tools/build_wheel_icons.py quantize RAW_DIR   # raw Nano Banana art -> 24x24 base icons
    python tools/build_wheel_icons.py check              # verify coverage against src/g_items.cpp
"""
from __future__ import annotations

import argparse
import re
import struct
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PICS_DIR = REPO_ROOT / "pack" / "pics"
WHEEL_DIR = PICS_DIR / "wheel"
G_ITEMS = REPO_ROOT / "src" / "g_items.cpp"

ICON_SIZE = 24

# icon name -> source kind
WHEEL_ICONS: dict[str, str] = {
    # weapons (Oblivion HUD art)
    "w_pistol": "pcx",
    "w_shotgun": "pcx",
    "w_sshotgun": "pcx",
    "w_machinegun": "pcx",
    "w_chaingun": "pcx",
    "w_glauncher": "pcx",
    "w_hellfury": "pcx",
    "w_rlauncher": "pcx",
    "w_hyperblaster": "pcx",
    "w_railgun": "pcx",
    "w_plasma": "pcx",
    "w_bfg": "pcx",
    "w_deatom": "pcx",
    "w_detpack": "pcx",
    "w_rtdu": "pcx",
    # ammo / throwables (Oblivion HUD art)
    "a_bullets": "pcx",
    "a_shells": "pcx",
    "a_cells": "pcx",
    "a_rockets": "pcx",
    "a_slugs": "pcx",
    "a_grenades": "pcx",
    "a_detpack": "pcx",
    "a_mines": "pcx",
    "a_plasma1": "pcx",
    "a_plasma2": "pcx",
    "a_dod": "pcx",
    # powerup wheel (Oblivion HUD art)
    "i_powerscreen": "pcx",
    "i_powershield": "pcx",
    "p_quad": "pcx",
    "p_invulnerability": "pcx",
    "p_silencer": "pcx",
    "p_rebreather": "pcx",
    "p_envirosuit": "pcx",
    "p_adrenaline": "pcx",
    # no Oblivion art: generated with Nano Banana in the Oblivion style
    "w_blaster": "generated",
    "w_chainfist": "generated",
    "w_grapple": "generated",
    "w_ripper": "generated",
    "w_heatbeam": "generated",
    "a_disruptor": "generated",
    "p_nuke": "generated",
    "p_quadfire": "generated",
    "p_cloaker": "generated",
    "p_ir": "generated",
    "p_double": "generated",
    "p_vengeance": "generated",
    "p_hunter": "generated",
    "p_defender": "generated",
    "p_doppleganger": "generated",
    "p_torch": "generated",
    "p_compass": "generated",
    "tech1": "generated",
    "tech2": "generated",
    "tech3": "generated",
    "tech4": "generated",
}

# Quake II palette entries used by the Oblivion HUD icons.
BLACK = (0, 0, 0)
GREEN_RAMP = [  # bright -> dull (palette 208..214) then olive shadow (200, 203)
    (0, 255, 0),
    (35, 231, 15),
    (63, 211, 27),
    (83, 187, 39),
    (95, 167, 47),
    (95, 143, 51),
    (95, 123, 51),
    (75, 91, 39),
    (47, 59, 11),
]
# selected ramp: every green shifted two steps brighter, topped with pale lime.
SELECTED_TOP = [(176, 255, 120), (128, 255, 72)]


def _selected_map() -> dict[tuple[int, int, int], tuple[int, int, int]]:
    mapping: dict[tuple[int, int, int], tuple[int, int, int]] = {}
    extended = SELECTED_TOP + GREEN_RAMP
    for i, colour in enumerate(GREEN_RAMP):
        mapping[colour] = extended[i]  # index i in GREEN_RAMP == index i+2 in extended
    # Oblivion olive dither colours (palette 192..207): shift three entries brighter.
    olive = [
        (155, 171, 123), (143, 159, 111), (135, 151, 99), (123, 139, 87), (115, 131, 75),
        (103, 119, 67), (95, 111, 59), (87, 103, 51), (75, 91, 39), (63, 79, 27),
        (55, 67, 19), (47, 59, 11), (35, 47, 7), (27, 35, 0), (19, 23, 0), (11, 15, 0),
    ]
    for i, colour in enumerate(olive):
        mapping.setdefault(colour, olive[max(0, i - 3)])
    return mapping


SELECTED_MAP = _selected_map()


# --------------------------------------------------------------------------- helpers

def _pil():
    try:
        from PIL import Image  # noqa: WPS433
    except ImportError as exc:  # pragma: no cover - tooling dependency
        raise SystemExit("Pillow is required: pip install pillow") from exc
    return Image


def pcx_to_rgba(path: Path):
    Image = _pil()
    im = Image.open(path)
    if im.mode != "P":
        raise ValueError(f"{path} is not a paletted PCX")
    pal = im.getpalette()
    out = Image.new("RGBA", im.size, (0, 0, 0, 0))
    src = im.load()
    dst = out.load()
    for y in range(im.height):
        for x in range(im.width):
            idx = src[x, y]
            if idx != 255:
                dst[x, y] = (pal[idx * 3], pal[idx * 3 + 1], pal[idx * 3 + 2], 255)
    return out


def _fit_canvas(im):
    """Centre an icon on a 24x24 canvas (Oblivion HUD icons are already 24x24)."""
    Image = _pil()
    if im.size == (ICON_SIZE, ICON_SIZE):
        return im
    canvas = Image.new("RGBA", (ICON_SIZE, ICON_SIZE), (0, 0, 0, 0))
    im = im.copy()
    im.thumbnail((ICON_SIZE, ICON_SIZE), Image.NEAREST)
    canvas.alpha_composite(im, ((ICON_SIZE - im.width) // 2, (ICON_SIZE - im.height) // 2))
    return canvas


def _brighten(colour: tuple[int, int, int]) -> tuple[int, int, int]:
    if colour in SELECTED_MAP:
        return SELECTED_MAP[colour]
    r, g, b = colour
    if g > r and g > b:  # unknown green: lift towards lime
        return (min(255, r + 40), min(255, g + 40), min(255, b + 30))
    return colour


def make_selected(base):
    out = base.copy()
    px = out.load()
    for y in range(out.height):
        for x in range(out.width):
            r, g, b, a = px[x, y]
            if a:
                px[x, y] = _brighten((r, g, b)) + (a,)
    return out


def save_png(im, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path, optimize=True)


# --------------------------------------------------------------------------- quantize

def _is_background(rgb):
    import numpy as np

    r, g, b = (rgb[..., i].astype(np.int32) for i in range(3))
    # magenta chroma key (tolerant of generator drift towards pink/purple)
    return (r > 140) & (b > 140) & (g < 120) & (np.abs(r - b) < 110)


def _nearest_ramp_level(colour) -> float:
    """Position (fractional index) of a colour along the Oblivion green ramp."""
    r, g, b = colour
    best, best_d = 0, 1e18
    for k, (pr, pg, pb) in enumerate(GREEN_RAMP):
        d = 2 * (r - pr) ** 2 + 4 * (g - pg) ** 2 + 3 * (b - pb) ** 2
        if d < best_d:
            best, best_d = k, d
    return float(best)


def quantize_raw(raw_path: Path, icon: str, mode: str = "blend"):
    """Quantize a large Nano Banana render (magenta background) onto the Oblivion
    24x24 HUD grid and palette, with the mandatory black silhouette outline.

    ``mode`` controls the fill: ``gradient`` paints the classic Oblivion top-bright /
    bottom-olive ramp, ``source`` keeps the generated shading snapped to the ramp and
    ``blend`` (default) averages both so generated shading survives but every icon
    shares the same overall light falloff as the original HUD set.
    """
    import numpy as np

    Image = _pil()
    rgb = np.asarray(Image.open(raw_path).convert("RGB"))
    fg = ~_is_background(rgb)

    # drop thin speckle noise along the border of the render
    margin = max(2, rgb.shape[0] // 128)
    fg[:margin, :] = fg[-margin:, :] = False
    fg[:, :margin] = fg[:, -margin:] = False

    ys, xs = np.nonzero(fg)
    if ys.size == 0:
        raise ValueError(f"{raw_path}: no foreground found")
    y0, y1 = np.percentile(ys, [0.2, 99.8]).astype(int)
    x0, x1 = np.percentile(xs, [0.2, 99.8]).astype(int)
    crop_rgb = rgb[y0:y1 + 1, x0:x1 + 1].astype(np.float32)
    crop_fg = fg[y0:y1 + 1, x0:x1 + 1].astype(np.float32)

    h, w = crop_fg.shape
    max_w = ICON_SIZE if icon.startswith("w_") else ICON_SIZE - 1
    max_h = ICON_SIZE - 1
    scale = min(max_w / w, max_h / h)
    tw, th = max(1, round(w * scale)), max(1, round(h * scale))

    def area_resize(arr):
        img = Image.fromarray(arr.astype(np.float32))
        return np.asarray(img.resize((tw, th), Image.BOX), dtype=np.float32)

    lum_src = 0.299 * crop_rgb[..., 0] + 0.587 * crop_rgb[..., 1] + 0.114 * crop_rgb[..., 2]
    dark_src = (lum_src < 60) & (crop_fg > 0)
    lit_src = (crop_fg > 0) & ~dark_src
    cover = area_resize(crop_fg)
    dark = area_resize(dark_src)
    lit = area_resize(lit_src)
    chan = [area_resize(crop_rgb[..., c] * lit_src) for c in range(3)]
    with np.errstate(divide="ignore", invalid="ignore"):
        dark_frac = np.where(cover > 0, dark / cover, 0)
        mean_rgb = np.dstack([np.where(lit > 0, c / lit, 0) for c in chan])

    opaque = cover >= 0.5
    # a lower threshold than 50% keeps the generator's one-pixel black detail lines
    black = opaque & (dark_frac >= 0.4)

    ox, oy = (ICON_SIZE - tw) // 2, (ICON_SIZE - th) // 2
    mask = np.zeros((ICON_SIZE, ICON_SIZE), bool)
    blk = np.zeros_like(mask)
    col = np.zeros((ICON_SIZE, ICON_SIZE, 3), np.float32)
    mask[oy:oy + th, ox:ox + tw] = opaque
    blk[oy:oy + th, ox:ox + tw] = black
    col[oy:oy + th, ox:ox + tw] = mean_rgb

    # Oblivion icons always carry a one pixel black silhouette outline
    padded = np.pad(mask, 1, constant_values=False)
    blk |= mask & ~(padded[:-2, 1:-1] & padded[2:, 1:-1] & padded[1:-1, :-2] & padded[1:-1, 2:])

    rows = np.nonzero(mask.any(axis=1))[0]
    top, bottom = rows.min(), rows.max()
    bayer = np.array([[0.125, 0.625], [0.875, 0.375]], np.float32)
    span = len(GREEN_RAMP) - 3  # darkest olive entries are reserved for shading
    out = np.zeros((ICON_SIZE, ICON_SIZE, 4), np.uint8)
    for y in range(ICON_SIZE):
        t = (y - top) / max(1, bottom - top)
        for x in range(ICON_SIZE):
            if not mask[y, x]:
                continue
            if blk[y, x]:
                out[y, x] = BLACK + (255,)
                continue
            src_level = _nearest_ramp_level(tuple(col[y, x]))
            grad_level = t * span
            if mode == "gradient":
                level = grad_level
            elif mode == "source":
                level = src_level
            else:
                level = 0.5 * (src_level + grad_level)
            base = int(level)
            if (level - base) > bayer[y % 2, x % 2]:
                base += 1
            out[y, x] = GREEN_RAMP[min(base, len(GREEN_RAMP) - 1)] + (255,)
    return Image.fromarray(out)


# --------------------------------------------------------------------------- coverage

def wheel_icons_from_source() -> set[str]:
    """Every icon the wheels can show: weapons, ammo and powerup-wheel items."""
    text = G_ITEMS.read_text(encoding="utf-8", errors="replace")
    icons: set[str] = set()
    for block in re.split(r"/\* id \*/", text)[1:]:
        icon = re.search(r'/\* icon \*/\s*"([^"]+)"', block)
        flags = re.search(r"/\* flags \*/\s*([^\n]+)", block)
        if not icon or not flags:
            continue
        f = flags.group(1)
        if re.search(r"\bIF_(WEAPON|AMMO|POWERUP_WHEEL)\b", f):
            icons.add(icon.group(1))
    return icons


def png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()[:24]
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"{path} is not a PNG")
    return struct.unpack(">II", data[16:24])


def check() -> int:
    problems = []
    for icon in sorted(wheel_icons_from_source()):
        if icon not in WHEEL_ICONS:
            problems.append(f"{icon}: not listed in WHEEL_ICONS")
        for suffix in ("", "_selected"):
            path = WHEEL_DIR / f"{icon}{suffix}.png"
            if not path.exists():
                problems.append(f"missing {path.relative_to(REPO_ROOT)}")
            elif png_size(path) != (ICON_SIZE, ICON_SIZE):
                problems.append(f"{path.relative_to(REPO_ROOT)} is {png_size(path)}, expected 24x24")
    for p in problems:
        print(p)
    print("OK" if not problems else f"{len(problems)} problem(s)")
    return 1 if problems else 0


# --------------------------------------------------------------------------- commands

def build() -> None:
    Image = _pil()
    for icon, kind in WHEEL_ICONS.items():
        base_path = WHEEL_DIR / f"{icon}.png"
        if kind == "pcx":
            base = _fit_canvas(pcx_to_rgba(PICS_DIR / f"{icon}.pcx"))
            save_png(base, base_path)
        elif base_path.exists():
            base = Image.open(base_path).convert("RGBA")
        else:
            print(f"skip {icon}: generated base icon not quantized yet")
            continue
        save_png(make_selected(base), WHEEL_DIR / f"{icon}_selected.png")
        print(f"built {icon} ({kind})")


def quantize(raw_dir: Path, only: list[str]) -> None:
    for icon, kind in WHEEL_ICONS.items():
        if kind != "generated" or (only and icon not in only):
            continue
        candidates = [raw_dir / f"{icon}{ext}" for ext in (".png", ".jpg", ".jpeg", ".webp")]
        raw = next((c for c in candidates if c.exists()), None)
        if raw is None:
            print(f"skip {icon}: no raw art in {raw_dir}")
            continue
        base = quantize_raw(raw, icon)
        save_png(base, WHEEL_DIR / f"{icon}.png")
        save_png(make_selected(base), WHEEL_DIR / f"{icon}_selected.png")
        print(f"quantized {icon}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build")
    q = sub.add_parser("quantize")
    q.add_argument("raw_dir", type=Path)
    q.add_argument("icons", nargs="*")
    sub.add_parser("check")
    args = parser.parse_args(argv)
    if args.cmd == "build":
        build()
        return 0
    if args.cmd == "quantize":
        quantize(args.raw_dir, args.icons)
        return 0
    return check()


if __name__ == "__main__":
    sys.exit(main())
