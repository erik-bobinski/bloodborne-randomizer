from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from dataclasses import replace
from unittest.mock import Mock, patch
from pathlib import Path

from bb_launcher.core import (
    CATHEDRAL_EVENT_PATH,
    COMMON_EVENT_PATH,
    ITEM_NAMES_PATH,
    OWNER_NAME,
    SUPPRESSION_CHECK_PLAN,
    SUPPRESSION_CHECK_SOURCE,
    SUPPRESSION_OVERRIDE_KNOB,
    SUPPRESSION_PATH,
    ConflictError,
    ValidationError,
    SeedCache,
    _load_owner,
)
from bb_launcher.core import EarlyExit
from bb_launcher.plan import DEFAULT_SERVER, generate_process_plan, write_process_plan
from bb_launcher.ui import (
    ENEMY_FIELDS,
    ENEMY_MODES,
    FIELD_DEFINITIONS,
    LauncherApp,
    default_field_values,
    derive_ap_request,
    derive_game_root_for_shad,
    derive_map_studio_for_game_root,
    request_enemy_seed,
    settings_from_fields,
)
from bb_launcher.workflow import (
    SETTINGS_FORMAT,
    EnemizerBuild,
    EnemizerOptions,
    EnemizerToolchain,
    LauncherSettings,
    LauncherWorkflow,
    WorkflowError,
    load_process_plan,
)
from tests.test_launcher_core import make_install


def digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


class Process:
    def __init__(self, pid: int):
        self.pid = pid


class FakeToolchain:
    def __init__(self):
        self.calls: list[dict] = []
        self.starting_calls: list[dict] = []
        self.event_calls: list[tuple[str, dict]] = []
        self.ai_calls: list[dict] = []
        self.toast_calls: list[dict] = []

    def write_pickup_names(self, **values):
        self.toast_calls.append(values)
        values["output_binder"].write_bytes(values["input_binder"].read_bytes() + b"-named")
        values["output_names"].parent.mkdir(parents=True, exist_ok=True)
        values["output_names"].write_bytes(json.dumps(values["plan"], sort_keys=True).encode())

    def write_enemy_ai(self, **values):
        self.ai_calls.append(values)
        output = values["output_root"] / "script"
        output.mkdir()
        (output / "m24_01_00_00.luabnd.dcx").write_bytes(b"transplanted-ai")
        (values["output_root"] / "script.json").write_text(json.dumps({"format": "bb-enemizer-ai-v1"}))
        return output

    def build(self, **values):
        self.calls.append(values)
        output = values["output_root"] / "MapStudio"
        output.mkdir(parents=True)
        (output / "m24_01_00_00.msb.dcx").write_bytes(b"randomized-map")
        plan = {
            "format": "bb-enemizer-plan-v2",
            "seed": values["seed"],
            "dry_run": True,
            "swaps": [{"logical_key": "one"}, {"logical_key": "two"}],
        }
        plan_path = values["output_root"] / "bb-enemizer-plan.json"
        plan_path.write_text(json.dumps(plan), encoding="utf-8")
        return EnemizerBuild(output, plan, digest(json.dumps(plan).encode()), plan_path)

    def write_seed_weapons(self, **values):
        values['request_snapshot'] = json.loads(values['request_path'].read_text(encoding='utf-8'))
        self.starting_calls.append(values)
        values["output_binder"].write_bytes(values["input_binder"].read_bytes() + b"-starting")

    event_failure: Exception | None = None

    def write_cathedral_event(self, **values):
        self.event_calls.append(("cathedral", dict(values)))
        if self.event_failure is not None:
            raise self.event_failure
        values["output"].parent.mkdir(parents=True, exist_ok=True)
        values["output"].write_bytes(b"verified-cathedral-overlay")
        values["manifest"].write_text("{}", encoding="utf-8")

    def write_common_event(self, **values):
        record = dict(values)
        record["rows"] = json.loads(values["request_path"].read_text(encoding="utf-8"))
        self.event_calls.append(("common", record))
        if self.event_failure is not None:
            raise self.event_failure
        values["output"].parent.mkdir(parents=True, exist_ok=True)
        values["output"].write_bytes(b"verified-common-overlay")
        values["manifest"].write_text("{}", encoding="utf-8")


class LauncherUiWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.repo = Path(__file__).resolve().parents[1]
        self.install = make_install(self.root / "game")
        vanilla = self.install.patch.joinpath(*SUPPRESSION_PATH.split("/"))
        vanilla.parent.mkdir(parents=True)
        vanilla.write_bytes(b"vanilla-gameparam")
        cathedral = self.install.patch.joinpath(*CATHEDRAL_EVENT_PATH.split("/"))
        cathedral.parent.mkdir(parents=True)
        cathedral.write_bytes(b"licensed-cathedral-event")
        common = self.install.patch.joinpath(*COMMON_EVENT_PATH.split("/"))
        common.parent.mkdir(parents=True, exist_ok=True)
        common.write_bytes(b"licensed-common-event")
        paramdef = self.install.patch / "dvdroot_ps4" / "paramdef" / "paramdef.paramdefbnd.dcx"
        paramdef.parent.mkdir(parents=True)
        paramdef.write_bytes(b"paramdef")
        self.gameparam, self.paramdef = vanilla, paramdef
        scripts = self.install.base / "dvdroot_ps4" / "script"
        scripts.mkdir(parents=True)
        (scripts / "aicommon.luabnd.dcx").write_bytes(b"common-ai")
        (scripts / "m24_01_00_00.luabnd.dcx").write_bytes(b"vanilla-map-ai")
        self.suppression = self.root / "suppressed.parambnd.dcx"
        self.suppression.write_bytes(b"suppressed-gameparam")
        self.suppression_manifest = self.root / "suppression-build.json"
        self.suppression_manifest.write_text(
            json.dumps(
                {
                    "format": "bb-vanilla-suppression-build-v1",
                    "source_gameparam_sha256": digest(b"vanilla-gameparam"),
                    "plan_sha256": digest(b"plan"),
                    "output_gameparam_sha256": digest(b"suppressed-gameparam"),
                    "output_relative_path": "param/gameparam/gameparam.parambnd.dcx",
                    "installed": False,
                }
            ),
            encoding="utf-8",
        )
        self.maps = self.root / "source-MapStudio"
        self.maps.mkdir()
        (self.maps / "m24_01_00_00.msb.dcx").write_bytes(b"source-map")
        self.inventory = self.root / "msb_enemies.tsv"
        self.inventory.write_text("map_path\tmap_name\n", encoding="utf-8")
        self.request = self.root / "slot.bbenemizer.json"
        self.request.write_text(
            json.dumps(
                {
                    "format": "bb-enemizer-request-v1",
                    "player": 1,
                    "player_name": "Hunter",
                    "world_version": "0.1.0",
                    "runtime_build": "bb-runtime-r1",
                    "enemizer": True,
                    "enemizer_seed": "seed-name:1",
                    "suppression": {"plan_sha256": digest(b"plan")},
                }
            ),
            encoding="utf-8",
        )
        self.shad = self.root / "shadPS4.exe"
        self.client = self.root / "bb-ap-client.exe"
        self.shad.write_bytes(b"shad")
        self.client.write_bytes(b"client")
        self.process_plan = self.root / "process-plan.json"
        self.process_plan.write_text(
            json.dumps(
                {
                    "format": "bb-launcher-process-plan-v1",
                    "shad_build": "0.18.0",
                    "runtime_build": "bb-runtime-r1",
                    "processes": [
                        {
                            "name": "shadPS4",
                            "executable": self.shad.name,
                            "sha256": digest(b"shad"),
                            "arguments": ["--game", "{game_path}"],
                        },
                        {
                            "name": "AP client",
                            "executable": self.client.name,
                            "sha256": digest(b"client"),
                            "arguments": [],
                        },
                    ],
                }
            ),
            encoding="utf-8",
        )

    def tearDown(self):
        self.temporary.cleanup()

    def settings(self, *, enemy_inputs: bool = True) -> LauncherSettings:
        return LauncherSettings(
            game_root=self.install.root,
            cache_root=self.root / "cache",
            ap_request=self.request,
            suppression_binder=self.suppression,
            suppression_manifest=self.suppression_manifest,
            process_plan=self.process_plan,
            map_studio_source=self.maps if enemy_inputs else None,
            enemy_inventory=self.inventory if enemy_inputs else None,
            state_root=self.root / "state",
            shad_log=self.root / "shad_log.txt",
        )

    def test_process_plan_resolves_paths_and_pins_component_hashes(self):
        plan = load_process_plan(self.process_plan)
        self.assertEqual(plan.shad_build, "0.18.0")
        self.assertEqual(plan.runtime_build, "bb-runtime-r1")
        self.assertEqual(plan.processes[0].executable, self.shad.resolve())
        self.assertEqual(plan.processes[0].expected_sha256, digest(b"shad"))

    def test_automatic_suppression_flows_through_prepare_activate_and_client_config(self):
        toolchain = FakeToolchain()
        toolchain.player_suppression = Mock(return_value=(self.suppression, self.suppression_manifest))
        workflow = LauncherWorkflow(self.repo, toolchain=toolchain,
            process_launcher=lambda _: [Process(10), Process(11)],
            process_running=lambda _: False, process_watcher=lambda *a, **k: None)
        settings = replace(self.settings(enemy_inputs=False),
                           suppression_binder=None, suppression_manifest=None)
        self.assertEqual(settings, LauncherSettings.from_dict(settings.as_dict()))
        result = workflow.randomize_and_launch(settings, EnemizerOptions(enabled=False),
                                               process_is_running=lambda: False)
        toolchain.player_suppression.assert_called_once()
        self.assertIsNone(settings.suppression_binder)
        config = json.loads(result.client_config.read_text())
        self.assertTrue(Path(config['suppression_manifest']).is_file())

    def test_automatic_suppression_does_not_mix_a_partial_override(self):
        workflow = LauncherWorkflow(self.repo, toolchain=FakeToolchain())
        settings = replace(self.settings(), suppression_manifest=None)
        with self.assertRaisesRegex(ValidationError, 'both a binder and its manifest'):
            workflow.with_player_suppression(settings)

    def pickup_setup(self, *, enabled=False):
        from worlds.bloodborne.toast_placeholders import ToastPlacement, build_toast_placeholder_plan
        payload = json.loads(self.request.read_text())
        payload["toast_placeholders"] = build_toast_placeholder_plan([
            ToastPlacement("first", 1, 100, "Saw Cleaver", "Hunter", True),
            ToastPlacement("second", 2, 200, "Fire Paper", "Friend", True),
        ])
        payload["toast_placeholders"]["enabled"] = enabled
        self.request.write_text(json.dumps(payload))
        names = self.install.patch / ITEM_NAMES_PATH
        names.parent.mkdir(parents=True)
        names.write_bytes(b"vanilla names")
        toolchain = FakeToolchain()
        workflow = LauncherWorkflow(self.repo, toolchain=toolchain,
            process_launcher=lambda _processes: [Process(10), Process(11)],
            process_running=lambda _: False, process_watcher=lambda *a, **k: None)
        return workflow, toolchain

    def run_pickup(self, workflow, **kwargs):
        return workflow.randomize_and_launch(self.settings(enemy_inputs=False),
            EnemizerOptions(enabled=False), process_is_running=lambda: False, **kwargs)

    def test_legacy_inert_pickup_plan_is_enabled_without_reallocating_goods(self):
        workflow, toolchain = self.pickup_setup()
        self.run_pickup(workflow)
        self.assertEqual(len(toolchain.toast_calls), 1)
        self.assertTrue(toolchain.toast_calls[0]["plan"]["enabled"])
        self.assertTrue((self.install.mods / ITEM_NAMES_PATH).exists())

    def test_pickup_canary_composes_pair_updates_client_hash_and_reuses_cache(self):
        workflow, toolchain = self.pickup_setup()
        first = self.run_pickup(workflow, pickup_name_canary="first")
        second = self.run_pickup(workflow, pickup_name_canary="first")
        self.assertTrue(second.reused)
        self.assertEqual(first.cache_key, second.cache_key)
        self.assertEqual(len(toolchain.toast_calls), 1)
        call = toolchain.toast_calls[0]
        self.assertTrue(call["canary"])
        self.assertFalse(call["plan"]["enabled"])
        self.assertEqual([e["location_key"] for e in call["plan"]["entries"]], ["first"])
        self.assertEqual(b"suppressed-gameparam-named", (self.install.mods / SUPPRESSION_PATH).read_bytes())
        owner = _load_owner(self.install.mods)
        self.assertIn(ITEM_NAMES_PATH, [record["path"] for record in owner["files"]])
        config = json.loads(first.client_config.read_text())
        manifest = json.loads(Path(config["suppression_manifest"]).read_text())
        self.assertEqual(manifest["output_gameparam_sha256"], digest(b"suppressed-gameparam-named"))
        from bb_launcher.doctor import _Chain, _check_pickup_names, PASS, FAIL
        chain = _Chain()
        chain.install = self.install
        self.assertEqual(PASS, _check_pickup_names(chain).status)
        (self.install.mods / ITEM_NAMES_PATH).write_bytes(b"damaged")
        self.assertEqual(FAIL, _check_pickup_names(chain).status)
        (first.build_path / ITEM_NAMES_PATH).write_bytes(b"damaged")
        with self.assertRaisesRegex(ValidationError, "size changed|hash changed"):
            SeedCache(self.root / "cache").verify(first.build_path)

    def test_pickup_cache_changes_with_text_source_and_selection(self):
        workflow, _ = self.pickup_setup()
        keys = [self.run_pickup(workflow, pickup_name_canary="first").cache_key]
        keys.append(self.run_pickup(workflow, pickup_name_canary="second").cache_key)
        payload = json.loads(self.request.read_text())
        payload["toast_placeholders"]["entries"][1]["display_name"] = "Ludwig's Holy Blade (Friend)"
        self.request.write_text(json.dumps(payload))
        keys.append(self.run_pickup(workflow, pickup_name_canary="second").cache_key)
        (self.install.patch / ITEM_NAMES_PATH).write_bytes(b"updated names")
        keys.append(self.run_pickup(workflow, pickup_name_canary="second").cache_key)
        self.assertEqual(len(set(keys)), 4)

    def test_promoted_pickup_plan_installs_all_names_after_parameter_edits(self):
        workflow, toolchain = self.pickup_setup(enabled=True)
        payload = json.loads(self.request.read_text())
        payload.update(remove_weapon_requirements=True, weapon_requirement_families=[2000000, 2010000])
        self.request.write_text(json.dumps(payload))
        self.run_pickup(workflow)
        self.assertEqual(len(toolchain.toast_calls[0]["plan"]["entries"]), 2)
        self.assertFalse(toolchain.toast_calls[0]["canary"])
        self.assertEqual(b"suppressed-gameparam-starting-named", (self.install.mods / SUPPRESSION_PATH).read_bytes())

    def test_leaving_canary_enables_all_pickups(self):
        workflow, _ = self.pickup_setup()
        self.run_pickup(workflow, pickup_name_canary="first")
        self.assertTrue((self.install.mods / ITEM_NAMES_PATH).is_file())
        self.run_pickup(workflow)
        self.assertEqual(len(json.loads((self.install.mods / ITEM_NAMES_PATH).read_text())["entries"]), 2)

    def test_normal_launch_patches_both_installed_english_archives(self):
        workflow, toolchain = self.pickup_setup(enabled=True)
        british = ITEM_NAMES_PATH.replace("/engus/", "/enggb/")
        source = self.install.patch / british
        source.parent.mkdir(parents=True)
        source.write_bytes(b"British English names")
        result = self.run_pickup(workflow)
        self.assertEqual(len(toolchain.toast_calls), 2)
        self.assertTrue((self.install.mods / british).is_file())
        self.assertTrue((self.install.mods / ITEM_NAMES_PATH).is_file())
        self.assertEqual((self.install.mods / SUPPRESSION_PATH).read_bytes(), b"suppressed-gameparam-named")
        SeedCache(self.root / "cache").verify(result.build_path)

    def test_pickup_canary_targets_british_english_archive(self):
        workflow, toolchain = self.pickup_setup()
        british = ITEM_NAMES_PATH.replace("/engus/", "/enggb/")
        source = self.install.patch / british
        source.parent.mkdir(parents=True)
        source.write_bytes(b"British English names")
        (self.install.patch / ITEM_NAMES_PATH).unlink()
        self.run_pickup(workflow, pickup_name_canary="first", pickup_name_language="enggb")
        self.assertEqual(toolchain.toast_calls[0]["input_names"], source)
        self.assertTrue((self.install.mods / british).is_file())
        self.assertFalse((self.install.mods / ITEM_NAMES_PATH).exists())
        self.assertIn(british, [r["path"] for r in _load_owner(self.install.mods)["files"]])

    def test_starting_weapon_request_composes_seed_specific_binder(self):
        payload = json.loads(self.request.read_text(encoding="utf-8"))
        payload.update({
            "randomize_starting_weapons": True,
            "starting_weapons": {
                "right_hand": [9000000, 5100000, 2000000],
                "left_hand": [6000000, 14000000],
            },
        })
        self.request.write_text(json.dumps(payload), encoding="utf-8")
        toolchain = FakeToolchain()
        workflow = LauncherWorkflow(
            self.repo, toolchain=toolchain,
            process_launcher=lambda _processes: [Process(10), Process(11)],
        )
        result = workflow.randomize_and_launch(
            self.settings(enemy_inputs=False), EnemizerOptions(enabled=False),
            process_is_running=lambda: False,
        )
        self.assertEqual(1, len(toolchain.starting_calls))
        active = self.install.mods.joinpath(*SUPPRESSION_PATH.split("/"))
        self.assertEqual(b"suppressed-gameparam-starting", active.read_bytes())
        config = json.loads(result.client_config.read_text(encoding="utf-8"))
        manifest_path = Path(config["suppression_manifest"])
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(digest(active.read_bytes()), manifest["output_gameparam_sha256"])
        self.assertEqual(payload["starting_weapons"], manifest["seed_weapon_edits"]["choices"])

    def test_requirement_removal_composes_without_starting_randomization(self):
        payload = json.loads(self.request.read_text(encoding="utf-8"))
        payload.update({
            "remove_weapon_requirements": True,
            "weapon_requirement_families": [2000000, 2010000],
        })
        self.request.write_text(json.dumps(payload), encoding="utf-8")
        toolchain = FakeToolchain()
        result = LauncherWorkflow(
            self.repo, toolchain=toolchain,
            process_launcher=lambda _processes: [Process(10), Process(11)],
        ).randomize_and_launch(
            self.settings(enemy_inputs=False), EnemizerOptions(enabled=False),
            process_is_running=lambda: False,
        )
        self.assertEqual(1, len(toolchain.starting_calls))
        config = json.loads(result.client_config.read_text(encoding="utf-8"))
        manifest = json.loads(Path(config["suppression_manifest"]).read_text(encoding="utf-8"))
        self.assertEqual(payload["weapon_requirement_families"],
                         manifest["seed_weapon_edits"]["requirement_families"])

    def test_shop_randomization_composes_without_weapon_edits(self):
        payload = json.loads(self.request.read_text(encoding="utf-8"))
        gates = list(range(12101000, 12101010))
        payload.update({
            "randomize_shops": True,
            "shop_gate_permutation": {
                str(stock): unlock for stock, unlock in zip(gates, reversed(gates))
            },
        })
        self.request.write_text(json.dumps(payload), encoding="utf-8")
        toolchain = FakeToolchain()
        result = LauncherWorkflow(
            self.repo, toolchain=toolchain,
            process_launcher=lambda _processes: [Process(10), Process(11)],
        ).randomize_and_launch(
            self.settings(enemy_inputs=False), EnemizerOptions(enabled=False),
            process_is_running=lambda: False,
        )
        self.assertEqual(1, len(toolchain.starting_calls))
        manifest = json.loads(Path(json.loads(
            result.client_config.read_text(encoding="utf-8")
        )["suppression_manifest"]).read_text(encoding="utf-8"))
        self.assertEqual(payload["shop_gate_permutation"],
                         manifest["seed_weapon_edits"]["shop_gate_permutation"])

    def test_insight_only_seed_forwards_plan_and_separates_cache(self):
        plan = [{"row_id": 200040, "equip_id": 130000, "qwc_id": 5910}]
        payload = json.loads(self.request.read_text(encoding="utf-8"))
        payload["insight_armor_suppression"] = plan
        self.request.write_text(json.dumps(payload), encoding="utf-8")
        toolchain = FakeToolchain()
        workflow = LauncherWorkflow(self.repo, toolchain=toolchain,
            process_launcher=lambda _: [Process(10), Process(11)])
        def launch():
            return workflow.randomize_and_launch(self.settings(enemy_inputs=False),
                EnemizerOptions(enabled=False), process_is_running=lambda: False)
        first = launch()
        self.assertEqual(len(toolchain.starting_calls), 1)
        self.assertEqual(toolchain.starting_calls[0]['request_snapshot']['insight_armor_suppression'], plan)
        config = json.loads(first.client_config.read_text(encoding="utf-8"))
        manifest = json.loads(Path(config['suppression_manifest']).read_text(encoding="utf-8"))
        self.assertEqual(manifest['seed_weapon_edits']['insight_armor_suppression'], plan)
        second = launch()
        self.assertTrue(second.reused)
        self.assertEqual(len(toolchain.starting_calls), 1)
        payload.pop('insight_armor_suppression')
        self.request.write_text(json.dumps(payload), encoding="utf-8")
        self.assertNotEqual(launch().cache_key, first.cache_key)

    def test_category8_only_seed_republishes_the_manifest_for_its_binder(self):
        """Review W2: an award-table-only seed still composes a binder.

        The award rows are param edits (one ItemLot row and one Goods row
        each), so the binder is recomposed. When only the recomposition
        condition counted them, the client kept the bundled build manifest
        naming the un-composed binder, failed its hash check and delivered
        nothing behind a success dialog.
        """

        payload = json.loads(self.request.read_text(encoding="utf-8"))
        payload["category8_awards"] = {
            "12255623": {
                "item_key": "caryll_rune_communion_1",
                "token_goods_id": 9800,
                "item_lot_id": 98000000,
                "gemgen_id": 102901,
                "ack_flag": 12400990,
                "source_lot_id": 2400640,
            },
        }
        self.request.write_text(json.dumps(payload), encoding="utf-8")
        toolchain = FakeToolchain()
        result = LauncherWorkflow(
            self.repo, toolchain=toolchain,
            process_launcher=lambda _processes: [Process(10), Process(11)],
        ).randomize_and_launch(
            self.settings(enemy_inputs=False), EnemizerOptions(enabled=False),
            process_is_running=lambda: False,
        )
        self.assertEqual(1, len(toolchain.starting_calls))
        active = self.install.mods.joinpath(*SUPPRESSION_PATH.split("/"))
        config = json.loads(result.client_config.read_text(encoding="utf-8"))
        manifest_path = Path(config["suppression_manifest"])
        self.assertNotEqual(
            manifest_path, self.suppression_manifest.resolve(),
            "a composed binder must not be witnessed by the bundled manifest",
        )
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(
            digest(active.read_bytes()), manifest["output_gameparam_sha256"],
            "the client hashes the activated binder against this witness",
        )

    def test_legacy_lot_migration_reaches_both_writers_without_editing_seed(self):
        from dataclasses import asdict
        from worlds.bloodborne.category8_awards import CATEGORY8_AWARDS
        row = asdict(CATEGORY8_AWARDS[15])
        row.pop('display_name')
        row['item_lot_id'] = 98000015
        seed = json.loads(self.request.read_text(encoding='utf-8'))
        seed['category8_awards'] = {'12255638': row}
        original = json.dumps(seed)
        self.request.write_text(original, encoding='utf-8')
        toolchain = FakeToolchain()
        LauncherWorkflow(
            self.repo, toolchain=toolchain,
            process_launcher=lambda _: [Process(10), Process(11)],
        ).randomize_and_launch(
            self.settings(enemy_inputs=False), EnemizerOptions(enabled=False),
            process_is_running=lambda: False,
        )
        migrated = toolchain.starting_calls[0]['request_snapshot']
        self.assertEqual(migrated['category8_awards'], [{**row, 'item_lot_id': 98000150}])
        self.assertEqual({k: v for k, v in migrated.items() if k != 'category8_awards'},
                         {k: v for k, v in seed.items() if k != 'category8_awards'})
        common = next(v for name, v in toolchain.event_calls if name == 'common')
        event_row = common['rows']['category8_awards'][15]
        self.assertEqual({k: event_row[k] for k in row}, migrated['category8_awards'][0])
        self.assertEqual(self.request.read_text(encoding='utf-8'), original)

    def test_randomize_enemies_runs_toolchain_caches_maps_activates_and_launches(self):
        toolchain = FakeToolchain()
        launched = []

        def launch(processes):
            launched.extend(processes)
            return [Process(10), Process(11)]

        progress: list[str] = []
        workflow = LauncherWorkflow(self.repo, toolchain=toolchain, process_launcher=launch)
        result = workflow.randomize_and_launch(
            self.settings(),
            EnemizerOptions(
                enabled=True,
                seed="custom-enemy-seed",
                allow_tier_mixing=True,
                preserve_locomotion=True,
            ),
            progress=progress.append,
            process_is_running=lambda: False,
        )
        self.assertTrue(result.enemizer_enabled)
        self.assertEqual(result.enemizer_swaps, 2)
        self.assertEqual(result.process_ids, (10, 11))
        self.assertEqual(len(toolchain.calls), 1)
        self.assertEqual(toolchain.calls[0]["seed"], "custom-enemy-seed")
        self.assertTrue(toolchain.calls[0]["allow_tier_mixing"])
        self.assertTrue(toolchain.calls[0]["preserve_locomotion"])
        self.assertEqual([spec.name for spec in launched], ["shadPS4", "AP client"])
        active_map = self.install.mods / "dvdroot_ps4" / "map" / "MapStudio" / "m24_01_00_00.msb.dcx"
        self.assertEqual(active_map.read_bytes(), b"randomized-map")
        self.assertEqual(len(toolchain.ai_calls), 1)
        active_ai = self.install.mods / "dvdroot_ps4/script/m24_01_00_00.luabnd.dcx"
        self.assertEqual(active_ai.read_bytes(), b"transplanted-ai")
        owner = json.loads((self.install.mods / OWNER_NAME).read_text(encoding="utf-8"))
        self.assertTrue(owner["enemizer"]["enabled"])
        self.assertEqual(owner["enemizer"]["plan"]["swap_count"], 2)
        self.assertEqual(owner["enemizer"]["ai"]["format"], "bb-enemizer-ai-v1")
        self.assertIn("Planning deterministic enemy swaps", "\n".join(progress))
        # bb-archipelago#321: the plan the writer consumed survives the build,
        # outside the overlay, with its options and hash on the record.
        retained = result.build_path / "bb-enemizer-plan.json"
        self.assertTrue(retained.is_file())
        self.assertEqual(json.loads(retained.read_text(encoding="utf-8"))["seed"], "custom-enemy-seed")
        self.assertEqual(owner["enemizer"]["plan"]["swap_count"], 2)
        self.assertEqual(owner["enemizer"]["plan"]["sha256"], digest(retained.read_bytes()))
        self.assertEqual(
            owner["enemizer"]["plan"]["options"],
            {"allow_tier_mixing": True, "preserve_locomotion": True, "normalize_scaling": False, "no_winter_lanterns": False, "boss_canary": False,
             "release_tranches": []},
        )
        self.assertFalse((self.install.mods / "bb-enemizer-plan.json").exists())
        active_event = self.install.mods.joinpath(*CATHEDRAL_EVENT_PATH.split("/"))
        self.assertEqual(b"verified-cathedral-overlay", active_event.read_bytes())
        owner = json.loads((self.install.mods / OWNER_NAME).read_text(encoding="utf-8"))
        self.assertEqual(12401898, owner["cathedral_event"]["laurence_witness_flag"])

    def test_event_overlays_are_written_from_the_licensed_sources_without_a_compiler(self):
        toolchain = FakeToolchain()
        workflow = LauncherWorkflow(
            self.repo, toolchain=toolchain,
            process_launcher=lambda _processes: [Process(10), Process(11)],
        )
        workflow.randomize_and_launch(
            replace(self.settings(enemy_inputs=False), darkscript=None),
            EnemizerOptions(enabled=False), process_is_running=lambda: False,
        )
        self.assertEqual(["cathedral", "common"], [kind for kind, _ in toolchain.event_calls])
        cathedral = toolchain.event_calls[0][1]
        self.assertEqual(
            self.install.patch.joinpath(*CATHEDRAL_EVENT_PATH.split("/")), cathedral["source"]
        )
        common = toolchain.event_calls[1][1]
        self.assertEqual(
            self.install.patch.joinpath(*COMMON_EVENT_PATH.split("/")), common["source"]
        )
        rows = common["rows"]["category8_awards"]
        from worlds.bloodborne.category8_awards import CATEGORY8_AWARDS
        self.assertEqual(len(CATEGORY8_AWARDS), len(rows))
        self.assertEqual(
            [row.token_goods_id for row in CATEGORY8_AWARDS],
            [row["token_goods_id"] for row in rows],
        )
        self.assertLessEqual({"token_goods_id", "item_lot_id", "ack_flag"}, set(rows[0]))
        cleanup = common["rows"]["toast_placeholders"]
        self.assertFalse(cleanup)

    def test_cathedral_build_failure_preserves_diagnostics_and_does_not_activate(self):
        toolchain = FakeToolchain()
        toolchain.event_failure = RuntimeError("writer rejected source")
        progress: list[str] = []
        with self.assertRaisesRegex(RuntimeError, "writer rejected source"):
            LauncherWorkflow(
                self.repo, toolchain=toolchain,
                process_launcher=lambda _processes: [],
            ).randomize_and_launch(
                self.settings(enemy_inputs=False), EnemizerOptions(enabled=False),
                progress=progress.append, process_is_running=lambda: False,
            )
        self.assertFalse(self.install.mods.exists())
        self.assertIn("Preserved failed enemizer build diagnostics", "\n".join(progress))

    def _skew_the_installed_gameparam(self) -> None:
        self.install.patch.joinpath(*SUPPRESSION_PATH.split("/")).write_bytes(
            b"an install one re-copy behind"
        )

    def test_binder_skew_refuses_the_whole_launch_without_the_override(self):
        # The control for bb-archipelago#183: no knob, no launch, nothing
        # activated -- exactly today's behavior.
        launched: list = []
        workflow = LauncherWorkflow(
            self.repo,
            toolchain=FakeToolchain(),
            process_launcher=lambda processes: launched.extend(processes) or [],
        )
        self._skew_the_installed_gameparam()
        with self.assertRaises(ValidationError) as raised:
            workflow.randomize_and_launch(
                self.settings(),
                EnemizerOptions(enabled=True),
                process_is_running=lambda: False,
            )
        self.assertIn("does not match the installed game", str(raised.exception))
        self.assertEqual(
            {"launched": [], "overlay_activated": False},
            {
                "launched": [spec.name for spec in launched],
                "overlay_activated": (self.install.mods / OWNER_NAME).exists(),
            },
        )

    def test_binder_skew_launches_under_the_override_loudly_and_on_the_record(self):
        launched: list = []
        progress: list[str] = []
        workflow = LauncherWorkflow(
            self.repo,
            toolchain=FakeToolchain(),
            process_launcher=lambda processes: launched.extend(processes)
            or [Process(21), Process(22)],
        )
        self._skew_the_installed_gameparam()
        result = workflow.randomize_and_launch(
            self.settings(),
            EnemizerOptions(enabled=True),
            allow_suppression_mismatch=True,
            progress=progress.append,
            process_is_running=lambda: False,
        )
        self.assertEqual((21, 22), result.process_ids)
        self.assertEqual(["shadPS4", "AP client"], [spec.name for spec in launched])
        # The loud line rode the same progress sink the launch log tails.
        bypass_lines = [line for line in progress if SUPPRESSION_OVERRIDE_KNOB in line]
        self.assertEqual(1, len(bypass_lines))
        self.assertIn(SUPPRESSION_CHECK_SOURCE, bypass_lines[0])
        self.assertIn("BYPASSED", bypass_lines[0])
        # Recorded, so a bug report filed against this overlay is attributable.
        owner = json.loads((self.install.mods / OWNER_NAME).read_text(encoding="utf-8"))
        section = owner["suppression_validation"]
        self.assertTrue(section["overridden"])
        self.assertEqual(SUPPRESSION_OVERRIDE_KNOB, section["knob"])
        self.assertEqual([SUPPRESSION_CHECK_SOURCE], section["bypassed"])

    def test_seed_plan_skew_is_bypassable_and_named_in_the_record(self):
        manifest = json.loads(self.suppression_manifest.read_text(encoding="utf-8"))
        manifest["plan_sha256"] = digest(b"a different seed's plan")
        self.suppression_manifest.write_text(json.dumps(manifest), encoding="utf-8")
        workflow = LauncherWorkflow(
            self.repo,
            toolchain=FakeToolchain(),
            process_launcher=lambda _processes: [Process(31), Process(32)],
        )
        with self.assertRaises(ValidationError):
            workflow.randomize_and_launch(
                self.settings(),
                EnemizerOptions(enabled=True),
                process_is_running=lambda: False,
            )
        workflow.randomize_and_launch(
            self.settings(),
            EnemizerOptions(enabled=True),
            allow_suppression_mismatch=True,
            process_is_running=lambda: False,
        )
        owner = json.loads((self.install.mods / OWNER_NAME).read_text(encoding="utf-8"))
        self.assertEqual(
            [SUPPRESSION_CHECK_PLAN], owner["suppression_validation"]["bypassed"]
        )

    def test_an_ordinary_launch_records_no_override_section_at_all(self):
        # Byte-identical default: the key's absence is what says "validated".
        workflow = LauncherWorkflow(
            self.repo,
            toolchain=FakeToolchain(),
            process_launcher=lambda _processes: [Process(41), Process(42)],
        )
        progress: list[str] = []
        workflow.randomize_and_launch(
            self.settings(),
            EnemizerOptions(enabled=True),
            allow_suppression_mismatch=True,
            progress=progress.append,
            process_is_running=lambda: False,
        )
        owner = json.loads((self.install.mods / OWNER_NAME).read_text(encoding="utf-8"))
        self.assertEqual(
            {"override_lines": 0, "recorded_section": False, "cache_key": owner["cache_key"]},
            {
                "override_lines": len(
                    [line for line in progress if SUPPRESSION_OVERRIDE_KNOB in line]
                ),
                "recorded_section": "suppression_validation" in owner,
                "cache_key": owner["cache_key"],
            },
        )

    def test_verified_enemy_cache_is_reused_without_running_writer_again(self):
        toolchain = FakeToolchain()
        workflow = LauncherWorkflow(
            self.repo,
            toolchain=toolchain,
            process_launcher=lambda _processes: [Process(1), Process(2)],
        )
        first = workflow.randomize_and_launch(
            self.settings(),
            EnemizerOptions(enabled=True),
            process_is_running=lambda: False,
        )
        second = workflow.randomize_and_launch(
            self.settings(),
            EnemizerOptions(enabled=True),
            process_is_running=lambda: False,
        )
        self.assertFalse(first.reused)
        self.assertTrue(second.reused)
        self.assertEqual(len(toolchain.calls), 1)

    def test_disabling_enemy_randomization_needs_no_enemy_toolchain_inputs(self):
        toolchain = FakeToolchain()
        workflow = LauncherWorkflow(
            self.repo,
            toolchain=toolchain,
            process_launcher=lambda _processes: [Process(3), Process(4)],
        )
        result = workflow.randomize_and_launch(
            self.settings(enemy_inputs=False),
            EnemizerOptions(enabled=False),
            process_is_running=lambda: False,
        )
        self.assertFalse(result.enemizer_enabled)
        self.assertEqual(result.enemizer_swaps, 0)
        self.assertEqual(len(toolchain.calls), 0)
        map_root = self.install.mods / "dvdroot_ps4" / "map" / "MapStudio"
        self.assertFalse(map_root.exists())

    def test_packaged_toolchain_discovers_installed_maps_and_needs_no_dev_inputs(self):
        installed_maps = self.install.base / "dvdroot_ps4" / "map" / "MapStudio"
        installed_maps.mkdir(parents=True)
        (installed_maps / "m24_01_00_00.msb.dcx").write_bytes(b"installed-source-map")
        toolchain = FakeToolchain()
        toolchain.is_bundled = True
        workflow = LauncherWorkflow(
            self.repo,
            toolchain=toolchain,
            process_launcher=lambda _processes: [Process(5), Process(6)],
        )
        result = workflow.randomize_and_launch(
            self.settings(enemy_inputs=False),
            EnemizerOptions(enabled=True),
            process_is_running=lambda: False,
        )
        self.assertTrue(result.enemizer_enabled)
        self.assertEqual(toolchain.calls[0]["map_studio_source"], installed_maps)
        self.assertIsNone(toolchain.calls[0]["inventory"])
        self.assertNotIn("soulsformats_next", toolchain.calls[0])

    def test_installed_patch_maps_include_base_fallbacks_and_invalidate_cache(self):
        base = self.install.base / "dvdroot_ps4/map/MapStudio"
        update = self.install.patch / "dvdroot_ps4/map/MapStudio"
        base.mkdir(parents=True, exist_ok=True)
        update.mkdir(parents=True, exist_ok=True)
        (base / "m24_01_00_00.msb.dcx").write_bytes(b"base-central")
        (base / "m35_00_00_00.msb.dcx").write_bytes(b"base-dlc")
        (update / "m35_00_00_00.msb.dcx").write_bytes(b"updated-dlc")
        toolchain = FakeToolchain()
        toolchain.is_bundled = True
        original_build = toolchain.build
        observed = []

        def build(**kwargs):
            observed.append({p.name: p.read_bytes()
                             for p in kwargs["map_studio_source"].iterdir()})
            return original_build(**kwargs)

        toolchain.build = build
        workflow = LauncherWorkflow(
            self.repo, toolchain=toolchain,
            process_launcher=lambda _processes: [Process(5), Process(6)],
        )
        settings = replace(self.settings(enemy_inputs=False), map_studio_source=update)
        first = workflow.randomize_and_launch(
            settings, EnemizerOptions(enabled=True), process_is_running=lambda: False)
        self.assertEqual(observed[0], {
            "m24_01_00_00.msb.dcx": b"base-central",
            "m35_00_00_00.msb.dcx": b"updated-dlc",
        })
        (base / "m24_01_00_00.msb.dcx").write_bytes(b"changed-central")
        second = workflow.randomize_and_launch(
            settings, EnemizerOptions(enabled=True), process_is_running=lambda: False)
        self.assertNotEqual(first.cache_key, second.cache_key)
        self.assertFalse(second.reused)
        self.assertEqual(observed[1]["m24_01_00_00.msb.dcx"], b"changed-central")

    def test_the_client_log_sits_beside_the_ledger_and_is_reported(self):
        launched: list = []

        def launch(processes):
            launched.extend(processes)
            return [Process(10), Process(11)]

        workflow = LauncherWorkflow(
            self.repo, toolchain=FakeToolchain(), process_launcher=launch
        )
        result = workflow.randomize_and_launch(
            self.settings(enemy_inputs=False),
            EnemizerOptions(enabled=False),
            process_is_running=lambda: False,
        )
        client = [spec for spec in launched if spec.name == "AP client"][0]
        shad = [spec for spec in launched if spec.name == "shadPS4"][0]
        self.assertEqual(client.log_path, result.ledger.parent / "client.log")
        self.assertEqual(result.client_log, client.log_path)
        # Both generated children are captured into the same session folder,
        # so an emulator boot crash carries evidence too (#175).
        self.assertEqual(shad.log_path, result.ledger.parent / "shadps4.log")
        self.assertEqual(result.shad_process_log, shad.log_path)
        self.assertNotEqual(client.log_path, shad.log_path)

    def test_an_early_exit_is_watched_for_and_carried_on_the_result(self):
        early = EarlyExit("AP client", 1, Path("client.log"), "OpenProcess error 5")
        seen: list = []

        def watcher(started, processes, **_kwargs):
            seen.append((tuple(started), tuple(spec.name for spec in processes)))
            return early

        workflow = LauncherWorkflow(
            self.repo,
            toolchain=FakeToolchain(),
            process_launcher=lambda _processes: [Process(1), Process(2)],
            process_watcher=watcher,
        )
        progress: list[str] = []
        result = workflow.randomize_and_launch(
            self.settings(enemy_inputs=False),
            EnemizerOptions(enabled=False),
            progress=progress.append,
            process_is_running=lambda: False,
        )
        self.assertIs(result.early_exit, early)
        self.assertEqual(seen[0][1], ("shadPS4", "AP client"))
        self.assertIn("exited immediately", "\n".join(progress))
        self.assertNotIn("Randomized Bloodborne launch started.", progress)

    def test_runtime_mismatch_refuses_before_toolchain_or_activation(self):
        value = json.loads(self.process_plan.read_text(encoding="utf-8"))
        value["runtime_build"] = "wrong-runtime"
        self.process_plan.write_text(json.dumps(value), encoding="utf-8")
        toolchain = FakeToolchain()
        workflow = LauncherWorkflow(self.repo, toolchain=toolchain)
        with self.assertRaisesRegex(ValidationError, "seed requires runtime"):
            workflow.randomize_and_launch(
                self.settings(), EnemizerOptions(enabled=True), process_is_running=lambda: False
            )
        self.assertEqual(len(toolchain.calls), 0)
        self.assertFalse(self.install.mods.exists())

    def test_launch_result_reports_whether_a_grants_bridge_was_pinned(self):
        toolchain = FakeToolchain()
        workflow = LauncherWorkflow(
            self.repo,
            toolchain=toolchain,
            process_launcher=lambda _processes: [Process(1), Process(2)],
        )
        result = workflow.randomize_and_launch(
            self.settings(), EnemizerOptions(enabled=True), process_is_running=lambda: False
        )
        self.assertFalse(result.grants_bridge)

        ce = self.root / "cheatengine.exe"
        ce.write_bytes(b"ce")
        table = self.root / "grant.CT"
        table.write_bytes(b"table")
        value = json.loads(self.process_plan.read_text(encoding="utf-8"))
        value["processes"].append(
            {
                "name": "CE bridge",
                "executable": ce.name,
                "sha256": digest(b"ce"),
                "arguments": [table.name],
            }
        )
        self.process_plan.write_text(json.dumps(value), encoding="utf-8")
        workflow = LauncherWorkflow(
            self.repo,
            toolchain=toolchain,
            process_launcher=lambda _processes: [Process(1), Process(2), Process(3)],
        )
        result = workflow.randomize_and_launch(
            self.settings(), EnemizerOptions(enabled=True), process_is_running=lambda: False
        )
        self.assertTrue(result.grants_bridge)

    def _pin_ce_bridge(self) -> None:
        """Add the CE bridge entry the packaged plan carries for item grants."""
        ce = self.root / "cheatengine.exe"
        ce.write_bytes(b"ce")
        table = self.root / "grant.CT"
        table.write_bytes(b"table")
        value = json.loads(self.process_plan.read_text(encoding="utf-8"))
        value["processes"].append(
            {
                "name": "CE bridge",
                "executable": ce.name,
                "sha256": digest(b"ce"),
                "arguments": [table.name],
            }
        )
        self.process_plan.write_text(json.dumps(value), encoding="utf-8")

    def test_a_stray_cheat_engine_refuses_the_launch_with_the_remedy(self):
        # bb-archipelago#137 (Garbo, v0.1.0-playtest.7): with CE already open,
        # Windows hands the grant table to that instance, the bridge never
        # arms, and the session runs with checks reporting and no item ever
        # delivered. The launch must refuse rather than proceed degraded.
        self._pin_ce_bridge()
        toolchain = FakeToolchain()
        workflow = LauncherWorkflow(
            self.repo,
            toolchain=toolchain,
            process_launcher=lambda _processes: self.fail("a refused launch spawned processes"),
            process_running=lambda name: name == "cheatengine.exe",
        )
        with self.assertRaises(ConflictError) as raised:
            workflow.randomize_and_launch(
                self.settings(), EnemizerOptions(enabled=True), process_is_running=lambda: False
            )
        message = str(raised.exception)
        self.assertIn("Cheat Engine is already running", message)
        self.assertIn("Close Cheat Engine and press Launch again", message)
        self.assertIn("administrator", message)  # the elevation-mismatch note
        self.assertEqual(len(toolchain.calls), 0)
        self.assertFalse(self.install.mods.exists())

    def test_no_stray_cheat_engine_lets_the_bridge_launch(self):
        # The control for the refusal above: same plan, nothing running.
        self._pin_ce_bridge()
        launched: list = []
        workflow = LauncherWorkflow(
            self.repo,
            toolchain=FakeToolchain(),
            process_launcher=lambda processes: launched.append(list(processes))
            or [Process(1), Process(2), Process(3)],
            process_running=lambda _name: False,
        )
        result = workflow.randomize_and_launch(
            self.settings(), EnemizerOptions(enabled=True), process_is_running=lambda: False
        )
        self.assertTrue(result.grants_bridge)
        self.assertEqual(len(launched), 1)
        self.assertIn("CE bridge", [spec.name for spec in launched[0]])

    def test_a_plan_without_a_bridge_ignores_a_running_cheat_engine(self):
        launched: list = []
        workflow = LauncherWorkflow(
            self.repo,
            toolchain=FakeToolchain(),
            process_launcher=lambda processes: launched.append(list(processes)) or [Process(1)],
            process_running=lambda _name: True,
        )
        result = workflow.randomize_and_launch(
            self.settings(), EnemizerOptions(enabled=True), process_is_running=lambda: False
        )
        self.assertFalse(result.grants_bridge)
        self.assertEqual(len(launched), 1)

    def test_vanilla_launch_also_refuses_a_stray_cheat_engine(self):
        self._pin_ce_bridge()
        workflow = LauncherWorkflow(
            self.repo,
            toolchain=FakeToolchain(),
            process_launcher=lambda _processes: self.fail("a refused launch spawned processes"),
            process_running=lambda name: name == "cheatengine-x86_64.exe",
        )
        with self.assertRaisesRegex(ConflictError, "cheatengine-x86_64.exe"):
            workflow.launch_vanilla(self.settings(), process_is_running=lambda: False)

    def test_unsuppressed_binder_refuses_before_enemy_generation(self):
        vanilla = self.install.patch.joinpath(*SUPPRESSION_PATH.split("/"))
        self.suppression.write_bytes(vanilla.read_bytes())
        manifest = json.loads(self.suppression_manifest.read_text(encoding="utf-8"))
        manifest["output_gameparam_sha256"] = digest(vanilla.read_bytes())
        self.suppression_manifest.write_text(json.dumps(manifest), encoding="utf-8")
        toolchain = FakeToolchain()
        with self.assertRaisesRegex(ValidationError, "byte-identical to vanilla"):
            LauncherWorkflow(self.repo, toolchain=toolchain).randomize_and_launch(
                self.settings(), EnemizerOptions(enabled=True), process_is_running=lambda: False
            )
        self.assertEqual(len(toolchain.calls), 0)

    def test_toolchain_passes_enemy_options_and_requires_compressed_writer_output(self):
        commands: list[list[str]] = []

        def runner(command, _cwd, _progress):
            command = list(command)
            commands.append(command)
            if '--player-inputs' in command:
                from tests.player_inputs_fixture import write_player_inputs
                i = command.index('--player-inputs')
                write_player_inputs(command[i + 4], command[i + 1], command[i + 2], command[i + 3])
                return
            if "tools.bb_enemizer.cli" in command:
                output = Path(command[command.index("--output") + 1])
                output.write_text(
                    json.dumps(
                        {
                            "format": "bb-enemizer-plan-v2",
                            "seed": "enemy-seed",
                            "dry_run": True,
                            "swaps": [{"logical_key": "one"}],
                        }
                    ),
                    encoding="utf-8",
                )
            else:
                output = Path(command[-2])
                output.mkdir()
                (output / "m24_01_00_00.msb.dcx").write_bytes(b"map")

        output_root = self.root / "generated"
        result = EnemizerToolchain(self.repo, runner=runner).build(
            seed="enemy-seed",
            inventory=self.inventory,
            map_studio_source=self.maps,
            gameparam=self.gameparam, paramdef=self.paramdef,
            output_root=output_root,
            allow_tier_mixing=True,
            preserve_locomotion=True,
            progress=lambda _message: None,
        )
        self.assertEqual(len(commands), 3)
        self.assertIn("--allow-tier-mixing", commands[1])
        self.assertIn("--preserve-locomotion", commands[1])
        self.assertEqual(result.map_studio, output_root / "MapStudio")

    def test_toolchain_accepts_precreated_output_root(self):
        # The launch workflow stages enemizer builds in a tempfile.mkdtemp
        # directory, so the toolchain must tolerate output_root existing.
        def runner(command, _cwd, _progress):
            command = list(command)
            if '--player-inputs' in command:
                from tests.player_inputs_fixture import write_player_inputs
                i = command.index('--player-inputs')
                write_player_inputs(command[i + 4], command[i + 1], command[i + 2], command[i + 3])
                return
            if "tools.bb_enemizer.cli" in command:
                output = Path(command[command.index("--output") + 1])
                output.write_text(
                    json.dumps(
                        {
                            "format": "bb-enemizer-plan-v2",
                            "seed": "enemy-seed",
                            "dry_run": True,
                            "swaps": [{"logical_key": "one"}],
                        }
                    ),
                    encoding="utf-8",
                )
            else:
                output = Path(command[-2])
                output.mkdir()
                (output / "m24_01_00_00.msb.dcx").write_bytes(b"map")

        output_root = Path(tempfile.mkdtemp(prefix=".enemizer-build-", dir=self.root))
        result = EnemizerToolchain(self.repo, runner=runner).build(
            seed="enemy-seed",
            inventory=self.inventory,
            map_studio_source=self.maps,
            gameparam=self.gameparam, paramdef=self.paramdef,
            output_root=output_root,
            allow_tier_mixing=False,
            preserve_locomotion=False,
            progress=lambda _message: None,
        )
        self.assertEqual(result.map_studio, output_root / "MapStudio")

    def test_toolchain_refuses_zero_safe_swaps_before_writer(self):
        calls = 0

        def runner(command, _cwd, _progress):
            nonlocal calls
            calls += 1
            if '--player-inputs' in command:
                from tests.player_inputs_fixture import write_player_inputs
                i = command.index('--player-inputs')
                write_player_inputs(command[i + 4], command[i + 1], command[i + 2], command[i + 3])
                return
            output = Path(command[command.index("--output") + 1])
            output.write_text(
                json.dumps(
                    {"format": "bb-enemizer-plan-v2", "seed": "seed", "dry_run": True, "swaps": []}
                ),
                encoding="utf-8",
            )

        with self.assertRaisesRegex(ValidationError, "zero safe swaps"):
            EnemizerToolchain(self.repo, runner=runner).build(
                seed="seed",
                inventory=self.inventory,
                map_studio_source=self.maps,
            gameparam=self.gameparam, paramdef=self.paramdef,
                output_root=self.root / "zero",
                allow_tier_mixing=False,
                preserve_locomotion=False,
                progress=lambda _message: None,
            )
        self.assertEqual(calls, 2)

    def test_request_seed_and_form_settings_are_ui_independent(self):
        self.assertEqual(request_enemy_seed(self.request), "seed-name:1")
        fields = {name: "" for name, _label, _kind in FIELD_DEFINITIONS}
        fields.update(
            {
                "game_root": str(self.install.root),
                "cache_root": str(self.root / "cache"),
                "ap_request": str(self.request),
                "suppression_binder": str(self.suppression),
                "suppression_manifest": str(self.suppression_manifest),
                "process_plan": str(self.process_plan),
            }
        )
        settings = settings_from_fields(fields)
        self.assertEqual(settings.ap_request, self.request.resolve())
        self.assertIsNone(settings.enemy_inventory)

    def test_ui_contract_exposes_a_real_randomize_enemies_control(self):
        source = (self.repo / "bb_launcher" / "ui.py").read_text(encoding="utf-8")
        self.assertIn('"Randomize enemies"', source)
        self.assertIn('"Randomize all enemies (experimental)"', source)
        # Randomize and Launch are separate steps: one builds, one plays.
        self.assertIn('text="Randomize"', source)
        self.assertIn('text="Launch"', source)
        self.assertIn("command=self._start_randomize", source)
        randomize = source.split("def _start_randomize")[1].split("def _start(")[0]
        self.assertIn("self.workflow.prepare_seed(", randomize)
        self.assertNotIn("randomize_and_launch", randomize)
        self.assertIn("tools.bb_enemizer.cli", (self.repo / "bb_launcher" / "workflow.py").read_text())
        self.assertIn("BBEnemizerWriter.csproj", (self.repo / "bb_launcher" / "workflow.py").read_text())

    def test_server_reuse_is_visible_but_session_overrides_are_not_saved(self):
        source = (self.repo / "bb_launcher" / "ui.py").read_text(encoding="utf-8")
        self.assertIn("Reuse server address for this seed (this session)", source)
        for retired in ('"Allow suppression binder mismatch"', '"Enable research captures"',
                        '"Allow AP seed/slot mismatch"'):
            self.assertNotIn(retired, source)
        self.assertIn("allow_suppression_mismatch=allow_suppression_mismatch", source)
        self.assertIn("research_captures=research_captures", source)
        save = source.split("def _save_settings")[1].split("def _load_settings_if_present")[0]
        load = source.split("def _load_settings_if_present")[1].split("def _generate_plan")[0]
        # The control: the neighbouring toggles ARE persisted, so this is a
        # statement about these knobs, not about an inert pair of blocks.
        self.assertIn("allow_tier_mixing", save)
        self.assertIn("allow_tier_mixing", load)
        for retired in ("allow_suppression_mismatch", "research_captures", "allow_seed_mismatch"):
            self.assertNotIn(retired, save)
            self.assertNotIn(retired, load)
        cli = (self.repo / "bb_launcher" / "cli.py").read_text(encoding="utf-8")
        self.assertIn("--allow-suppression-mismatch", cli)
        self.assertIn("--allow-seed-mismatch", cli)

    def _build_source(self) -> str:
        source = (self.repo / "bb_launcher" / "ui.py").read_text(encoding="utf-8")
        return source.split("    def _build(self)")[1].split("    def _set_session_details_visible")[0]

    def test_enemy_modes_are_presets_over_the_saved_booleans(self):
        from bb_launcher.ui import enemy_mode_flags, enemy_mode_for

        self.assertEqual(enemy_mode_flags("standard"), (True, False))
        self.assertEqual(enemy_mode_flags("all"), (True, True))
        self.assertEqual(enemy_mode_flags("vanilla"), (False, False))
        self.assertEqual(enemy_mode_for(True, (False, False, False)), "standard")
        self.assertEqual(enemy_mode_for(True, (False, True, False)), "all")
        self.assertEqual(enemy_mode_for(False, (True, True, True)), "vanilla")
        for mode in ("standard", "all", "vanilla"):
            randomize, tranches = enemy_mode_flags(mode)
            self.assertEqual(enemy_mode_for(randomize, (tranches,) * 3), mode)

    def _build_widget_tree(self):
        """(parent-of-var, widgets-by-parent-var) read out of `_build` itself.

        The defect this guards (bb-archipelago#190) is a parenting question,
        and the suite cannot open a real window: CI is headless Linux. So the
        layout is read structurally out of the AST rather than grepped for a
        string that could survive the widget moving.
        """
        import ast

        source = (self.repo / "bb_launcher" / "ui.py").read_text(encoding="utf-8")
        build = next(
            node for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.FunctionDef) and node.name == "_build"
        )
        parent_of: dict[str, str] = {}
        texts_by_parent: dict[str, set[str]] = {}
        tabs: dict[str, str] = {}
        for node in ast.walk(build):
            if not isinstance(node, ast.Call):
                continue
            # notebook.add(frame, text="...")
            if (
                isinstance(node.func, ast.Attribute)
                and node.func.attr == "add"
                and isinstance(node.func.value, ast.Name)
                and node.args
                and isinstance(node.args[0], ast.Name)
            ):
                label = next(
                    (kw.value.value for kw in node.keywords
                     if kw.arg == "text" and isinstance(kw.value, ast.Constant)),
                    None,
                )
                if label is not None:
                    tabs[label] = node.args[0].id
                continue
            positional = [arg for arg in node.args if not (
                isinstance(arg, ast.Name) and arg.id in {"tk", "ttk", "self"}
            )]
            if not positional or not isinstance(positional[0], ast.Name):
                continue
            parent = positional[0].id
            for keyword in node.keywords:
                if keyword.arg == "text" and isinstance(keyword.value, ast.Constant):
                    texts_by_parent.setdefault(parent, set()).add(keyword.value.value)
            for arg in positional[1:]:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    texts_by_parent.setdefault(parent, set()).add(arg.value)
            for statement in ast.walk(build):
                if isinstance(statement, ast.Assign) and statement.value is node:
                    for target in statement.targets:
                        if isinstance(target, ast.Name):
                            parent_of[target.id] = parent
                        elif isinstance(target, ast.Attribute):
                            parent_of[f"self.{target.attr}"] = parent
        return tabs, parent_of, texts_by_parent

    def test_ui_contract_tabs_the_setup_and_the_enemizer(self):
        """The normal flow stays on Play; fine-tuning has its own page.

        The enemy decision is one radio group on Play, not a separate page
        of checkboxes a new player has to find and understand.
        """
        tabs, parent_of, texts_by_parent = self._build_widget_tree()
        self.assertEqual(set(tabs), {"Play", "Advanced"})
        setup_tab = tabs["Play"]
        troubleshooting_tab = tabs["Advanced"]
        self.assertEqual(parent_of[setup_tab], "notebook")
        # Every page hosts a scrolling canvas; its controls sit on the body
        # frame inside it, so gather texts from the page's descendants.
        def descendants(frame: str) -> set[str]:
            found = {frame}
            grew = True
            while grew:
                grew = False
                for child, parent in parent_of.items():
                    if parent in found and child not in found:
                        found.add(child)
                        grew = True
            return found

        def texts_under(tab: str) -> set[str]:
            found: set[str] = set()
            for frame in descendants(tab):
                found |= texts_by_parent.get(frame, set())
            return found

        # Play carries the one enemy decision (a radio group built from
        # ENEMY_MODES) and no checkboxes; every fine-tuning knob lives on
        # Advanced. The release tranches have no boxes of their own.
        build = self._build_source()
        self.assertIn("in enumerate(ENEMY_MODES)", build)
        self.assertIn("ttk.Radiobutton(\n                modes,", build)
        self.assertEqual(parent_of["modes"], "play")
        self.assertEqual(
            [mode[1] for mode in ENEMY_MODES],
            ["Randomize enemies", "Randomize all enemies (experimental)", "Vanilla"],
        )
        play_texts = texts_under(setup_tab)
        troubleshooting_texts = texts_under(troubleshooting_tab)
        # The enemy seed is shown on Play, beside the choice it seeds.
        self.assertIn("Enemy seed", play_texts)
        self.assertIn("Boss pool", play_texts)
        self.assertEqual(parent_of["boss_modes"], "play")
        self.assertNotIn("Enemy seed", troubleshooting_texts)
        for tuning in ("Scaling",):
            self.assertIn(tuning, troubleshooting_texts)
            self.assertNotIn(tuning, play_texts)
        for retired in ("Preserve locomotion", "Shuffle bosses", "Allow tier mixing", "Scripted enemies: supported contracts", "Script-spawn ambushes",
                        "Chara-bound hunters", "Boss shuffle (reviewed encounters)",
                        "BSB at Cleric Beast (playtest)"):
            self.assertNotIn(retired, troubleshooting_texts | play_texts)
        self.assertEqual(parent_of[troubleshooting_tab], "notebook")
        # The operator override is available without cluttering normal setup.
        for retired_tab in (troubleshooting_tab, setup_tab):
            self.assertNotIn("Allow suppression binder mismatch", texts_under(retired_tab))

    def test_ui_contract_keeps_the_log_and_status_out_of_the_notebook(self):
        """The progress log is launch progress, so no tab can hide it."""
        tabs, parent_of, _texts = self._build_widget_tree()
        tab_frames = set(tabs.values())
        for widget in ("self.log", "self.status_text"):
            frame = parent_of[widget]
            self.assertNotIn(frame, tab_frames, f"{widget} is inside a notebook tab")
            self.assertEqual(parent_of[frame], "outer", f"{widget} is not top-level")
        # The control: the enemizer controls ARE inside a tab, so this is a
        # statement about the log, not about a build with no tabs at all.
        self.assertTrue(tab_frames)

    def _theme_style_calls(self):
        """(configure-kwargs, map-kwargs, laid-out-styles) read out of `_apply_theme`.

        Source-level for the same reason as `_build_widget_tree`: CI is
        headless, so no real Style object can be interrogated. Values are kept
        as AST nodes so a test can tell a THEME_ constant from a literal.
        """
        import ast

        source = (self.repo / "tools" / "bb_tk_theme.py").read_text(encoding="utf-8")
        theme = next(
            node for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.FunctionDef) and node.name == "apply_theme"
        )
        configured: dict[str, dict[str, ast.expr]] = {}
        mapped: dict[str, dict[str, ast.expr]] = {}
        laid_out: set[str] = set()
        for node in ast.walk(theme):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            if not node.args or not isinstance(node.args[0], ast.Constant):
                continue
            name = node.args[0].value
            kwargs = {kw.arg: kw.value for kw in node.keywords if kw.arg}
            if node.func.attr == "configure":
                configured.setdefault(name, {}).update(kwargs)
            elif node.func.attr == "map":
                mapped.setdefault(name, {}).update(kwargs)
            elif node.func.attr == "layout":
                laid_out.add(name)
        return configured, mapped, laid_out

    def test_ui_contract_themes_the_notebook_with_the_palette_constants(self):
        """bb-archipelago#198: the #191 notebook was never given a theme entry.

        Unthemed, clam draws the selected tab as an empty dashed rectangle and
        the unselected one as a grey ghost on the dark panel. The page switcher
        is now a tab-less notebook driven by the sidebar, so the contract is:
        every colour any style takes comes from a THEME_ constant, never a
        fresh literal that can drift away from the rest of the window, and the
        stock tab strip (with its dashed focus ring) is laid out away.
        """
        import ast

        configured, mapped, laid_out = self._theme_style_calls()
        # The control: the widgets that were always themed are visible here, so
        # a helper that found nothing cannot pass this test.
        self.assertIn("TButton", configured)
        self.assertIn("TButton", mapped)
        self.assertIn("Pages.TNotebook", configured)
        self.assertIn("Pages.TNotebook.Tab", configured)

        colour_options = {
            "background", "foreground", "bordercolor", "fieldbackground", "lightcolor",
            "darkcolor", "troughcolor", "focuscolor", "arrowcolor", "insertcolor",
            "indicatorbackground", "indicatorforeground", "selectbackground",
            "selectforeground",
        }

        def assert_named(value: ast.expr, where: str) -> None:
            self.assertIsInstance(value, ast.Name, f"{where} is a literal, not a THEME_ constant")
            self.assertTrue(value.id.startswith("THEME_"), f"{where} uses {value.id}")

        for style, options in configured.items():
            for option, value in options.items():
                if option in colour_options:
                    assert_named(value, f"{style} {option}")
        for style, options in mapped.items():
            for option, states in options.items():
                if option not in colour_options:
                    continue
                self.assertIsInstance(states, ast.List)
                for element in states.elts:
                    assert_named(element.elts[1], f"{style} {option} map")

        # The sidebar drives the pages, so the stock tab strip goes away.
        self.assertIn("Pages.TNotebook.Tab", laid_out)
        self.assertIn("Pages.TNotebook", laid_out)

    def test_ui_contract_gates_the_enemizer_inputs_across_both_tabs(self):
        """The enemizer path fields moved tabs; the disable group must follow."""
        source = (self.repo / "bb_launcher" / "ui.py").read_text(encoding="utf-8")
        build = source.split("def _build")[1].split("def _browse")[0]
        self.assertIn("if name in ENEMY_FIELDS", build)
        self.assertEqual(
            ENEMY_FIELDS, {"map_studio_source", "enemy_inventory"}
        )
        self.assertIn("self._enemy_widgets.extend((entry, button))", build)
        self.assertIn("self._enemy_widgets.extend((seed_entry, scaling))", build)
        toggle = source.split("def _toggle_enemy_fields")[1].split("def _state_root")[0]
        self.assertIn("for widget in self._enemy_widgets", toggle)
        self.assertIn('widget.configure(state=state)', toggle)
        # The page row can never be starved to nothing again, and the details
        # drawer only takes weight while it is shown.
        self.assertIn("outer.rowconfigure(0, weight=3, minsize=", build)
        details = source.split("def _set_session_details_visible")[1].split("def _toggle_session_details")[0]
        self.assertIn("rowconfigure(1, weight=1 if visible else 0, minsize=", details)

    def test_ui_contract_exposes_a_session_status_panel(self):
        source = (self.repo / "bb_launcher" / "ui.py").read_text(encoding="utf-8")
        self.assertIn('text="Session status"', source)
        self.assertIn('text="Refresh"', source)
        self.assertIn("gather_readiness", source)
        self.assertIn("result.client_config", source)
        self.assertIn("result.ledger", source)
        self.assertIn("self._set_session_details_visible(False)", source)
        self.assertIn('text="Show Details"', source)
        self.assertIn("self._set_session_details_visible(True)", source)

    def test_seed_identity_is_selected_from_the_seed_not_free_typed(self):
        source = (self.repo / "bb_launcher" / "ui.py").read_text(encoding="utf-8")
        self.assertIn('state="readonly"', source)
        self.assertIn("archive_slots(chosen)", source)
        self.assertIn("self.seed_summary.set", source)
        self.assertIn('bind("<<ComboboxSelected>>"', source)
        self.assertIn('bind("<FocusOut>"', source)

    def test_everyday_launch_controls_disclose_only_when_needed(self):
        source = (self.repo / "bb_launcher" / "ui.py").read_text(encoding="utf-8")
        # The Enemies page's own "Advanced enemy options" disclosure toggle is
        # retired: fine-tuning lives permanently on the Advanced page instead
        # of behind a second nested toggle.
        self.assertNotIn('"Advanced enemy options"', source)
        self.assertNotIn("_enemy_advanced_widgets", source)
        # Hidden only for the unambiguous single-slot case: visible and
        # free-typed with no seed loaded (Create & host's solo generation
        # needs somewhere to type a name), visible and locked to the real
        # slots when there is more than one.
        self.assertIn("self._show_player_choice(len(names) != 1)", source)
        self.assertIn("self._show_player_choice(True)", source)

    def test_launch_gate_names_missing_setup_instead_of_failing_late(self):
        source = (self.repo / "bb_launcher" / "ui.py").read_text(encoding="utf-8")
        gate = source.split("def _refresh_launch_gate")[1].split("def _state_root")[0]
        self.assertIn('("AP seed", self.fields["ap_request"]', gate)
        self.assertIn('("shadPS4", self.fields["shad_executable"]', gate)
        self.assertIn('("game folder", self.fields["game_root"]', gate)
        self.assertIn('missing.append("player")', gate)
        self.assertIn('self.launch_hint.set("Needed: "', gate)
        self.assertIn('self.launch_button.configure(state="disabled")', gate)
        self.assertIn('self.randomize_button.configure(state="disabled")', gate)

    def test_pasted_play_paths_refresh_setup_on_focus_or_return(self):
        source = (self.repo / "bb_launcher" / "ui.py").read_text(encoding="utf-8")
        field_build = source.split("for name, label, kind in FIELD_DEFINITIONS:", 1)[1].split(
            "server_row = setup_row", 1
        )[0]
        self.assertIn("if name in PRIMARY_FIELDS:", field_build)
        self.assertIn('entry.bind(\n                    "<FocusOut>"', field_build)
        self.assertIn('entry.bind(\n                    "<Return>"', field_build)
        self.assertIn("self._path_field_changed(key)", field_build)
        self.assertIn("self._path_field_changed(key, force=True)", field_build)

    def test_typed_seed_and_shad_paths_apply_their_derived_setup(self):
        class Variable:
            def __init__(self, value=""):
                self.value = value

            def get(self):
                return self.value

            def set(self, value):
                self.value = value

        app = LauncherApp.__new__(LauncherApp)
        app.fields = {
            "ap_request": Variable(" seed.zip "),
            "shad_executable": Variable("C:/shad/shadPS4.exe"),
            "game_root": Variable(),
        }
        app.player_name = Variable("Hunter")
        app.enemy_seed = Variable("old-seed")
        app.seed_summary = Variable("old summary")
        app.player_combo = Mock()
        app._show_player_choice = Mock()
        app._accept_ap_request = Mock()
        app._cascade_map_studio = Mock()
        app._refresh_status = Mock()
        app._refresh_launch_gate = Mock()

        app._path_field_changed("ap_request")
        app._accept_ap_request.assert_called_once_with("seed.zip", show_error=False)
        app._refresh_status.assert_called_once_with()
        app._refresh_launch_gate.assert_called_once_with()

        derived = Path("C:/shad/games/CUSA03173")
        with patch("bb_launcher.ui.derive_game_root_for_shad", return_value=derived):
            app._path_field_changed("shad_executable")
        self.assertEqual(str(derived), app.fields["game_root"].get())
        app._cascade_map_studio.assert_called_once_with()
        self.assertEqual(2, app._refresh_launch_gate.call_count)

    def test_clearing_typed_seed_removes_stale_identity_without_a_popup(self):
        class Variable:
            def __init__(self, value=""):
                self.value = value

            def get(self):
                return self.value

            def set(self, value):
                self.value = value

        app = LauncherApp.__new__(LauncherApp)
        app.fields = {"ap_request": Variable("")}
        app.player_name = Variable("Hunter")
        app.enemy_seed = Variable("old-seed")
        app.seed_summary = Variable("Player 1 · seed old")
        app.player_combo = Mock()
        app._show_player_choice = Mock()
        app._accept_ap_request = Mock()
        app._refresh_status = Mock()
        app._refresh_launch_gate = Mock()

        app._path_field_changed("ap_request")

        app._accept_ap_request.assert_not_called()
        app.player_combo.configure.assert_called_once_with(values=(), state="normal")
        app._show_player_choice.assert_called_once_with(True)
        # Player name is preserved, not wiped: with no seed loaded it may be
        # a name typed in for a solo generation on Create & host, not stale
        # identity from the cleared seed.
        self.assertEqual("Hunter", app.player_name.get())
        self.assertEqual("", app.enemy_seed.get())
        self.assertEqual("Choose a seed (.zip, .bbseed or .bbseed.json) to see its player and build.", app.seed_summary.get())
        app._refresh_launch_gate.assert_called_once_with()
        app._refresh_status.assert_called_once_with()

    def test_invalid_typed_seed_is_passive_and_still_refreshes_launch_gate(self):
        class Variable:
            def get(self):
                return "broken.zip"

        app = LauncherApp.__new__(LauncherApp)
        app.fields = {"ap_request": Variable()}
        app._accept_ap_request = Mock()
        app._refresh_status = Mock()
        app._refresh_launch_gate = Mock()

        app._path_field_changed("ap_request")

        app._accept_ap_request.assert_called_once_with("broken.zip", show_error=False)
        app._refresh_launch_gate.assert_called_once_with()
        app._refresh_status.assert_called_once_with()

        app._path_field_changed("ap_request")
        app._accept_ap_request.assert_called_once_with("broken.zip", show_error=False)
        self.assertEqual(2, app._refresh_launch_gate.call_count)
        self.assertEqual(2, app._refresh_status.call_count)

    def test_ui_contract_wires_the_secondary_actions(self):
        source = (self.repo / "bb_launcher" / "ui.py").read_text(encoding="utf-8")
        for label in (
            "Launch Vanilla", "Undo Last Build", "Rebuild", "Open Diagnostics",
            "Check Setup", "Report a Bad Enemy",
        ):
            self.assertIn(f'text="{label}"', source)
        for method in ("launch_vanilla", "restore_previous", "force_rebuild"):
            self.assertIn(method, source)
        # bb-archipelago#321: the report runs off the UI thread, writes under
        # the state root, and never touches the game.
        for method in ("_start_enemy_report", "_run_enemy_report", "write_report", "load_context"):
            self.assertIn(method, source)

    def test_create_and_host_links_to_the_full_options_builder(self):
        """bb-archipelago: the solo form only ever covered name + DLC; the
        real option surface (goal, item pool, deathlink, ...) is the wizard
        that already renders from the apworld's own metadata, not a second
        hand-maintained catalog in Tk."""
        source = (self.repo / "bb_launcher" / "local_session_ui.py").read_text(encoding="utf-8")
        self.assertIn('WIZARD_URL = "https://peliarch.ca/bb/wizard.html"', source)
        self.assertIn("webbrowser.open(WIZARD_URL)", source)
        self.assertIn("Build a custom yaml", source)

    def test_create_and_host_tab_uses_add_not_a_numeric_insert(self):
        """A packaged release crashed on launch with 'Slave index 2 out of
        bounds': the bundled Tcl/Tk there rejects a numeric
        notebook.insert(2, ...) one past the last existing tab, where the dev
        machine's newer Tk tolerated it as an append. notebook.add() has no
        such version-dependent ambiguity and lands in the same place, since
        this constructor runs after Play and Enemies are added and before
        Advanced is."""
        source = (self.repo / "bb_launcher" / "local_session_ui.py").read_text(encoding="utf-8")
        self.assertIn('notebook.add(host_frame, text="Create & host")', source)
        code = "\n".join(
            line for line in source.splitlines() if not line.strip().startswith("#")
        )
        self.assertNotIn("notebook.insert(", code)

    def test_ui_contract_can_generate_the_launch_plan(self):
        source = (self.repo / "bb_launcher" / "ui.py").read_text(encoding="utf-8")
        self.assertNotIn('text="Generate Launch Plan"', source)
        self.assertIn('"shad_executable"', source)
        self.assertNotIn('"ce_executable"', source)  # bb-archipelago#153
        self.assertIn("ap_server", source)
        self.assertIn("generate_process_plan", source)
        start = source.split("def _start(self)")[1].split("def _confirm_elevation")[0]
        self.assertIn("self._generate_plan()", start)
        self.assertIn('application_root() / "tools" / "bb-ap-client.exe"', source)

    def test_ui_contract_has_a_bloodborne_theme(self):
        source = (self.repo / "bb_launcher" / "ui.py").read_text(encoding="utf-8")
        theme = (self.repo / "tools" / "bb_tk_theme.py").read_text(encoding="utf-8")
        self.assertIn("_apply_theme", source)
        self.assertIn("apply_theme(self.root, self.ttk)", source)
        self.assertIn('theme_use("clam")', theme)
        self.assertIn('THEME_BLOOD = "#8f1d24"', theme)  # blood accent
        self.assertIn('THEME_GOLD = "#c9a95a"', theme)  # lamp-light gold
        self.assertIn('THEME_BACKGROUND = "#0c0f15"', theme)  # night background

    def test_default_field_values_fill_only_verified_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            build = root / "work" / "vanilla-suppression-build"
            build.mkdir(parents=True)
            binder = build / "gameparam.parambnd.dcx"
            manifest = build / "build-manifest.json"
            binder.write_bytes(b"binder")
            manifest.write_bytes(b"{}")

            values = default_field_values(
                state_root=root / "state", package_roots=(root,)
            )
            self.assertEqual(values["cache_root"], str(root / "state" / "seeds"))
            self.assertEqual(values["state_root"], str(root / "state"))
            self.assertEqual(values["process_plan"], str(root / "state" / "process-plan.json"))
            self.assertTrue(values["shad_log"].endswith("shad_log.txt"))
            self.assertEqual(values["suppression_binder"], str(binder))
            self.assertEqual(values["suppression_manifest"], str(manifest))

            empty = root / "elsewhere"
            empty.mkdir()
            values = default_field_values(
                state_root=root / "state", package_roots=(empty,)
            )
            self.assertEqual(values["cache_root"], str(root / "state" / "seeds"))
            self.assertNotIn("suppression_binder", values)
            self.assertNotIn("suppression_manifest", values)

    def test_a_deleted_old_package_repairs_the_suppression_pair_atomically(self):
        from bb_launcher.ui import repair_stale_packaged_suppression_paths

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            current = root / "current" / "work" / "vanilla-suppression-build"
            current.mkdir(parents=True)
            binder = current / "gameparam.parambnd.dcx"
            manifest = current / "build-manifest.json"
            binder.write_bytes(b"binder")
            manifest.write_text("{}", encoding="utf-8")
            old = root / "deleted-playtest"

            repairs = repair_stale_packaged_suppression_paths(
                {
                    "suppression_binder": str(old / "gameparam.parambnd.dcx"),
                    "suppression_manifest": str(old / "build-manifest.json"),
                },
                {
                    "suppression_binder": str(binder),
                    "suppression_manifest": str(manifest),
                },
            )
            self.assertEqual(
                repairs,
                {"suppression_binder": str(binder), "suppression_manifest": str(manifest)},
            )

    def test_a_valid_operator_suppression_pair_is_preserved(self):
        from bb_launcher.ui import repair_stale_packaged_suppression_paths

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            selected_binder = root / "selected.parambnd.dcx"
            selected_manifest = root / "selected.json"
            selected_binder.write_bytes(b"selected")
            selected_manifest.write_text("{}", encoding="utf-8")
            self.assertFalse(
                repair_stale_packaged_suppression_paths(
                    {
                        "suppression_binder": str(selected_binder),
                        "suppression_manifest": str(selected_manifest),
                    },
                    {
                        "suppression_binder": str(root / "bundled.parambnd.dcx"),
                        "suppression_manifest": str(root / "bundled.json"),
                    },
                ),
            )

    def test_derive_game_root_from_the_shad_executable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shad = root / "shadPS4.exe"
            shad.write_bytes(b"shad")
            install = make_install(root / "games" / "bb")
            derived = derive_game_root_for_shad(shad)
            self.assertEqual(derived, install.root)

            empty = root / "empty"
            empty.mkdir()
            self.assertIsNone(derive_game_root_for_shad(empty / "shadPS4.exe"))

    def test_default_field_values_offer_ap_request_only_when_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "Archipelago" / "out" / "seed1"
            out.mkdir(parents=True)
            older = out / "AP_1_P1_First.bbenemizer.json"
            newer = out / "AP_2_P1_Second.bbseed.json"
            older.write_bytes(b"{}")
            newer.write_bytes(b"{}")
            os.utime(older, (1_000_000, 1_000_000))
            os.utime(newer, (2_000_000, 2_000_000))

            values = default_field_values(
                state_root=root / "state", package_roots=(), repo_root=root
            )
            self.assertEqual(values["ap_request"], str(newer))

            values = default_field_values(
                state_root=root / "state", package_roots=(), repo_root=root / "missing"
            )
            self.assertNotIn("ap_request", values)

    def test_default_field_values_prefer_the_players_own_request(self):
        # A multi-Bloodborne multiworld drops one request per Bloodborne
        # player; auto-fill must not grab the other player's file.
        import json

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "Archipelago" / "out" / "seed1"
            out.mkdir(parents=True)
            bas = out / "AP_1_P1_Bas.bbenemizer.json"
            oz = out / "AP_1_P2_oz.bbseed.json"
            bas.write_text(
                json.dumps({"format": "bb-enemizer-request-v1", "player_name": "Bas"}),
                encoding="utf-8",
            )
            oz.write_text(
                json.dumps({"format": "bb-seed-request-v1", "player_name": "oz"}),
                encoding="utf-8",
            )
            os.utime(bas, (1_000_000, 1_000_000))
            os.utime(oz, (2_000_000, 2_000_000))  # oz's is newer

            values = default_field_values(
                state_root=root / "state", package_roots=(), repo_root=root,
                player_name="Bas",
            )
            self.assertEqual(values["ap_request"], str(bas))

            # No matching request: fall back to the newest overall.
            values = default_field_values(
                state_root=root / "state", package_roots=(), repo_root=root,
                player_name="nobody",
            )
            self.assertEqual(values["ap_request"], str(oz))

    def test_derive_map_studio_prefers_the_patch_layer(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            install = make_install(root / "game")
            relative = Path("dvdroot_ps4", "map", "MapStudio")
            base_maps = install.base / relative
            patch_maps = install.patch / relative
            base_maps.mkdir(parents=True)
            self.assertEqual(derive_map_studio_for_game_root(install.root), base_maps)
            patch_maps.mkdir(parents=True)
            self.assertEqual(derive_map_studio_for_game_root(install.root), patch_maps)
        self.assertIsNone(derive_map_studio_for_game_root(Path("does-not-exist")))

    def test_default_server_matches_multiserver_default_port(self):
        self.assertEqual(DEFAULT_SERVER, "localhost:38281")

    def test_launch_vanilla_resolves_before_moving_the_overlay(self):
        toolchain = FakeToolchain()
        launched: list[tuple[str, ...]] = []

        def launch(processes):
            launched.extend(tuple(spec.arguments) for spec in processes)
            return [Process(10), Process(11)]

        workflow = LauncherWorkflow(self.repo, toolchain=toolchain, process_launcher=launch)
        workflow.randomize_and_launch(
            self.settings(enemy_inputs=False),
            EnemizerOptions(enabled=False),
            process_is_running=lambda: False,
        )
        self.assertTrue(self.install.mods.is_dir())

        pids = workflow.launch_vanilla(self.settings(), process_is_running=lambda: False)
        self.assertEqual(pids, (10, 11))
        self.assertFalse(self.install.mods.exists())
        # bb-archipelago#177: a vanilla launch resolves {game_path} too, so the
        # emulator is handed the real game directory and never has to consult
        # its own (possibly empty) library config.
        self.assertEqual(
            launched[-2:], [("--game", str(self.install.base)), ()]
        )
        preserved = [
            path for path in self.root.glob("game/.*") if "bb-ap-disabled" in path.name
        ]
        self.assertEqual(len(preserved), 1)

    def test_launch_vanilla_drops_the_ap_client_from_a_generated_plan(self):
        """Review W3: the only plan a packaged player has must launch vanilla.

        `generate_process_plan` always pins the AP client with
        {runtime_config}, {ledger} and --log-file {client_log}, and a vanilla
        launch has no client runtime configuration for them. Refusing on those
        placeholders made the button fail on every healthy setup, leaving the
        overlay active and the game unlaunched; the AP client is dropped
        instead.
        """

        write_process_plan(
            self.process_plan,
            generate_process_plan(
                shad_executable=self.shad,
                runtime_build="bb-runtime-r1",
                slot="Hunter",
                client_executable=self.client,
            ),
            force=True,
        )
        launched: list[tuple[str, tuple[str, ...]]] = []

        def launch(processes):
            launched.extend((spec.name, tuple(spec.arguments)) for spec in processes)
            return [Process(10)]

        workflow = LauncherWorkflow(
            self.repo, toolchain=FakeToolchain(), process_launcher=launch
        )
        messages: list[str] = []
        pids = workflow.launch_vanilla(
            self.settings(), progress=messages.append, process_is_running=lambda: False
        )
        self.assertEqual(pids, (10,))
        self.assertEqual(
            [name for name, _arguments in launched],
            ["shadPS4"],
            "the AP client must not be launched without a runtime configuration",
        )
        self.assertEqual(launched[0][1], (str(self.install.base),))
        self.assertTrue(
            any("AP client" in message for message in messages),
            f"the dropped component must be named in the progress log: {messages}",
        )

    def test_a_stale_bare_id_plan_refuses_before_the_overlay_is_touched(self):
        # bb-archipelago#177: every playtester has a pre-#177 plan on disk, and
        # write_process_plan will not overwrite one without force. A launch
        # that used it would boot shadPS4 into "Game ID or file path not
        # found" -- after a full build. Refuse it at the same point a client
        # placeholder is refused: before anything is mutated.
        launched: list[tuple[str, ...]] = []

        def launch(processes):
            launched.extend(tuple(spec.arguments) for spec in processes)
            return [Process(10), Process(11)]

        workflow = LauncherWorkflow(
            self.repo, toolchain=FakeToolchain(), process_launcher=launch
        )
        # Control: the current plan launches, so the launcher list is witnessed
        # non-empty before the stale plan is asked to add nothing to it.
        workflow.randomize_and_launch(
            self.settings(enemy_inputs=False),
            EnemizerOptions(enabled=False),
            process_is_running=lambda: False,
        )
        self.assertEqual(len(launched), 2)
        self.assertTrue(self.install.mods.is_dir())

        value = json.loads(self.process_plan.read_text(encoding="utf-8"))
        value["processes"][0]["arguments"] = ["CUSA03173"]
        self.process_plan.write_text(json.dumps(value), encoding="utf-8")
        with self.assertRaisesRegex(ValidationError, "bare game ID"):
            workflow.randomize_and_launch(
                self.settings(enemy_inputs=False),
                EnemizerOptions(enabled=False),
                process_is_running=lambda: False,
            )
        with self.assertRaisesRegex(ValidationError, "regenerate the launch plan"):
            workflow.launch_vanilla(self.settings(), process_is_running=lambda: False)
        # Nothing was spawned, and the active overlay was not moved aside --
        # the refusal costs the player neither a build nor a reinstall.
        self.assertEqual(len(launched), 2)
        self.assertTrue(self.install.mods.is_dir())

    def _write_plan_with_server(self, server: str) -> None:
        """A process plan whose AP client is pinned at ``server``.

        The fixture's default plan leaves the AP client's arguments empty,
        which makes the seed/slot identity check a no-op (there is no server
        address to compare against). These tests need a real address so the
        check has something to remember and compare.
        """
        value = json.loads(self.process_plan.read_text(encoding="utf-8"))
        for spec in value["processes"]:
            if spec["name"] == "AP client":
                spec["arguments"] = [server]
        self.process_plan.write_text(json.dumps(value), encoding="utf-8")

    def test_reconnect_with_stale_saved_server_credentials_is_refused_until_overridden(self):
        """bb-archipelago#347 acceptance test 6.

        A player launches seed A against a server, quits, then relaunches
        (or reconnects) with a *different* seed package selected but the
        same saved AP server address -- exactly what a stale
        ``ap_server``/settings round-trip produces. The stale connection
        must be refused and delivery must stay disarmed until the player
        explicitly overrides it; a bare retry must keep refusing.
        """
        self._write_plan_with_server("localhost:38281")
        launched: list[tuple[str, ...]] = []

        def launch(processes):
            launched.extend(tuple(spec.arguments) for spec in processes)
            return [Process(10), Process(11)]

        workflow = LauncherWorkflow(self.repo, toolchain=FakeToolchain(), process_launcher=launch)

        # First connect: seed A, slot Hunter. Nothing recorded yet, so this
        # succeeds and locks the server to seed A/Hunter.
        workflow.randomize_and_launch(
            self.settings(enemy_inputs=False),
            EnemizerOptions(enabled=False),
            process_is_running=lambda: False,
        )
        self.assertEqual(len(launched), 2)

        # Reconnect/relaunch: a different seed package is now selected (the
        # request's seed_name changed) but the saved server is untouched --
        # the stale-credentials scenario from the issue.
        request = json.loads(self.request.read_text(encoding="utf-8"))
        request["enemizer_seed"] = "seed-name:2"
        self.request.write_text(json.dumps(request), encoding="utf-8")

        with self.assertRaises(WorkflowError) as raised:
            workflow.randomize_and_launch(
                self.settings(enemy_inputs=False),
                EnemizerOptions(enabled=False),
                process_is_running=lambda: False,
            )
        message = str(raised.exception)
        # The warning must name both identities so the player knows which
        # launcher input to fix.
        self.assertIn("seed-name:1", message)
        self.assertIn("seed-name:2", message)
        self.assertIn("localhost:38281", message)
        # Delivery stayed disarmed: no second launch was spawned.
        self.assertEqual(len(launched), 2)

        # A bare retry (no override) keeps refusing -- it is not a one-shot
        # warning that clears itself.
        with self.assertRaises(WorkflowError):
            workflow.randomize_and_launch(
                self.settings(enemy_inputs=False),
                EnemizerOptions(enabled=False),
                process_is_running=lambda: False,
            )
        self.assertEqual(len(launched), 2)

        # The explicit override proceeds and re-locks the server to the new
        # seed package.
        workflow.randomize_and_launch(
            self.settings(enemy_inputs=False),
            EnemizerOptions(enabled=False),
            allow_seed_mismatch=True,
            process_is_running=lambda: False,
        )
        self.assertEqual(len(launched), 4)

        # Once re-locked, relaunching the same (now current) seed package
        # against the same server needs no override.
        workflow.randomize_and_launch(
            self.settings(enemy_inputs=False),
            EnemizerOptions(enabled=False),
            process_is_running=lambda: False,
        )
        self.assertEqual(len(launched), 6)

    def test_seed_slot_mismatch_with_same_slot_name_is_refused(self):
        """Acceptance test 2: a different AP seed with the same slot name."""
        self._write_plan_with_server("localhost:38281")
        workflow = LauncherWorkflow(
            self.repo, toolchain=FakeToolchain(),
            process_launcher=lambda _processes: [Process(10)],
        )
        workflow.randomize_and_launch(
            self.settings(enemy_inputs=False),
            EnemizerOptions(enabled=False),
            process_is_running=lambda: False,
        )
        request = json.loads(self.request.read_text(encoding="utf-8"))
        request["enemizer_seed"] = "a-different-seed"
        self.request.write_text(json.dumps(request), encoding="utf-8")
        with self.assertRaises(WorkflowError):
            workflow.randomize_and_launch(
                self.settings(enemy_inputs=False),
                EnemizerOptions(enabled=False),
                process_is_running=lambda: False,
            )

    def test_seed_slot_mismatch_with_same_seed_different_slot_is_refused(self):
        """Acceptance test 3: the same AP seed with a different slot name."""
        self._write_plan_with_server("localhost:38281")
        workflow = LauncherWorkflow(
            self.repo, toolchain=FakeToolchain(),
            process_launcher=lambda _processes: [Process(10)],
        )
        workflow.randomize_and_launch(
            self.settings(enemy_inputs=False),
            EnemizerOptions(enabled=False),
            process_is_running=lambda: False,
        )
        request = json.loads(self.request.read_text(encoding="utf-8"))
        request["player_name"] = "SomeoneElse"
        self.request.write_text(json.dumps(request), encoding="utf-8")
        with self.assertRaises(WorkflowError):
            workflow.randomize_and_launch(
                self.settings(enemy_inputs=False),
                EnemizerOptions(enabled=False),
                player_name="SomeoneElse",
                process_is_running=lambda: False,
            )

    def test_matching_seed_package_and_server_launches_normally(self):
        """Acceptance test 1: matching seed package + AP room + slot."""
        self._write_plan_with_server("localhost:38281")
        launched: list[tuple[str, ...]] = []

        def launch(processes):
            launched.extend(tuple(spec.arguments) for spec in processes)
            return [Process(10), Process(11)]

        workflow = LauncherWorkflow(self.repo, toolchain=FakeToolchain(), process_launcher=launch)
        workflow.randomize_and_launch(
            self.settings(enemy_inputs=False),
            EnemizerOptions(enabled=False),
            process_is_running=lambda: False,
        )
        workflow.randomize_and_launch(
            self.settings(enemy_inputs=False),
            EnemizerOptions(enabled=False),
            process_is_running=lambda: False,
        )
        self.assertEqual(len(launched), 4)

    def test_restore_previous_reactivates_the_prior_seed(self):
        toolchain = FakeToolchain()
        workflow = LauncherWorkflow(
            self.repo,
            toolchain=toolchain,
            process_launcher=lambda _processes: [Process(1), Process(2)],
        )
        first = workflow.randomize_and_launch(
            self.settings(enemy_inputs=False),
            EnemizerOptions(enabled=False),
            process_is_running=lambda: False,
        )
        request = json.loads(self.request.read_text(encoding="utf-8"))
        request["seed_name"] = "other-seed"
        self.request.write_text(json.dumps(request), encoding="utf-8")
        second = workflow.randomize_and_launch(
            self.settings(enemy_inputs=False),
            EnemizerOptions(enabled=False),
            process_is_running=lambda: False,
        )
        self.assertEqual(first.cache_key, second.cache_key)
        active = json.loads((self.install.mods / OWNER_NAME).read_text(encoding="utf-8"))
        self.assertEqual(active["cache_key"], second.cache_key)
        self.assertEqual(active["identity"]["seed"], "other-seed")

        restored = workflow.restore_previous(
            self.settings(enemy_inputs=False), process_is_running=lambda: False
        )
        self.assertEqual(restored, first.cache_key)
        active = json.loads((self.install.mods / OWNER_NAME).read_text(encoding="utf-8"))
        self.assertEqual(active["cache_key"], first.cache_key)
        self.assertNotEqual(active["identity"]["seed"], "other-seed")

    def test_force_rebuild_evicts_the_cache_and_replans(self):
        toolchain = FakeToolchain()
        workflow = LauncherWorkflow(
            self.repo,
            toolchain=toolchain,
            process_launcher=lambda _processes: [Process(1), Process(2)],
        )
        options = EnemizerOptions(enabled=False)
        first = workflow.randomize_and_launch(
            self.settings(enemy_inputs=False), options, process_is_running=lambda: False
        )
        second = workflow.randomize_and_launch(
            self.settings(enemy_inputs=False), options, process_is_running=lambda: False
        )
        self.assertFalse(first.reused)
        self.assertTrue(second.reused)
        rebuilt = workflow.randomize_and_launch(
            self.settings(enemy_inputs=False),
            options,
            force_rebuild=True,
            process_is_running=lambda: False,
        )
        self.assertFalse(rebuilt.reused)
        self.assertEqual(rebuilt.cache_key, first.cache_key)


if __name__ == "__main__":
    unittest.main()


class BossPoolSelectionTests(unittest.TestCase):
    def make_app(self, settings_path):
        import tkinter as tk

        app = LauncherApp.__new__(LauncherApp)
        app.interpreter = tk.Tcl()
        app.settings_path = settings_path
        app.fields = {"shad_executable": tk.StringVar(app.interpreter)}
        for name in ("enemy_seed", "ap_server", "player_name", "status"):
            setattr(app, name, tk.StringVar(app.interpreter))
        app.enemy_seed.set("test-seed")
        app.boss_pool = tk.StringVar(app.interpreter, value="reviewed")
        app.boss_selection = ()
        app.boss_summary = tk.StringVar(app.interpreter)
        for name in ("randomize_enemies", "allow_tier_mixing", "normalize_scaling"):
            setattr(app, name, tk.BooleanVar(app.interpreter, value=True))
        for name in ("preserve_locomotion", "no_winter_lanterns", "boss_canary",
                     "release_contracts", "release_spawns", "release_chara", "dock_tracker",
                     "tracker_overlay"):
            setattr(app, name, tk.BooleanVar(app.interpreter))
        app.messagebox = Mock()
        app.root = Mock()
        app._settings = Mock()
        app._settings.return_value.as_dict.return_value = {"format": SETTINGS_FORMAT}
        return app

    def test_selected_pool_reaches_build_options_and_vanilla_keeps_choice(self):
        app = self.make_app(Path("unused.json"))
        app.boss_selection = ("ludwig", "rom")
        app.boss_pool.set("reviewed")
        self.assertEqual(("reviewed", ()), (app._enemizer_options(None).boss_pool,
                                            app._enemizer_options(None).boss_selection))
        app.boss_pool.set("custom")
        self.assertEqual(("custom", ("ludwig", "rom")), (app._enemizer_options(None).boss_pool,
                                                         app._enemizer_options(None).boss_selection))
        app._update_boss_summary()  # make_app skips __init__ and its pool trace
        self.assertIn("2 chosen, they repeat to fill all 21 arenas: Ludwig, Rom",
                      app.boss_summary.get())
        app.randomize_enemies.set(False)
        self.assertIsNone(app._enemizer_options(None).boss_pool)
        self.assertEqual((), app._enemizer_options(None).boss_selection)
        self.assertEqual("custom", app.boss_pool.get())
        app.randomize_enemies.set(True)
        self.assertEqual("custom", app._enemizer_options(None).boss_pool)
        app.boss_canary.set(True)
        self.assertIsNone(app._enemizer_options(None).boss_pool)

    def test_pool_survives_saving_and_reopening_setup(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            app = self.make_app(path)
            app.boss_selection = ("abhorrent-beast", "ludwig")
            app.boss_pool.set("custom")
            app._save_settings()
            reopened = self.make_app(path)
            reopened._load_settings_if_present()
            options = reopened._enemizer_options(None)
            self.assertEqual(("custom", ("abhorrent-beast", "ludwig")),
                             (options.boss_pool, options.boss_selection))
            app.messagebox.showerror.assert_not_called()
            reopened.messagebox.showwarning.assert_not_called()

    def test_saved_good_pool_opens_as_the_good_preset(self):
        from tools.bb_enemizer.boss_selection import PRESETS

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            path.write_text(json.dumps({"format": SETTINGS_FORMAT, "enemy_seed": "test-seed",
                                        "boss_pool": "good"}), encoding="utf-8")
            app = self.make_app(path)
            app._load_settings_if_present()
            options = app._enemizer_options(None)
            self.assertEqual(("custom", tuple(sorted(PRESETS["good"]))),
                             (options.boss_pool, options.boss_selection))

    def test_dock_tracker_survives_reopening_and_defaults_off(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            app = self.make_app(path)
            app.dock_tracker.set(True)
            app._save_settings()
            reopened = self.make_app(path)
            reopened._load_settings_if_present()
            self.assertTrue(reopened.dock_tracker.get())
            for old_value in (None, "yes", 1):
                with self.subTest(old_value=old_value):
                    path.write_text(json.dumps({"format": SETTINGS_FORMAT,
                                                "enemy_seed": "test-seed",
                                                "dock_tracker": old_value}), encoding="utf-8")
                    reopened._load_settings_if_present()
                    self.assertFalse(reopened.dock_tracker.get())

    def test_tracker_overlay_survives_reopening_and_defaults_off(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            app = self.make_app(path)
            app.tracker_overlay.set(True)
            app._save_settings()
            reopened = self.make_app(path)
            reopened._load_settings_if_present()
            self.assertTrue(reopened.tracker_overlay.get())
            path.write_text(json.dumps({"format": SETTINGS_FORMAT, "enemy_seed": "test-seed"}),
                            encoding="utf-8")
            reopened._load_settings_if_present()
            self.assertFalse(reopened.tracker_overlay.get())

    def test_legacy_or_unknown_pool_settings_use_reviewed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            app = self.make_app(path)
            for old_value in (None, True, False, "unknown", {}, []):
                with self.subTest(old_value=old_value):
                    path.write_text(json.dumps({"format": SETTINGS_FORMAT,
                                                "enemy_seed": "test-seed",
                                                "boss_pool": old_value}), encoding="utf-8")
                    app.boss_pool.set("custom")
                    app._load_settings_if_present()
                    self.assertEqual("reviewed", app._enemizer_options(None).boss_pool)


class FakeMessagebox:
    """Records every dialog in call order, so a test can witness which fired."""

    def __init__(self):
        self.calls: list[tuple[str, str, str]] = []

    def showinfo(self, title, message, **_kwargs):
        self.calls.append(("info", title, message))

    def showerror(self, title, message, **_kwargs):
        self.calls.append(("error", title, message))


class FakeRoot:
    def after(self, _delay, callback=None, *args):
        if callback is not None:
            callback(*args)


class FakeApp:
    """The exact surface LauncherApp._finished touches, with no Tk involved."""

    def __init__(self):
        self.messagebox = FakeMessagebox()
        self.root = FakeRoot()
        self.log: list[str] = []
        self.busy: list[bool] = []
        self.refreshed = 0

    _set_busy = lambda self, value: self.busy.append(value)

    def _append_log(self, message):
        self.log.append(message)

    def _refresh_status(self):
        self.refreshed += 1

    def _check_grants_armed(self):
        pass


class Result:
    def __init__(self, **values):
        self.cache_key = "0" * 64
        self.enemizer_enabled = False
        self.client_config = Path("runtime-config.json")
        self.ledger = Path("ledger.json")
        self.client_log = Path("client.log")
        self.shad_process_log = Path("shadps4.log")
        self.early_exit = None
        self.grants_bridge = False
        self.__dict__.update(values)


class LauncherUiEarlyExitTests(unittest.TestCase):
    def test_a_client_early_exit_replaces_the_success_popup_with_its_message(self):
        message = "OpenProcess error 5: run the launcher as administrator"
        log = Path("state") / "sessions" / "abc" / "client.log"
        app = FakeApp()
        LauncherApp._finished(
            app,
            Result(early_exit=EarlyExit("AP client", 1, log, message), client_log=log),
        )
        self.assertEqual([kind for kind, _title, _body in app.messagebox.calls], ["error"])
        _kind, title, body = app.messagebox.calls[0]
        self.assertEqual(title, "AP client stopped")
        self.assertIn(message, body)
        self.assertIn("exit code 1", body)
        self.assertIn(str(log), body)
        self.assertIn(f"Client log: {log}", app.log)

    def test_a_shadps4_early_exit_names_shadps4_in_the_title_and_body(self):
        # bb-archipelago#175: the dialog blamed the AP client whichever child
        # died.  The title and body must name the process that exited.
        message = "Fatal: failed to load mod file at boot"
        log = Path("state") / "sessions" / "abc" / "shadps4.log"
        app = FakeApp()
        LauncherApp._finished(
            app,
            Result(early_exit=EarlyExit("shadPS4", 1, log, message), shad_process_log=log),
        )
        _kind, title, body = app.messagebox.calls[0]
        self.assertEqual(title, "shadPS4 stopped")
        self.assertTrue(body.startswith("shadPS4 exited with exit code 1"))
        self.assertIn(message, body)
        self.assertIn(str(log), body)
        self.assertNotIn("AP client", body)
        self.assertIn(f"shadPS4 log: {log}", app.log)

    def test_a_healthy_launch_still_reports_success_and_names_the_client_log(self):
        app = FakeApp()
        LauncherApp._finished(app, Result())
        self.assertEqual(
            [(kind, title) for kind, title, _body in app.messagebox.calls],
            [("info", "Bloodborne AP started")],
        )
        self.assertIn("Client log: client.log", app.log)
        self.assertIn("shadPS4 log: shadps4.log", app.log)


class RandomizeWithoutLaunchTests(unittest.TestCase):
    """Randomize reports what it built and leaves Launch to start the game."""

    class Status:
        def __init__(self):
            self.value = ""

        def set(self, value):
            self.value = value

    def _randomized(self, *, reused, swaps, enabled=True):
        from types import SimpleNamespace

        app = FakeApp()
        app.status = self.Status()
        app._randomized_key = None
        enemizer = None if swaps is None else SimpleNamespace(manifest={"swaps": [{}] * swaps})
        prepared = SimpleNamespace(
            build=SimpleNamespace(cache_key="ab" * 32, manifest={}),
            enemizer=enemizer, reused=reused,
        )
        LauncherApp._randomized(app, prepared, EnemizerOptions(enabled=enabled))
        return app

    def test_a_fresh_build_names_its_swaps_and_points_at_launch(self):
        app = self._randomized(reused=False, swaps=412)
        self.assertEqual(app._randomized_key, "ab" * 32)
        self.assertEqual(app.busy, [False])
        # Reported in the action bar and log only: no modal to dismiss.
        self.assertEqual(app.log, [app.status.value])
        self.assertIn("412 enemy swaps", app.status.value)
        self.assertIn("built and verified", app.status.value)
        self.assertIn("Press Launch to play", app.status.value)

    def test_a_cached_vanilla_build_says_so(self):
        app = self._randomized(reused=True, swaps=None, enabled=False)
        self.assertIn("enemies unchanged", app.status.value)
        self.assertIn("already built", app.status.value)


class HiddenDetailsLayoutTests(unittest.TestCase):
    def test_hidden_details_release_reserved_space(self):
        from unittest.mock import Mock
        app = Mock()
        LauncherApp._set_session_details_visible(app, False)
        app.log_frame.master.rowconfigure.assert_called_once_with(1, weight=0, minsize=0)
        app.log_frame.grid_remove.assert_called_once()
        LauncherApp._set_session_details_visible(app, True)
        app.log_frame.master.rowconfigure.assert_called_with(1, weight=1, minsize=120)
        app.log_frame.grid.assert_called_once()
