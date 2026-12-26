from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from test_standalone_app import add_boss_files, make_game, write
from test_standalone_boss_build import FakeBossToolchain
from tools import build_standalone_randomizer as builder
from tools.bb_standalone_app.pipeline import (
    ENEMY_WRITER_NAME, ITEM_WRITER_NAME, RandomizerPipeline, RandomizerRequest,
)
from tools.bb_standalone_app.settings import AppDirs
from tools.build_standalone_randomizer import BossOptions, chalice_requirements
from tools.export_standalone_mod import package_name, validate_overlay

ROOT = Path(__file__).resolve().parents[1]
ENTRY_PATH = ROOT / "packaging/standalone_entry.py"
ENTRY_SPEC = importlib.util.spec_from_file_location("standalone_entry", ENTRY_PATH)
if ENTRY_SPEC is None or ENTRY_SPEC.loader is None:
    raise RuntimeError(f"cannot load standalone entry: {ENTRY_PATH}")
standalone_entry = importlib.util.module_from_spec(ENTRY_SPEC)
ENTRY_SPEC.loader.exec_module(standalone_entry)
GAMEPARAM = "param/gameparam/gameparam.parambnd.dcx"
PARAMDEF = "paramdef/paramdef.paramdefbnd.dcx"


def tree(root: Path | None) -> dict[str, bytes] | None:
    if root is None:
        return None
    return {path.relative_to(root).as_posix(): path.read_bytes()
            for path in sorted(root.rglob("*")) if path.is_file()}


