# Weapon / Powerup Wheel Icons

The rerelease weapon wheel, powerup (inventory) wheel and Q2REX graphical obituaries
load `pics/wheel/<icon>.png` and `pics/wheel/<icon>_selected.png` for each item's
`icon` name (24x24 RGBA). REBLIVION ships a complete set in the green Oblivion HUD
style under `pack/pics/wheel/`, so the wheels never fall back to stock Quake II art
or blank slots (Oblivion-only icons such as `w_pistol`, `w_hellfury`, `w_deatom`,
`a_dod` or `w_rtdu` have no stock wheel art at all).

| Source | Icons | How |
| --- | --- | --- |
| Oblivion HUD art | 34 (all Oblivion weapons, ammo and powerups) | Pixel-exact conversion of `pack/pics/<icon>.pcx`, palette index 255 → transparent |
| Nano Banana | 21 (stock-only items: blaster, chainfist, grapple, ionripper, plasma beam, disruptor rounds, A-M bomb, DualFire, invisibility, IR goggles, double damage, spheres, doppelganger, flashlight, compass, techs) | Generated from an Oblivion style sheet + subject reference, then quantized onto the Oblivion palette |

`_selected` variants are derived from the base icon by shifting the green ramp two
steps brighter (the stock set derives its warm selected icons the same way).

## Tooling

```sh
python tools/build_wheel_icons.py build              # pcx conversions + every _selected variant
python tools/build_wheel_icons.py quantize RAW_DIR   # Nano Banana renders -> 24x24 base icons
python tools/build_wheel_icons.py check              # coverage vs. src/g_items.cpp
```

`tests/test_wheel_icons_regression.py` fails if an item that can appear on a wheel
(`IF_WEAPON`, `IF_AMMO` or `IF_POWERUP_WHEEL`) is missing either PNG, is not 24x24,
leaves the green palette or loses its black outline.

## Generating new art

Render each icon with Nano Banana at 1:1 / 1K, passing two reference images: a
16x enlargement of a dozen Oblivion HUD icons on flat magenta (style), and the stock
wheel icon enlarged on magenta (subject silhouette). Prompt template:

> A single retro game HUD icon of SUBJECT, drawn as true low-resolution pixel art on
> a 24x24 pixel grid, enlarged so every pixel is a crisp hard-edged square block (no
> anti-aliasing, no blur). Designed to stay readable at 24x24: bold chunky silhouette,
> only a few thick interior detail lines. Copy the exact art style of the attached
> Oblivion style sheet: solid one-pixel pure black outline around the whole
> silhouette, black interior detail lines, fill colour is bright neon green (#00FF00)
> at the top fading down to dull olive green (#5F7B33) at the bottom using
> checkerboard pixel dithering. Use ONLY black and shades of green. Keep the
> silhouette and orientation of the attached subject reference but redraw it in the
> green Oblivion style. Flat pure magenta (#FF00FF) background everywhere else, icon
> centered and filling about 80% of the frame, no text, no frame, no border, no drop
> shadow, no glow.

Save renders as `RAW_DIR/<icon>.png|jpg` and run `quantize`. The quantizer keys out
the magenta, box-filters to 24x24 (keeping one-pixel black detail lines), snaps the
fill to the Oblivion green ramp blended with the classic top-bright/bottom-olive
falloff using 2x2 ordered dithering, and forces the black silhouette outline.
