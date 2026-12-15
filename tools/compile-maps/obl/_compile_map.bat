@echo off
setlocal EnableExtensions DisableDelayedExpansion

if "%~1"=="" (
    echo Usage: %~nx0 ^<map-name^>
    exit /b 64
)

set "MAP_NAME=%~1"
set "SCRIPT_DIR=%~dp0"
for %%I in ("%SCRIPT_DIR%..\..\..") do set "REPO_ROOT=%%~fI"

set "SOURCE_DIR=%REPO_ROOT%\src\maps\obl"
set "MOD_DIR=%REPO_ROOT%\pack"
set "OUTPUT_DIR=%MOD_DIR%\maps\obl"
set "MAP_FILE=%SOURCE_DIR%\%MAP_NAME%.map"
set "BSP_FILE=%OUTPUT_DIR%\%MAP_NAME%.bsp"
set "PRT_FILE=%OUTPUT_DIR%\%MAP_NAME%.prt"
set "LEAK_PRT_FILE=%OUTPUT_DIR%\%MAP_NAME%.leak.prt"
set "PTS_FILE=%OUTPUT_DIR%\%MAP_NAME%.pts"

if not exist "%MAP_FILE%" (
    echo Map source not found: "%MAP_FILE%"
    exit /b 2
)

if not exist "%MOD_DIR%" (
    echo Mod directory not found: "%MOD_DIR%"
    exit /b 3
)

call :resolveTool QBSP qbsp.exe || exit /b 10
call :resolveVis VIS || exit /b 11
call :resolveLight LIGHT || exit /b 12
call :resolveBaseQ2 || exit /b 13

if not exist "%OUTPUT_DIR%" mkdir "%OUTPUT_DIR%"
if errorlevel 1 (
    echo Failed to create output directory: "%OUTPUT_DIR%"
    exit /b 14
)

if exist "%PRT_FILE%" del /q "%PRT_FILE%"
if exist "%LEAK_PRT_FILE%" del /q "%LEAK_PRT_FILE%"
if exist "%PTS_FILE%" del /q "%PTS_FILE%"

echo [1/3] qbsp %MAP_NAME%
"%QBSP%" -q2bsp -leaktest -nolog -nostat -nodefaultpaths -path "%BASEQ2_DIR%" -path "%MOD_DIR%" "%MAP_FILE%" "%BSP_FILE%"
if errorlevel 1 goto :toolFailed

echo [2/3] vis %MAP_NAME%
"%VIS%" -nolog -nostat -nodefaultpaths -path "%BASEQ2_DIR%" -path "%MOD_DIR%" "%BSP_FILE%"
if errorlevel 1 goto :toolFailed

echo [3/3] light %MAP_NAME%
"%LIGHT%" -nolog -emissivequality low -arghradcompat -sunsamples 32 -nostat -nodefaultpaths -path "%BASEQ2_DIR%" -path "%MOD_DIR%" -dirt -bounce 2 -soft 1 -world_units_per_luxel 8 -wrnormals -novanilla -lightgrid -lightgrid_dist 32 32 32 "%BSP_FILE%"
if errorlevel 1 goto :toolFailed

if exist "%PRT_FILE%" del /q "%PRT_FILE%"
if exist "%LEAK_PRT_FILE%" del /q "%LEAK_PRT_FILE%"
if exist "%PTS_FILE%" del /q "%PTS_FILE%"
if exist "%OUTPUT_DIR%\%MAP_NAME%.texinfo.json" del /q "%OUTPUT_DIR%\%MAP_NAME%.texinfo.json"
if exist "%OUTPUT_DIR%\%MAP_NAME%.log" del /q "%OUTPUT_DIR%\%MAP_NAME%.log"
if exist "%OUTPUT_DIR%\%MAP_NAME%-qbsp.log" del /q "%OUTPUT_DIR%\%MAP_NAME%-qbsp.log"
if exist "%OUTPUT_DIR%\%MAP_NAME%-vis.log" del /q "%OUTPUT_DIR%\%MAP_NAME%-vis.log"
if exist "%OUTPUT_DIR%\%MAP_NAME%-light.log" del /q "%OUTPUT_DIR%\%MAP_NAME%-light.log"

echo Build complete: "%BSP_FILE%"
exit /b 0

:toolFailed
set "FAILED_CODE=%ERRORLEVEL%"
echo Build failed for %MAP_NAME% with exit code %FAILED_CODE%.
exit /b %FAILED_CODE%

:resolveVis
call :resolveTool %~1 vmt-vis.exe >nul 2>&1 && exit /b 0
call :resolveTool %~1 vis.exe && exit /b 0
exit /b 1

:resolveLight
call :resolveTool %~1 vmt-light.exe >nul 2>&1 && exit /b 0
call :resolveTool %~1 light.exe && exit /b 0
exit /b 1

:resolveTool
set "%~1="
if defined REBLIVION_ERICW_DIR if exist "%REBLIVION_ERICW_DIR%\%~2" set "%~1=%REBLIVION_ERICW_DIR%\%~2"
if not defined %~1 if exist "C:\_quake-env\%~2" set "%~1=C:\_quake-env\%~2"
if not defined %~1 if exist "%REPO_ROOT%\editor\netradiant-custom\ericw\%~2" set "%~1=%REPO_ROOT%\editor\netradiant-custom\ericw\%~2"
if not defined %~1 for %%I in ("%~2") do if not "%%~$PATH:I"=="" set "%~1=%%~$PATH:I"
if defined %~1 exit /b 0

echo Could not locate %~2.
echo Set REBLIVION_ERICW_DIR, place the binaries in "%REPO_ROOT%\editor\netradiant-custom\ericw", or add them to PATH.
exit /b 1

:resolveBaseQ2
set "BASEQ2_DIR="
if defined REBLIVION_BASEQ2 if exist "%REBLIVION_BASEQ2%" set "BASEQ2_DIR=%REBLIVION_BASEQ2%"
if not defined BASEQ2_DIR if defined QUAKE2_BASEQ2 if exist "%QUAKE2_BASEQ2%" set "BASEQ2_DIR=%QUAKE2_BASEQ2%"
if not defined BASEQ2_DIR if exist "%ProgramFiles(x86)%\Steam\steamapps\common\Quake 2\rerelease\baseq2" set "BASEQ2_DIR=%ProgramFiles(x86)%\Steam\steamapps\common\Quake 2\rerelease\baseq2"
if not defined BASEQ2_DIR if exist "%ProgramFiles%\Steam\steamapps\common\Quake 2\rerelease\baseq2" set "BASEQ2_DIR=%ProgramFiles%\Steam\steamapps\common\Quake 2\rerelease\baseq2"
if defined BASEQ2_DIR exit /b 0

echo Could not locate a Quake II rerelease baseq2 directory.
echo Set REBLIVION_BASEQ2 or QUAKE2_BASEQ2 to the full path of your baseq2 folder.
exit /b 1