class CommandLineBuildTests(unittest.TestCase):
    """``BloodborneRandomizer.exe build`` resolves and stages like the desktop app."""

    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.root = Path(self._temp.name).resolve()
        self.package = self.root / "package"
        self.item_writer = write(self.package / "tools" / ITEM_WRITER_NAME, b"item writer")
        self.enemy_writer = write(self.package / "tools" / ENEMY_WRITER_NAME, b"enemy writer")
        self.output = self.root / "out" / "overlay"
        self.configs = []
        self.staged = []

    def tearDown(self):
        self._temp.cleanup()

    def capture(self, config, **_options):
        # Staged copies are removed after the build, so record them now.
        self.configs.append(config)
        self.staged.append({name: tree(getattr(config, name))
                            for name in ("maps", "scripts", "events", "sfx", "characters")})
        return {"files": [{}]}

    def run_cli(self, *options: str, game: Path | None = None):
        game = game or make_game(self.root / "games")
        arguments = ["build", "--game-root", str(game), "--seed", "cli-seed",
                     "--output", str(self.output), *options]
        with patch("tools.export_standalone_mod.validate_overlay"), \
                patch("tools.build_standalone_randomizer.build", side_effect=self.capture), \
                redirect_stdout(StringIO()) as printed:
            result = standalone_entry.main(arguments, package_root=self.package)
        self.assertEqual(0, result)
        self.assertFalse(list(self.output.parent.glob(".bb-standalone-*")))
        return self.configs[-1], self.staged[-1], printed.getvalue()

    def test_split_install_reads_the_update_over_the_base_game(self):
        base = make_game(self.root / "games")
        add_boss_files(base)
        for selected in (base, base / "dvdroot_ps4", base.with_name("CUSA03173-UPDATE")):
            with self.subTest(selected=selected.name):
                config, staged, printed = self.run_cli(
                    "--randomize-enemies", game=selected)
                patch_root = base.with_name("CUSA03173-UPDATE") / "dvdroot_ps4"
                self.assertEqual(patch_root / GAMEPARAM, config.gameparam)
                self.assertEqual(base / "dvdroot_ps4" / PARAMDEF, config.paramdef)
                self.assertEqual({"m21_00_00_00.msb.dcx": b"patched map 21",
                                  "m22_00_00_00.msb.dcx": b"base map 22"}, staged["maps"])
                self.assertEqual({"m21_00_00_00.luabnd.dcx": b"base ai 21"}, staged["scripts"])
                self.assertIsNotNone(config.wakeup_event)
                self.assertEqual(BossOptions(), config.boss_options)
                self.assertEqual((self.item_writer, self.enemy_writer),
                                 (config.item_writer, config.enemy_writer))
                self.assertEqual((True, True, True), (
                    config.enemy_options.enabled, config.enemy_options.expanded_coverage,
                    config.enemy_options.normalize_scaling))
                self.assertIn("CUSA03173-UPDATE", printed)

    def test_merged_item_only_build_needs_no_enemy_inputs(self):
        base = make_game(self.root / "merged", split=False, enemies=False)
        config, staged, _printed = self.run_cli(game=base / "dvdroot_ps4")
        self.assertEqual(base / "dvdroot_ps4" / GAMEPARAM, config.gameparam)
        self.assertEqual({"maps": None, "scripts": None, "events": None, "sfx": None,
                          "characters": None}, staged)
        self.assertEqual((False, None, None), (config.enemy_options.enabled,
                                               config.enemy_writer, config.wakeup_event))

    def test_boss_build_stages_only_the_layered_files_boss_shuffle_reads(self):
        base = make_game(self.root / "games")
        add_boss_files(base)
        write(base / "dvdroot_ps4/chr/c9999.chrbnd.dcx", b"not read by boss shuffle")
        config, staged, _printed = self.run_cli(
            "--randomize-enemies", "--randomize-bosses", "--boss-pool", "good",
            "--no-winter-lanterns", game=base)
        # The former good pool is now the Good preset of a custom selection.
        from tools.bb_enemizer.boss_selection import normalize_selection
        self.assertEqual(BossOptions(True, "custom", True, normalize_selection(["preset:good"])),
                         config.boss_options)
        self.assertIsNone(config.wakeup_event)
        self.assertEqual(b"patched event 21", staged["events"]["m21_00_00_00.emevd.dcx"])
        self.assertNotIn("notes.emevd.dcx", staged["events"])
        self.assertEqual({"frpg_sfxbnd_m24.ffxbnd.dcx": b"patched sfx 24",
                          "frpg_sfxbnd_m29a.ffxbnd.dcx": b"base sfx 29a"}, staged["sfx"])
        self.assertEqual(["c2570.anibnd.dcx"], sorted(staged["characters"]))
        for relative in chalice_requirements()[1]:
            self.assertIn(relative, staged["maps"])

    def test_boss_only_cli_stages_boss_inputs_without_item_or_ordinary_categories(self):
        base = make_game(self.root / "boss-only")
        add_boss_files(base)
        config, staged, _printed = self.run_cli(
            "--no-randomize-items", "--randomize-bosses", game=base)
        self.assertFalse(config.randomize_items)
        self.assertFalse(config.enemy_options.enabled)
        self.assertEqual(BossOptions(True, "reviewed", False), config.boss_options)
        self.assertIsNone(config.item_writer)
        self.assertIsNotNone(config.enemy_writer)
        self.assertIsNotNone(staged["maps"])
        self.assertIsNotNone(staged["scripts"])
        self.assertIsNotNone(staged["events"])
        self.assertIsNotNone(staged["sfx"])
        self.assertIsNotNone(staged["characters"])

    def test_development_overrides_replace_game_inputs(self):
        base = make_game(self.root / "games", enemies=False)
        maps = write(self.root / "dev/maps/m99_00_00_00.msb.dcx", b"dev map").parent
        scripts = write(self.root / "dev/script/m99_00_00_00.luabnd.dcx", b"dev ai").parent
        events = write(self.root / "dev/event/common.emevd.dcx", b"dev event").parent
        sfx = write(self.root / "dev/sfx/frpg_sfxbnd_m24.ffxbnd.dcx", b"dev sfx").parent
        characters = write(self.root / "dev/chr/c2570.anibnd.dcx", b"dev chr").parent
        writer = write(self.root / "dev/EnemyWriter.dll", b"dev writer")
        dotnet = write(self.root / "dev/dotnet.exe", b"dotnet")
        config, staged, _printed = self.run_cli(
            "--randomize-enemies", "--randomize-bosses", "--maps", str(maps),
            "--enemy-scripts", str(scripts),
            "--boss-events", str(events), "--boss-sfx", str(sfx),
            "--boss-characters", str(characters), "--enemy-writer", str(writer),
            "--dotnet", str(dotnet), game=base)
        self.assertEqual((maps, scripts, events, sfx, characters, writer, dotnet), (
            config.maps, config.scripts, config.events, config.sfx, config.characters,
            config.enemy_writer, config.dotnet))
        self.assertEqual({"m99_00_00_00.msb.dcx": b"dev map"}, staged["maps"])
        self.assertEqual([sfx, characters], [
            next(iter(files.values())).parent
            for files in (config.effect_banks, config.effect_characters)])

    def test_options_that_only_weaken_a_seed_are_not_offered(self):
        parser = standalone_entry._build_parser()
        required = ["--game-root", "g", "--seed", "s", "--output", "o"]
        for removed in ("--reduced-item-pool", "--normalize-enemy-scaling",
                        "--no-normalize-enemy-scaling", "--expanded-coverage",
                        "--preserve-locomotion", "--enemy-seed=x", "--shuffle-bosses",
                        "--enemy-inventory=x", "--wakeup-event=x"):
            with self.subTest(option=removed), redirect_stderr(StringIO()), \
                    self.assertRaises(SystemExit):
                parser.parse_args(required + [removed])
        game = make_game(self.root / "games")
        add_boss_files(game)
        config, _staged, _printed = self.run_cli("--randomize-enemies", game=game)
        enemy = config.enemy_options
        self.assertEqual((True, True, False), (
            enemy.normalize_scaling, enemy.expanded_coverage, enemy.preserve_locomotion))
        self.assertTrue(config.item_options.full_item_pool)

    def test_invalid_combinations_refuse_before_reading_the_game(self):
        for options, message in (
            (["--no-winter-lanterns"], "--no-winter-lanterns requires --randomize-enemies"),
            (["--no-winter-lanterns", "--randomize-enemies", "--no-enhancements"],
             "--no-winter-lanterns with --no-enhancements requires --randomize-bosses"),
            (["--boss-pool", "good"], "--boss-pool good requires --randomize-bosses"),
            (["--no-randomize-items"], "select at least one randomization category"),
        ):
            with self.subTest(options=options), redirect_stderr(StringIO()) as errors, \
                    self.assertRaises(SystemExit) as raised:
                standalone_entry.main(["build", "--game-root", str(self.root / "absent"),
                                       "--seed", "s", "--output", str(self.output), *options],
                                      package_root=self.package)
            self.assertEqual(2, raised.exception.code)
            self.assertIn(message, errors.getvalue())
        self.assertFalse(self.configs)

    def test_output_inside_the_game_folder_is_refused(self):
        base = make_game(self.root / "games")
        self.output = base.with_name("CUSA03173-UPDATE") / "overlay"
        with patch("tools.build_standalone_randomizer.build", side_effect=self.capture), \
                self.assertRaisesRegex(ValueError, "must be separate"):
            standalone_entry.main(["build", "--game-root", str(base), "--seed", "s",
                                   "--output", str(self.output)], package_root=self.package)
        self.assertFalse(self.configs)


