"""Boss shuffle composition in the standalone builder (native steps faked)."""
from __future__ import annotations

import hashlib
import json
import subprocess
import unittest
import tempfile
from unittest.mock import patch
from dataclasses import replace
from pathlib import Path

from tests import test_standalone_build as base
from tools.bb_standalone.schema import GAMEPARAM_PATH
from tools.build_standalone_randomizer import (
    NATIVE_PLANS,
    BossOptions,
    EnemyOptions,
    _parse_args,
    boss_event_requirements,
    build,
    chalice_requirements,
)
from tools.export_standalone_mod import export_zip, validate_overlay, verify_export

EVENT = "m24_01_00_00.emevd.dcx"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, sort_keys=True), encoding="utf-8")


def value(command: list[str], flag: str) -> str:
    return command[command.index(flag) + 1]


class FakeBossToolchain(base.FakeToolchain):
    """Adds the boss builder: it writes an overlay shaped like the native one."""

    def __init__(self, fixture) -> None:
        super().__init__(fixture)
        self.extra_file: str | None = None
        self.wrong_original = False
        self.nothing_to_scale = False

    def __call__(self, command, **kwargs):
        command = [str(value) for value in command]
        if "tools.standalone_boss_builder" not in command:
            if "tools.bb_enemizer.cli" in command:
                result = super().__call__(command, **kwargs)
                output = Path(command[command.index("--output") + 1])
                plan = json.loads(output.read_text(encoding="utf-8"))
                plan["options"]["no_winter_lanterns"] = "--no-winter-lanterns" in command
                if "scripted" in plan["options"]["release_tranches"]:
                    plan["scripted_fallbacks"] = [{"logical_key": "m24_00_00_00:c2700_0001"}]
                output.write_text(json.dumps(plan), encoding="utf-8")
                return result
            return super().__call__(command, **kwargs)
        self.commands.append(command)
        stage = Path(value(command, "--output"))
        if stage.exists():
            raise AssertionError("boss builder output must not exist")
        binder = Path(value(command, "--gameparam"))
        scaled = "--no-scaling" not in command
        ordinary = (json.loads(Path(value(command, "--ordinary-plan")).read_text(encoding="utf-8"))
                    if "--ordinary-plan" in command else {
                        "format": "bb-enemizer-plan-v2", "seed": value(command, "--seed"),
                        "options": {}, "scaling": {"enabled": scaled},
                    })
        files = {
            GAMEPARAM_PATH: (b"boss-scaled:" if scaled else b"") + binder.read_bytes(),
            "dvdroot_ps4/map/MapStudio/m24_01_00_00.msb.dcx": b"boss map",
            "dvdroot_ps4/script/m24_01_00_00.luabnd.dcx": b"boss ai",
            f"dvdroot_ps4/event/{EVENT}": b"boss event",
            "dvdroot_ps4/sfx/frpg_sfxbnd_m24.ffxbnd.dcx": b"boss sfx",
            # Character effects merge into the exact subarea bank their map loads.
            "dvdroot_ps4/sfx/frpg_sfxbnd_m24_02.ffxbnd.dcx": b"boss subarea sfx",
        }
        if self.extra_file:
            files[self.extra_file] = b"unexpected"
        for relative, data in files.items():
            (stage / relative).parent.mkdir(parents=True, exist_ok=True)
            (stage / relative).write_bytes(data)
        combined = dict(ordinary)
        combined.update({
            "boss_contract": {"pairs": 1}, "boss_encounters": {"format": "bb-boss-encounters-v1"},
            "wakeup_fallbacks": [],
            "boss_scripted_fallbacks": [*ordinary.get("wakeup_fallbacks", []),
                                        *ordinary.get("scripted_fallbacks", [])],
            "options": dict(ordinary["options"], **(
                {"boss_pool": "good"} if value(command, "--pool") == "good" else {})),
        })
        combined.pop("scripted_fallbacks", None)
        if "--ordinary-plan" not in command:
            combined.pop("wakeup_fallbacks")
            combined.pop("boss_scripted_fallbacks")
        if not scaled:
            combined["options"]["normalize_scaling"] = False
            combined["scaling"] = dict(combined["scaling"], enabled=False)
        if self.nothing_to_scale:
            scaled = False
            combined["scaling"] = {"enabled": False, "changes": []}
        write_json(stage / "source-enemizer-plan.json", combined)
        write_json(stage / "bb-enemizer-plan.json", dict(combined, native_scaled=scaled))
        write_json(stage / "scaling-report.json", {
            "format": "bb-enemizer-scaling-v1", "applied": scaled,
            "source_plan_sha256": digest(stage / "source-enemizer-plan.json"),
            "source_gameparam_sha256": digest(binder),
            "output_gameparam_sha256": digest(stage / GAMEPARAM_PATH),
            "output_plan_sha256": digest(stage / "bb-enemizer-plan.json"),
        })
        write_json(stage / "dvdroot_ps4/script.json", {
            "format": "bb-enemizer-ai-v1", "applied": True,
            "plan_sha256": digest(stage / "bb-enemizer-plan.json"),
            "maps": [{"map": "m24_01_00_00.luabnd.dcx", "missing_goals_after": 0,
                      "output_sha256": digest(stage / "dvdroot_ps4/script/m24_01_00_00.luabnd.dcx")}],
        })
        original = Path(value(command, "--events")) / EVENT
        rows = [{"path": path.relative_to(stage).as_posix(), "sha256": digest(path),
                 "size": path.stat().st_size}
                for path in sorted(stage.rglob("*")) if path.is_file()]
        write_json(stage / "boss-encounters-report.json", {
            "format": "bb-boss-encounters-v1", "applied": True, "runtime_validated": False,
            "encounters": [{
                "destination_event_file": EVENT,
                "original_event_sha256": "0" * 64 if self.wrong_original else digest(original),
                "output_event_sha256": digest(stage / f"dvdroot_ps4/event/{EVENT}"),
            }],
            "files": rows,
        })
        return subprocess.CompletedProcess(command, 0, "", "")


