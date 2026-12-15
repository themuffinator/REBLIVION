@echo off
setlocal EnableExtensions EnableDelayedExpansion

for %%M in (
    barrack1
    barrack1df
    barrack2
    barrack3
    barracko
    base1a
    centrifuge
    comm1
    comm2
    comm3
    friction
    harvester1
    harvester2
    harvester3
    huba
    hubb
    hubc
    hubd
    icepick
    medieval
    obboss
    research1
    sheild1
    shield1
    space1
    space2
    w1
    w2
    w3
    w4
    w5
) do (
    call "%~dp0_compile_map.bat" %%M
    if errorlevel 1 (
        set "FAILED_MAP=%%M"
        set "FAILED_CODE=!ERRORLEVEL!"
        echo Build halted at !FAILED_MAP! with exit code !FAILED_CODE!.
        exit /b !FAILED_CODE!
    )
)

echo All OBL maps built successfully.
exit /b 0
