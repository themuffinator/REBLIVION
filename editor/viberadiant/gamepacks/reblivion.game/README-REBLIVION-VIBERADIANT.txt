REBLIVION VibeRadiant pack
==========================

This pack is built for the `reblivion` Quake II Rerelease mod directory.
It keeps the stock q2re base definitions in `baseq2/` and layers the
REBLIVION runtime delta in `reblivion/REBLIVION.fgd`.

VibeRadiant-specific extras
---------------------------
- Auto-detection tuned for installed REBLIVION builds.
- Smart texture tags for common REBLIVION texture families.
- Curated manual tags for editor utility and special-effect surfaces.
- A mod-local `default_shaderlist.txt` so `reblivion/scripts/shaderlist.txt`
  can be created automatically when missing.
- A build menu that uses the currently selected engine executable and ships
  sensible ericw-tools presets for fast test, preview, and final compiles.

Recommended setup
-----------------
1. Select the `REBLIVION` game profile.
2. The profile now defaults `fs_game` to `reblivion`, so the mod directory
   should mount automatically on first use.
3. Point `Engine Path` at the Quake II Rerelease root that contains both
   `baseq2/` and `reblivion/`.
4. Accept the developer-file install prompt so the common utility shader and
   helper textures are copied into `baseq2/`.
5. Keep `qbsp`, `vis`, and `light` from ericw-tools under `VibeRadiant/ericw/`.

Notes
-----
- Stock rerelease entities come from `baseq2/Quake2.fgd`,
  `baseq2/ericw_tools.fgd`, and `baseq2/kexlights.fgd`.
- REBLIVION-specific runtime entities come from `reblivion/REBLIVION.fgd`.
- The REBLIVION overlay in this pack was sourced from the committed editor
  support assets in the REBLIVION repository and can be refreshed from there
  whenever the runtime entity surface changes.