class FrozenToolchain(FakeBossToolchain):
    """The fake native steps, accepting the frozen executable's self-dispatch."""

    DISPATCH = {"--internal-enemy-planner": "tools.bb_enemizer.cli",
                "--internal-boss-builder": "tools.standalone_boss_builder"}

    def __call__(self, command, **kwargs):
        command = [str(part) for part in command]
        if len(command) > 1 and command[1] in self.DISPATCH:
            command = [command[0], "-m", self.DISPATCH[command[1]], *command[2:]]
        return super().__call__(command, **kwargs)


class SharedSeedIdentityTests(unittest.TestCase):
    """The same seed gets the same package from either frozen executable."""

    seed = "Shared-Seed"

    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.root = Path(self._temp.name).resolve()
        self.package = self.root / "package"
        write(self.package / "tools" / ITEM_WRITER_NAME, b"item writer")
        write(self.package / "tools" / ENEMY_WRITER_NAME, b"enemy writer")
        self.console = write(self.package / "BloodborneRandomizer.exe", b"console bootloader+code")
        self.windowed = write(self.package / "BloodborneRandomizerGUI.exe",
                              b"windowed bootloader+code")
        self.base = make_game(self.root / "games")
        add_boss_files(self.base)
        self.mods = self.root / "BBLauncher" / "Mods"
        self.mods.mkdir(parents=True)
        self.inventory = write(self.root / "private-fixture/inventory.tsv", b"synthetic slots")
        self.toolchain = FrozenToolchain(self)
        self.real_build = builder.build

    def tearDown(self):
        self._temp.cleanup()

    def plan(self, seed, sources, options):
        return {"format": "bb-standalone-item-plan-v1", "seed": seed,
                "generator_build": "test-build", "options": {},
                "source_hashes": dict(sources), "catalog_sha256": "0" * 64,
                "placements": [{}], "unsupported": []}

    def fake_build(self, config, **_options):
        return self.real_build(config, runner=self.toolchain, planner=self.plan)

    def frozen_as(self, executable: Path):
        return (patch.object(sys, "frozen", True, create=True),
                patch.object(sys, "executable", str(executable)),
                patch("tools.build_standalone_randomizer.build", side_effect=self.fake_build))

    def test_gui_and_cli_builds_share_identity_and_package_name(self):
        frozen, executable, build = self.frozen_as(self.windowed)
        with frozen, executable, build:
            pipeline = RandomizerPipeline(package_root=self.package,
                                          dirs=AppDirs(self.root / "appdata"))
            gui = pipeline.run(RandomizerRequest(
                game_folder=str(self.base), mods_folder=str(self.mods), seed=self.seed,
                randomize_enemies=True), lambda _line: None)
        output = self.root / "cli" / "overlay"
        frozen, executable, build = self.frozen_as(self.console)
        with frozen, executable, build as build_call, redirect_stdout(StringIO()), patch(
            "tools.bb_standalone_app.pipeline.subprocess_runner"
        ) as runner_factory:
            self.assertEqual(0, standalone_entry.main(
                ["build", "--game-root", str(self.base / "dvdroot_ps4"), "--seed", self.seed,
                 "--output", str(output), "--randomize-enemies", "--no-enhancements"],
                package_root=self.package))
            runner_factory.assert_called_once_with(print)
            self.assertIs(build_call.call_args.kwargs["runner"], runner_factory.return_value)
        identity = "standalone-build-identity.json"
        gui_identity = json.loads((gui.overlay_path / identity).read_text(encoding="utf-8"))
        self.assertEqual((gui.overlay_path / identity).read_bytes(),
                         (output / identity).read_bytes())
        self.assertEqual(gui.package_name, package_name(validate_overlay(output)))
        self.assertEqual(hashlib.sha256(b"patched gameparam").hexdigest(),
                         gui_identity["source_hashes"]["dvdroot_ps4/" + GAMEPARAM])
        # The frozen hash still binds the shipped code: both twin executables.
        tools = gui_identity["tool_hashes"]
        self.assertEqual(tools["item_planner"], tools["enemy_planner"])
        for single in (self.console, self.windowed):
            self.assertNotEqual(hashlib.sha256(single.read_bytes()).hexdigest(),
                                tools["item_planner"])