class StandaloneBossBuildTests(unittest.TestCase):
    def test_boss_builder_identity_binds_shared_resolver_adapter_and_native_runner(self):
        from tools import build_standalone_randomizer as builder

        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            for relative in (*builder.BOSS_BUILDER_SOURCES,
                             'tools/bb_enemizer/boss_sources.py',
                             'tools/bb_enemizer/chalice_source_profiles.py'):
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(relative.encode())
            with patch.object(builder, 'ROOT', root), patch.object(builder.sys, 'frozen', False, create=True):
                before = builder._boss_builder_hash()
                for relative in ('tools/bb_enemizer/boss_sources.py',
                                 'tools/bb_enemizer/chalice_source_profiles.py',
                                 'tools/native_subprocess.py'):
                    with self.subTest(relative=relative):
                        path = root / relative
                        original = path.read_bytes()
                        path.write_bytes(original + b'changed')
                        self.assertNotEqual(before, builder._boss_builder_hash())
                        path.write_bytes(original)
                        self.assertEqual(before, builder._boss_builder_hash())

    # Reuse the ordinary build fixture without inheriting its tests.
    plan = base.StandaloneBuildTests.plan
    config = base.StandaloneBuildTests.config
    tearDown = base.StandaloneBuildTests.tearDown

    def setUp(self) -> None:
        base.StandaloneBuildTests.setUp(self)
        self.toolchain = FakeBossToolchain(self)
        inputs = self.gameparam.parent
        self.events = inputs / "event"
        self.sfx = inputs / "sfx"
        self.characters = inputs / "chr"
        for directory, name, data in (
            (self.events, EVENT, b"original m24_01 event"),
            (self.events, "common.emevd.dcx", b"original common event"),
            (self.sfx, "frpg_sfxbnd_m24.ffxbnd.dcx", b"original sfx"),
            (self.characters, "c2570.anibnd.dcx", b"original animations"),
        ):
            directory.mkdir(exist_ok=True)
            (directory / name).write_bytes(data)
        for name in boss_event_requirements("reviewed", no_winter_lanterns=True):
            if not (self.events / name).exists():
                (self.events / name).write_bytes(b"original " + name.encode())

    def boss_config(self, *, scaling=True, expanded=False, pool="reviewed", lanterns=False):
        return replace(
            self.config(enemies=True, scaling=scaling), wakeup_event=None, enemy_inventory=None,
            enemy_options=EnemyOptions(enabled=True, seed="local-enemies",
                                       normalize_scaling=scaling, expanded_coverage=expanded),
            boss_options=BossOptions(enabled=True, pool=pool, no_winter_lanterns=lanterns),
            events=self.events, sfx=self.sfx, characters=self.characters,
        )

    def command(self, marker: str) -> list[str]:
        return next(command for command in self.toolchain.commands if marker in command)

    def test_boss_build_composes_items_ordinary_plan_and_boss_writer(self):
        receipt = build(self.boss_config(), runner=self.toolchain, planner=self.plan)
        planner = self.command("tools.bb_enemizer.cli")
        boss = self.command("tools.standalone_boss_builder")
        self.assertIn("--normalize-scaling", planner)
        self.assertNotIn("--bundle", planner)
        for skipped in ("--scaled", "--ai", "--wakeup-fallback"):
            self.assertFalse([command for command in self.toolchain.commands if skipped in command])
        self.assertEqual("local-enemies", value(boss, "--seed"))
        self.assertEqual("reviewed", value(boss, "--pool"))
        self.assertEqual(str(self.events), value(boss, "--events"))
        self.assertEqual(str(self.sfx), value(boss, "--sfx"))
        self.assertEqual(str(self.characters), value(boss, "--characters"))
        self.assertEqual(str(self.dotnet), value(boss, "--dotnet"))
        self.assertTrue(Path(value(boss, "--gameparam")).name.startswith("gameparam.items"))
        self.assertNotIn("--no-scaling", boss)
        for refused in ("--bundle", "--event-overrides"):
            self.assertNotIn(refused, boss)
        self.assertEqual(b"boss-scaled:items:original gameparam",
                         (self.output / GAMEPARAM_PATH).read_bytes())
        self.assertTrue((self.output / "enemy-ai-receipt.json").is_file())
        self.assertFalse((self.output / "dvdroot_ps4/script.json").exists())
        identity = json.loads((self.output / "standalone-build-identity.json").read_text())
        self.assertEqual({"enabled": True, "pool": "reviewed", "no_winter_lanterns": False},
                         identity["options"]["bosses"])
        for logical in (f"dvdroot_ps4/event/{EVENT}", "dvdroot_ps4/sfx/frpg_sfxbnd_m24.ffxbnd.dcx",
                        "dvdroot_ps4/chr/c2570.anibnd.dcx"):
            self.assertIn(logical, identity["source_hashes"])
        tools = identity["tool_hashes"]
        self.assertNotIn('boss_inputs', tools)
        self.assertNotIn('boss_data/native_event_catalog.json', tools)
        self.assertEqual(digest(NATIVE_PLANS), tools['boss_data/native_plan_templates.json'])
        self.assertIn('boss_data/native_routes_base.json', tools)
        self.assertIn('boss_data/native_routes_update.json', tools)
        self.assertIn("boss_builder", tools)
        self.assertIn("enemy_scaling_params", tools)
        self.assertEqual(digest(self.output / "bb-enemizer-plan.json"), identity["boss_plan_sha256"])
        self.assertEqual([EVENT], receipt["boss_writer"]["encounter_event_files"])
        self.assertIsNone(receipt["wakeup_writer"])
        validate_overlay(self.output)

    def test_unscaled_boss_build_still_plans_normalized_and_keeps_the_item_archive(self):
        build(self.boss_config(scaling=False), runner=self.toolchain, planner=self.plan)
        self.assertIn("--normalize-scaling", self.command("tools.bb_enemizer.cli"))
        self.assertIn("--no-scaling", self.command("tools.standalone_boss_builder"))
        self.assertEqual(b"items:original gameparam", (self.output / GAMEPARAM_PATH).read_bytes())
        identity = json.loads((self.output / "standalone-build-identity.json").read_text())
        self.assertFalse(identity["options"]["enemies"]["normalize_scaling"])

    def test_a_roster_with_nothing_to_scale_is_not_a_failed_scaling(self):
        self.toolchain.nothing_to_scale = True
        build(self.boss_config(), runner=self.toolchain, planner=self.plan)
        validate_overlay(self.output)

    def test_expanded_boss_build_adds_the_scripted_tranche_and_lanterns(self):
        build(self.boss_config(expanded=True, lanterns=True),
              runner=self.toolchain, planner=self.plan)
        planner = self.command("tools.bb_enemizer.cli")
        releases = [Path(planner[index + 1]).stem.removeprefix("release_")
                    for index, argument in enumerate(planner[:-1]) if argument == "--release-file"]
        self.assertEqual(["contracts", "spawns", "chara", "wakeup", "scripted"], releases)
        self.assertIn("--no-winter-lanterns", planner)
        identity = json.loads((self.output / "standalone-build-identity.json").read_text())
        self.assertIn("enemy_release_scripted", identity["tool_hashes"])
        self.assertTrue(identity["options"]["bosses"]["no_winter_lanterns"])
        self.assertFalse([command for command in self.toolchain.commands
                          if "--wakeup-fallback" in command])
        self.assertFalse((self.output / "wakeup-fallback-report.json").exists())
        validate_overlay(self.output)

    def test_invalid_boss_option_combinations_refuse_before_any_tool_runs(self):
        base = self.boss_config()
        cases = (
            (replace(base, enemy_options=EnemyOptions(), maps=None, scripts=None,
                     enemy_writer=None), "requires --maps"),
            (replace(base, boss_options=BossOptions(no_winter_lanterns=True), events=None,
                     sfx=None, characters=None), "No Winter Lanterns requires boss shuffle"),
            (replace(base, boss_options=BossOptions(), sfx=None, characters=None),
             "require boss shuffle"),
            (replace(base, boss_options=BossOptions(enabled=True, pool="finals")),
             "boss pool must be"),
            (replace(base, wakeup_event=self.wakeup_event), "omit --wakeup-event"),
            # The ordinary plan's slots must be the boss builder's container rows.
            (replace(base, enemy_inventory=self.inventory), "omit --enemy-inventory"),
            (replace(base, characters=None), "requires --boss-events"),
            (replace(base, boss_options=BossOptions(enabled=True, pool="good")),
             "original Chalice map"),
        )
        for config, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                build(config, runner=self.toolchain, planner=self.plan)
        self.assertFalse(self.toolchain.commands)

    def test_good_pool_requires_and_binds_chalice_events_and_maps(self):
        events, maps = chalice_requirements()
        self.assertIn("m29.emevd.dcx", events)
        self.assertEqual(["m29.emevd.dcx"], events)
        self.assertLess(set(events), set(boss_event_requirements("good")))
        self.assertEqual(9, len(maps))
        for relative in events:
            (self.events / relative).parent.mkdir(parents=True, exist_ok=True)
            (self.events / relative).write_bytes(b"chalice " + relative.encode())
        for relative in maps:
            (self.maps / relative).parent.mkdir(parents=True, exist_ok=True)
            (self.maps / relative).write_bytes(b"chalice " + relative.encode())
        build(self.boss_config(pool="good"), runner=self.toolchain, planner=self.plan)
        self.assertEqual("good", value(self.command("tools.standalone_boss_builder"), "--pool"))
        identity = json.loads((self.output / "standalone-build-identity.json").read_text())
        for relative in maps:
            self.assertIn(f"dvdroot_ps4/map/MapStudio/{relative}", identity["source_hashes"])
        for relative in events:
            self.assertIn(f"dvdroot_ps4/event/{relative}", identity["source_hashes"])

    def test_boss_only_uses_original_parameters_without_item_or_ordinary_plans(self):
        config = replace(self.boss_config(), randomize_items=False, item_writer=None,
                         runtime="bbhost",
                         enemy_options=EnemyOptions(enabled=False), enemy_inventory=None)
        receipt = build(config, runner=self.toolchain,
                        planner=lambda *_args: self.fail("item planner ran"))
        commands = self.toolchain.commands
        self.assertEqual(1, len(commands))
        boss = self.command("tools.standalone_boss_builder")
        self.assertNotIn("--ordinary-plan", boss)
        self.assertEqual(str(self.gameparam), value(boss, "--gameparam"))
        self.assertEqual(b"boss-scaled:original gameparam",
                         (self.output / GAMEPARAM_PATH).read_bytes())
        self.assertFalse((self.output / "standalone-item-plan.json").exists())
        self.assertFalse((self.output / "standalone-enemy-plan.json").exists())
        identity = json.loads((self.output / "standalone-build-identity.json").read_text())
        self.assertFalse(identity["options"]["items"]["enabled"])
        self.assertEqual("bbhost", identity["runtime"])
        self.assertFalse(identity["options"]["enemies"]["enabled"])
        self.assertTrue(identity["options"]["bosses"]["enabled"])
        self.assertIsNone(identity["item_plan_sha256"])
        self.assertIsNone(identity["enemy_plan_sha256"])
        self.assertIsNone(receipt["item_writer"])
        validate_overlay(self.output)
        exports, receipts = self.root / "exports", self.root / "receipts"
        exports.mkdir()
        receipts.mkdir()
        result = export_zip(self.output, zip_root=exports, receipt_root=receipts)
        self.assertEqual("bbhost", result.receipt["runtime"])
        verify_export(result.package_path, result.receipt_path, overlay_root=self.output)

    def test_boss_only_without_scaling_preserves_original_parameter_bytes(self):
        config = replace(self.boss_config(scaling=False), randomize_items=False,
                         item_writer=None, enemy_options=EnemyOptions(enabled=False,
                                                                      normalize_scaling=False),
                         enemy_inventory=None)
        build(config, runner=self.toolchain,
              planner=lambda *_args: self.fail("item planner ran"))
        self.assertEqual(b"original gameparam", (self.output / GAMEPARAM_PATH).read_bytes())
        self.assertIn("--no-scaling", self.command("tools.standalone_boss_builder"))
        validate_overlay(self.output)

    def test_unexpected_boss_output_or_foreign_original_publishes_nothing(self):
        for setup, message in (
            (lambda: setattr(self.toolchain, "extra_file", "dvdroot_ps4/event/common.emevd.dcx"),
             "unexpected file"),
            (lambda: setattr(self.toolchain, "wrong_original", True), "original input"),
        ):
            with self.subTest(message=message):
                self.toolchain = FakeBossToolchain(self)
                setup()
                with self.assertRaisesRegex(ValueError, message):
                    build(self.boss_config(), runner=self.toolchain, planner=self.plan)
                self.assertFalse(self.output.exists())
                self.assertFalse(list(self.output.parent.glob(".bb-standalone-*")))

    def test_boss_export_carries_events_and_effects_and_detects_tampering(self):
        build(self.boss_config(), runner=self.toolchain, planner=self.plan)
        exports, receipts = self.root / "exports", self.root / "receipts"
        exports.mkdir()
        receipts.mkdir()
        result = export_zip(self.output, zip_root=exports, receipt_root=receipts)
        paths = [row["path"] for row in result.receipt["files"]]
        self.assertIn(f"dvdroot_ps4/event/{EVENT}", paths)
        self.assertIn("dvdroot_ps4/sfx/frpg_sfxbnd_m24.ffxbnd.dcx", paths)
        self.assertIn("dvdroot_ps4/sfx/frpg_sfxbnd_m24_02.ffxbnd.dcx", paths)
        self.assertNotIn("boss-encounters-report.json", paths)
        self.assertEqual("reviewed", result.receipt["options"]["bosses"]["pool"])
        verify_export(result.package_path, result.receipt_path, overlay_root=self.output)
        report_path = self.output / "boss-encounters-report.json"
        report = json.loads(report_path.read_text())
        report["encounters"][0]["original_event_sha256"] = "1" * 64
        report_path.write_text(json.dumps(report), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "drifted"):
            validate_overlay(self.output)

    def test_cli_maps_boss_flags_onto_boss_options(self):
        required = ["--seed", "s", "--gameparam", "g", "--paramdef", "p", "--item-writer", "w",
                    "--output", "o", "--apply"]
        self.assertEqual(BossOptions(), _parse_args(required).boss_options)
        config = _parse_args(required + ["--shuffle-bosses", "--boss-pool", "good",
                                         "--no-winter-lanterns", "--boss-events", "e",
                                         "--boss-sfx", "s", "--boss-characters", "c"])
        self.assertEqual(BossOptions(True, "good", True), config.boss_options)
        self.assertEqual(Path("e").resolve(), config.events)
        self.assertEqual(Path("c").resolve(), config.characters)



if __name__ == "__main__":
    unittest.main()
