import json
from pathlib import Path
import re
import shutil
import subprocess
import unittest


REPO_ROOT = Path(__file__).resolve().parent.parent
LAUNCH_JSON_PATH = REPO_ROOT / ".vscode" / "launch.json"
TASKS_JSON_PATH = REPO_ROOT / ".vscode" / "tasks.json"
LAUNCHER_SCRIPT_PATH = REPO_ROOT / "tools" / "launch_reblivion.ps1"
MAPDB_PATH = REPO_ROOT / "pack" / "mapdb.json"

VALID_CPPVSDBG_CONSOLES = {
    "internalConsole",
    "integratedTerminal",
    "externalTerminal",
    "newExternalWindow",
}


class VscodeLaunchRegressionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.launch_data = json.loads(LAUNCH_JSON_PATH.read_text(encoding="utf-8"))
        cls.tasks_data = json.loads(TASKS_JSON_PATH.read_text(encoding="utf-8"))
        cls.mapdb = json.loads(MAPDB_PATH.read_text(encoding="utf-8"))
        cls.launcher_script = LAUNCHER_SCRIPT_PATH.read_text(encoding="utf-8")

    def test_standard_launch_configs_avoid_debugger_forced_windowed_mode(self) -> None:
        configs = self.launch_data.get("configurations")
        self.assertIsInstance(configs, list)
        self.assertGreaterEqual(len(configs), 33)

        task_labels = {task["label"] for task in self.tasks_data.get("tasks", [])}
        play_configs = [
            cfg for cfg in configs
            if cfg["name"] not in ("REBLIVION (Attach Debugger)", "REBLIVION (Debug - Windowed)")
        ]
        self.assertEqual(len(play_configs), 31)
        self.assertEqual(play_configs[0]["name"], "REBLIVION")

        for cfg in play_configs:
            name = cfg["name"]
            self.assertEqual(
                cfg.get("type"),
                "node-terminal",
                f"{name!r} must not attach cppvsdbg directly (KEX forces windowed mode when IsDebuggerPresent() is true)",
            )
            self.assertEqual(cfg.get("request"), "launch", f"{name!r} must be a launch config")
            self.assertIs(cfg.get("autoAttachChildProcesses"), False, f"{name!r} should disable JS auto-attach")
            self.assertIn(cfg.get("preLaunchTask"), task_labels, f"{name!r} references unknown preLaunchTask")
            command = cfg.get("command", "")
            self.assertIn(r"${workspaceFolder}\tools\launch_reblivion.ps1", command, f"{name!r} must use launch_reblivion.ps1")
            self.assertTrue(
                command.endswith(" ; if ($?) { exit }"),
                f"{name!r} should auto-close transient terminal on success",
            )

    def test_cppvsdbg_configs_are_explicit_and_schema_valid(self) -> None:
        configs_by_name = {cfg["name"]: cfg for cfg in self.launch_data["configurations"]}

        attach_cfg = configs_by_name.get("REBLIVION (Attach Debugger)")
        self.assertIsNotNone(attach_cfg)
        self.assertEqual(attach_cfg.get("type"), "cppvsdbg")
        self.assertEqual(attach_cfg.get("request"), "attach")
        self.assertEqual(attach_cfg.get("processId"), "${command:pickProcess}")
        self.assertIn(".install\\reblivion", attach_cfg.get("symbolSearchPath", ""))

        debug_cfg = configs_by_name.get("REBLIVION (Debug - Windowed)")
        self.assertIsNotNone(debug_cfg)
        self.assertEqual(debug_cfg.get("type"), "cppvsdbg")
        self.assertEqual(debug_cfg.get("request"), "launch")
        self.assertIn(debug_cfg.get("console"), VALID_CPPVSDBG_CONSOLES)
        self.assertIn(".install\\reblivion", debug_cfg.get("symbolSearchPath", ""))

        for cfg in self.launch_data["configurations"]:
            if cfg.get("type") == "cppvsdbg" and "console" in cfg:
                self.assertIsInstance(cfg["console"], str)
                self.assertIn(cfg["console"], VALID_CPPVSDBG_CONSOLES)

    def test_launch_configs_cover_all_campaign_and_dm_maps(self) -> None:
        play_commands = {
            cfg["name"]: cfg["command"]
            for cfg in self.launch_data["configurations"]
            if cfg.get("type") == "node-terminal"
        }
        launched_maps: dict[str, bool] = {}
        for command in play_commands.values():
            match = re.search(r'-GameMap "([^"]+)"', command)
            if match:
                launched_maps[match.group(1)] = "-Deathmatch" in command

        expected_sp_maps = set()
        expected_dm_maps = set()
        for entry in self.mapdb["maps"]:
            bsp = entry["bsp"]
            if entry.get("dm"):
                expected_dm_maps.add(bsp)
            elif entry.get("sp"):
                continue
            elif bsp == "obintro.cin":
                expected_sp_maps.add("*obintro.cin+obl/huba")
            else:
                expected_sp_maps.add(bsp)

        for bsp in expected_sp_maps:
            self.assertIn(bsp, launched_maps, f"Missing SP VS Code launch config for {bsp}")
            self.assertFalse(launched_maps[bsp], f"SP map {bsp} should not pass -Deathmatch")

        for bsp in expected_dm_maps:
            self.assertIn(bsp, launched_maps, f"Missing MP VS Code launch config for {bsp}")
            self.assertTrue(launched_maps[bsp], f"MP map {bsp} must pass -Deathmatch")

    def test_launcher_script_disables_positional_binding_for_shell_compat(self) -> None:
        self.assertIn("PositionalBinding = $false", self.launcher_script)
        self.assertIn("Start-Process", self.launcher_script)
        self.assertIn("ValueFromRemainingArguments = $true", self.launcher_script)

    @unittest.skipUnless(shutil.which("powershell.exe"), "Windows PowerShell required")
    def test_launcher_script_dry_run_modes(self) -> None:
        cases = [
            (
                [],
                "+set game reblivion +set developer 1",
            ),
            (
                ["-GameMap", "*obintro.cin+obl/huba"],
                '+set game reblivion +set developer 1 +set deathmatch 0 +set coop 0 +set maxclients 1 +gamemap "*obintro.cin+obl/huba"',
            ),
            (
                ["-GameMap", "obl/centrifuge", "-Deathmatch"],
                "+set game reblivion +set developer 1 +set deathmatch 1 +set coop 0 +set maxclients 8 +gamemap obl/centrifuge",
            ),
        ]

        for extra_args, expected_args in cases:
            completed = subprocess.run(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(LAUNCHER_SCRIPT_PATH),
                    *extra_args,
                    "-DryRun",
                ],
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertIn(f"ARGS: {expected_args}", completed.stdout)
