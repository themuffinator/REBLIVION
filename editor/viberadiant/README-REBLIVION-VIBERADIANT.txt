REBLIVION VibeRadiant pack
==========================

Extract this archive into the VibeRadiant root directory so the bundled
`gamepacks/` folder merges with the existing one.

Recommended setup inside VibeRadiant:
- Select the `REBLIVION` game pack.
- The pack now defaults `fs_game` to `reblivion`, so the mod directory should
  mount automatically on first use.
- Point `EnginePath` at the Quake II rerelease root that contains `baseq2/`
  and `reblivion/`.
- Place `ericw-tools` binaries under `VibeRadiant\ericw\` so the bundled build
  presets work without additional path edits.
- The pack adds smart texture tags, shader tags, and help links in addition to
  the standard q2re FGD set.

The pack uses the stock Quake II rerelease q2re FGD set in `baseq2/`, then
adds a generated `reblivion/` runtime delta built from the current REBLIVION
source tree with legacy Oblivion metadata used only as a fallback. That keeps
retail q2re entities intact while exposing the extra rerelease/runtime and
REBLIVION-specific classes level designers can actually use in this mod.
