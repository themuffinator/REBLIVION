# OBL Map Build Scripts

This folder contains one full-build batch wrapper per map in `src/maps/obl`.

Each wrapper calls [`_compile_map.bat`](./_compile_map.bat), which:

- reads `src/maps/obl/<map>.map`
- writes `pack/maps/obl/<map>.bsp`
- runs `qbsp` (`-q2bsp -leaktest`), `vmt-vis`/`vis`, and `vmt-light`/`light` with `-path` pointing at both `baseq2` and `pack`

The shared light step uses the Quake II Rerelease full-build preset:

`-nolog -emissivequality low -arghradcompat -sunsamples 32 -dirt -bounce 2 -soft 1 -world_units_per_luxel 8 -wrnormals -novanilla -lightgrid -lightgrid_dist 32 32 32`

## Tool Resolution

The scripts look for ericw-tools / VibeyMapTools in this order:

1. `REBLIVION_ERICW_DIR`
2. `C:\_quake-env\`
3. `editor\netradiant-custom\ericw\`
4. `qbsp.exe`, `vmt-vis.exe`/`vis.exe`, and `vmt-light.exe`/`light.exe` on `PATH`

`baseq2` is resolved in this order:

1. `REBLIVION_BASEQ2`
2. `QUAKE2_BASEQ2`
3. `%ProgramFiles(x86)%\Steam\steamapps\common\Quake 2\rerelease\baseq2`
4. `%ProgramFiles%\Steam\steamapps\common\Quake 2\rerelease\baseq2`

## Usage

Build one map:

```bat
tools\compile-maps\obl\barrack1.bat
```

Build every OBL map:

```bat
tools\compile-maps\obl\_build_all.bat
```