class StandalonePackageTests(unittest.TestCase):
    def test_export_and_verify_delegate_to_the_hardened_exporter(self):
        for command in ("export", "verify"):
            with self.subTest(command=command), patch(
                "tools.export_standalone_mod.main", return_value=17
            ) as export_main:
                arguments = [command, "--sentinel"]
                self.assertEqual(17, standalone_entry.main(arguments))
                export_main.assert_called_once_with(arguments)

    def test_hidden_enemy_planner_dispatch_supports_frozen_self_execution(self):
        with patch("tools.bb_enemizer.cli.main", return_value=9) as planner_main:
            result = standalone_entry.main(
                ["--internal-enemy-planner", "--seed", "internal"]
            )
        self.assertEqual(9, result)
        planner_main.assert_called_once_with(["--seed", "internal"])

    def test_hidden_boss_builder_dispatch_supports_frozen_self_execution(self):
        with patch("tools.standalone_boss_builder.main", return_value=4) as boss_main:
            result = standalone_entry.main(["--internal-boss-builder", "--pool", "good"])
        self.assertEqual(4, result)
        boss_main.assert_called_once_with(["--pool", "good"])

    def test_package_script_is_self_contained_pinned_and_network_runtime_free(self):
        script = (ROOT / "packaging/build_standalone.ps1").read_text(encoding="utf-8")
        # The writers build from the repo alone; no external format library is pinned or fetched.
        self.assertNotIn("SoulsFormats", script)
        self.assertIn('pythonVersion.Trim() -ne "3.12"', script)
        self.assertIn("--self-contained true", script)
        self.assertIn("-p:PublishSingleFile=true", script)
        self.assertIn('PackageName = "BBStandaloneItemWriter.exe"', script)
        self.assertIn('PackageName = "BBStandaloneEnemyWriter.exe"', script)
        self.assertIn('"--console", "--onedir"', script)
        self.assertIn('"--exclude-module", "BaseClasses"', script)
        self.assertIn('"--exclude-module", "worlds.bloodborne.client"', script)
        self.assertIn('includes_archipelago_runtime = $false', script)
        self.assertIn('includes_player_game_files = $false', script)
        self.assertNotIn("bb_inputs.db", script)
        self.assertIn("includes_pinned_research_bundle = $false", script)
        self.assertIn("includes_raw_game_data = $false", script)
        self.assertIn("includes_decompiled_event_scripts = $false", script)
        self.assertIn("boss_shuffle_gameplay_tested = $false", script)
        self.assertNotIn("build_launcher.ps1", script)
        self.assertNotIn("BBLauncher-AP", script)

    def test_package_excludes_private_corpus_and_runs_distribution_gate(self):
        script = (ROOT / 'packaging/build_standalone.ps1').read_text(encoding='utf-8')
        for name in ('standalone_enemy_inventory.tsv', 'standalone_scaling_params.json',
                     'standalone_boss_inputs.sqlite', 'archetype_facts.json'):
            self.assertNotIn(name, script)
        self.assertIn('Where-Object { $_.Name -ne "native_event_catalog.json" }', script)
        for name in ('native_routes_base.json', 'native_routes_update.json', 'native_plan_templates.json'):
            self.assertIn(name, script)
        self.assertIn('distribution_audit.py', script)
        # Writers link only in-repo MIT code (BBFormats): no native source snapshot ships.
        self.assertNotIn('source-native', script)

    def test_package_script_adds_windowed_twin_and_expanded_release_data(self):
        script = (ROOT / "packaging/build_standalone.ps1").read_text(encoding="utf-8")
        self.assertIn('$guiName = "BloodborneRandomizerGUI"', script)
        self.assertIn('if ($_ -ceq "--console") { "--windowed" }', script)
        self.assertIn("packaging\\merge_windowed_twin.py", script)
        self.assertIn('"--exclude-module", "bb_launcher"', script)
        self.assertIn('@("contracts", "spawns", "chara", "wakeup", "scripted")', script)
        self.assertIn("release_$tranche.json", script)
        self.assertEqual(standalone_entry.GUI_EXECUTABLE, "BloodborneRandomizerGUI.exe")

    def test_no_arguments_or_gui_command_opens_the_desktop_app(self):
        for arguments in ([], ["gui"]):
            with self.subTest(arguments=arguments), patch.object(
                standalone_entry, "launch_gui", return_value=0
            ) as launch:
                self.assertEqual(0, standalone_entry.main(arguments,
                                                          package_root=Path("pkg")))
                launch.assert_called_once_with(Path("pkg"))

    def test_console_executable_hands_off_to_windowed_twin(self):
        calls = []
        twin = Path("pkg") / standalone_entry.GUI_EXECUTABLE
        with patch.object(standalone_entry, "_windowed_twin", return_value=twin):
            result = standalone_entry.launch_gui(
                Path("pkg"), popen=lambda *args, **kwargs: calls.append((args, kwargs)))
        self.assertEqual(0, result)
        (command,), options = calls[0]
        self.assertEqual([str(twin)], command)
        self.assertEqual(standalone_entry.DETACHED_PROCESS
                         | standalone_entry.CREATE_NEW_PROCESS_GROUP,
                         options["creationflags"])
        self.assertIsNone(standalone_entry._windowed_twin(Path("pkg")))

    def test_readme_describes_existing_bblauncher_flow_and_safety_boundary(self):
        readme = (ROOT / "packaging/STANDALONE-README.txt").read_text(
            encoding="utf-8"
        )
        for command in (" build `", " export `", " verify `"):
            self.assertIn(command, readme)
        self.assertIn("BloodborneRandomizerGUI.exe", readme)
        self.assertIn("Mod Manager", readme)
        self.assertLess(readme.index("Randomize"), readme.index(" build `"))
        self.assertIn("BBLauncher\\Mods", readme)
        self.assertIn("never activates the package", readme)
        self.assertIn("does not claim that", readme)
        self.assertNotIn("BBLauncher-AP", readme)

    def test_source_entry_help_runs_without_python_site_or_network_runtime(self):
        completed = subprocess.run(
            [
                sys.executable,
                "-S",
                str(ROOT / "packaging/standalone_entry.py"),
                "--help",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(0, completed.returncode, completed.stderr)
        self.assertIn("build", completed.stdout)
        self.assertIn("export", completed.stdout)
        self.assertIn("verify", completed.stdout)


MERGE_PATH = ROOT / "packaging/merge_windowed_twin.py"
MERGE_SPEC = importlib.util.spec_from_file_location("merge_windowed_twin", MERGE_PATH)
if MERGE_SPEC is None or MERGE_SPEC.loader is None:
    raise RuntimeError(f"cannot load windowed twin merger: {MERGE_PATH}")
merge_windowed_twin = importlib.util.module_from_spec(MERGE_SPEC)
MERGE_SPEC.loader.exec_module(merge_windowed_twin)


class WindowedTwinMergeTests(unittest.TestCase):
    def onedir(self, root: Path, name: str, *, order: tuple[str, ...] = ("a.pyc", "b.pyc"),
               runtime: bytes = b"python312") -> Path:
        dist = root / name
        contents = dist / "_internal"
        (contents / "tcl").mkdir(parents=True)
        (contents / "python312.dll").write_bytes(runtime)
        (contents / "tcl" / "init.tcl").write_bytes(b"tcl")
        with zipfile.ZipFile(contents / "base_library.zip", "w") as archive:
            for member in order:
                archive.writestr(member, member.encode("utf-8"))
        (dist / f"{name}.exe").write_bytes(name.encode("utf-8"))
        return dist

    def test_twin_shares_runtime_when_only_base_library_order_differs(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            console = self.onedir(root / "c", "BloodborneRandomizer")
            windowed = self.onedir(root / "w", "BloodborneRandomizerGUI",
                                   order=("b.pyc", "a.pyc"))
            target = merge_windowed_twin.merge(console, windowed, "BloodborneRandomizerGUI.exe")
            self.assertEqual(b"BloodborneRandomizerGUI", target.read_bytes())
            self.assertEqual(console, target.parent)
            with self.assertRaisesRegex(ValueError, "refusing to overwrite"):
                merge_windowed_twin.merge(console, windowed, "BloodborneRandomizerGUI.exe")

    def test_any_runtime_difference_refuses_the_merge(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            console = self.onedir(root / "c", "BloodborneRandomizer")
            windowed = self.onedir(root / "w", "BloodborneRandomizerGUI", runtime=b"other")
            (windowed / "_internal" / "extra.pyd").write_bytes(b"extra")
            self.assertEqual(1, merge_windowed_twin.main([
                "--console-dist", str(console), "--windowed-dist", str(windowed),
                "--executable", "BloodborneRandomizerGUI.exe",
            ]))
            self.assertEqual(["extra.pyd", "python312.dll"],
                             merge_windowed_twin.contents_differences(
                                 console / "_internal", windowed / "_internal"))
            self.assertFalse((console / "BloodborneRandomizerGUI.exe").exists())


if __name__ == "__main__":
    unittest.main()
