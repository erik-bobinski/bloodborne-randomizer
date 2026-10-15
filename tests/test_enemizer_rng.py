"""Versioned RNG stability and seed/request/receipt migration (#536)."""
from __future__ import annotations

from tools.test_tiers import private_inputs
import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from bb_launcher.core import SeedCache, ValidationError
from bb_launcher.integrated.enemizer import parse_enemizer_options
from bb_launcher.integrated.protocol import ProtocolError
from bb_launcher.workflow import EnemizerOptions, EnemizerToolchain, _request_identity
from tools.bb_enemizer.cli import main
from tools.bb_enemizer.inventory import (
    apply_archetype_tag, classify_slot, load_slot_overrides, load_slots, load_tags,
)
from tools.bb_enemizer.model import EnemyTag, SlotPolicy
from tools.bb_enemizer.planner import EnemizerConfig, plan_swaps
from tools.bb_enemizer.rng_version import slot_rng
from tools.bb_standalone_app.pipeline import RandomizerRequest
from tools.bb_standalone_app.settings import AppSettings
from tools.build_standalone_randomizer import EnemyOptions, _parse_args, _verify_enemy_plan
from test_bb_enemizer import slot
from test_launcher_core import identity, sample_plan
from test_launcher_workflow import _request_payload
from test_standalone_mod_export import make_overlay, write_json, file_record
from tools.export_standalone_mod import validate_overlay, BUILD_IDENTITY_NAME, BUILD_RECEIPT_NAME
from test_standalone_package import standalone_entry

_build_parser = standalone_entry._build_parser
build_request = standalone_entry.build_request

ROOT = Path(__file__).resolve().parents[1]


class PlacementRngTests(unittest.TestCase):
    def setUp(self):
        # A redundant donor keeps the archetype pool unchanged when removing or
        # protecting the first logical placement. Two equally scaled variants
        # make both random decisions observable, rather than only family choice.
        self.slots = [slot("m21_00_00_00", "removable", 1000),
                      slot("m22_00_00_00", "same-donor", 1000),
                      slot("m23_00_00_00", "donor-low", 2000, "c2000"),
                      slot("m23_00_00_00", "donor-high", 2001, "c2000"),
                      slot("m24_01_00_00", "target", 3000, "c3000"),
                      slot("m24_01_00_11", "target", 3000, "c3000"),
                      slot("m25_00_00_00", "other", 4000, "c4000")]
        self.policies = {s.key: SlotPolicy(True, "test") for s in self.slots}

    def choices(self, slots, policies=None, *, seed="seed", version="slot-v2", tags=None):
        swaps, _ = plan_swaps(slots, policies or self.policies, tags or {},
                              EnemizerConfig(seed, rng_version=version))
        self.assertTrue(swaps)
        return {s.logical_key: s for s in swaps}

    def test_removing_unrelated_slot_preserves_choices_with_same_pool(self):
        families, variants = set(), set()
        for index in range(30):
            before = self.choices(self.slots, seed=str(index))
            after = self.choices(self.slots[1:], seed=str(index))
            self.assertEqual(len(before) - 1, len(after))
            for key, swap in after.items():
                self.assertEqual(before[key].json(), swap.json())
            families.update(s.target.model_name for s in after.values())
            variants.update(s.target.npc_param_id for s in after.values())
        self.assertGreater(len(families), 2)
        self.assertTrue({2000, 2001}.issubset(variants))

    def test_protecting_unrelated_slot_preserves_choices_with_same_pool(self):
        policies = dict(self.policies)
        policies[self.slots[0].key] = SlotPolicy(False, "test exclusion")
        before = self.choices(self.slots)
        after = self.choices(self.slots, policies)
        self.assertEqual(len(before) - 1, len(after))
        self.assertEqual({k: v.json() for k, v in before.items() if k in after},
                         {k: v.json() for k, v in after.items()})

    def test_rejecting_unrelated_slot_preserves_choices_with_same_pool(self):
        policies = dict(self.policies)
        # The donor roster is unchanged; only this slot's compatibility bans change.
        policies[self.slots[0].key] = SlotPolicy(
            True, "test", bans=tuple(s.archetype.key for s in self.slots))
        before = self.choices(self.slots)
        after = self.choices(self.slots, policies)
        self.assertEqual(len(before) - 1, len(after))
        self.assertEqual({k: v.json() for k, v in before.items() if k in after},
                         {k: v.json() for k, v in after.items()})

    def test_alternate_states_and_input_order_remain_coupled(self):
        before = self.choices(self.slots)
        after = self.choices(list(reversed(self.slots)))
        self.assertEqual({k: v.json() for k, v in before.items()},
                         {k: v.json() for k, v in after.items()})
        coupled = before[self.slots[4].logical_key]
        self.assertEqual(2, len(coupled.destination_keys))
        single = self.choices([s for s in self.slots if s != self.slots[5]])
        self.assertEqual(coupled.target, single[coupled.logical_key].target)

    def test_legacy_shared_stream_is_observable(self):
        # This test witnesses the old behavior instead of asserting a universal
        # property on an empty population or a trivial single-candidate roster.
        changed = False
        for index in range(10):
            before = self.choices(self.slots, seed=str(index), version="legacy-v1")
            after = self.choices(self.slots[1:], seed=str(index), version="legacy-v1")
            changed |= any(before[k].target != v.target for k, v in after.items())
        self.assertTrue(changed)

    def test_framing_and_domains_have_distinct_streams(self):
        states = [slot_rng("a:b", "c", "family").getstate(),
                  slot_rng("a", "b:c", "family").getstate(),
                  slot_rng("a:b", "c", "variant").getstate(),
                  slot_rng("a:b", "c\N{SNOWMAN}", "family").getstate()]
        self.assertEqual(len(states), len(set(states)))

    @private_inputs
    def test_exact_legacy_catalog_fixture(self):
        # Captured from origin/main's planner before this change, independently
        # compared to the new legacy branch. Full enriched swap JSON is pinned.
        slots = load_slots(ROOT / "research/enemizer/standalone_enemy_inventory.tsv")
        tags = load_tags(ROOT / "research/enemizer/enemy_tags.json")
        overrides = load_slot_overrides(ROOT / "research/enemizer/slot_policy.json")
        policies = {s.key: apply_archetype_tag(classify_slot(s, overrides), tags.get(s.archetype.key))
                    for s in slots}
        swaps, _ = plan_swaps(slots, policies, tags, EnemizerConfig("12345"))
        explicit, _ = plan_swaps(slots, policies, tags,
                                 EnemizerConfig("12345", rng_version="legacy-v1"))
        self.assertEqual(4186, len(slots))
        self.assertEqual(308, len(swaps))
        payload = json.dumps([s.json() for s in swaps], sort_keys=True, separators=(",", ":"))
        self.assertEqual("d4cf32e59ce907747c92690b103e3bab144593e31379155d44aa5f05e20dd8ff",
                         hashlib.sha256(payload.encode()).hexdigest())
        self.assertEqual([s.json() for s in swaps], [s.json() for s in explicit])

    def test_unknown_version_refuses_planning(self):
        for value in (None, "future-v3", 2):
            with self.assertRaises(ValueError):
                EnemizerConfig("seed", rng_version=value)


class RngMigrationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def cli_plan(self, request=None, version=None):
        output = self.root / "plan.json"
        args = ["--inventory", str(ROOT / "research/enemizer/standalone_enemy_inventory.tsv"),
                "--output", str(output)]
        if request is None:
            args += ["--seed", "12345"]
        else:
            path = self.root / "request.json"
            path.write_text(json.dumps(request))
            args += ["--ap-request", str(path)]
        if version is not None:
            args += ["--rng-version", version]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0, main(args))
        return json.loads(output.read_text())

    @private_inputs
    def test_unversioned_requests_and_cli_seed_keep_legacy(self):
        plain = self.cli_plan()
        self.assertEqual("legacy-v1", plain["rng_version"])
        for format in ("bb-seed-request-v1", "bb-enemizer-request-v1"):
            requested = self.cli_plan({"format": format, "enemizer_seed": "12345"})
            self.assertEqual(plain["swaps"], requested["swaps"])
            self.assertEqual("legacy-v1", requested["rng_version"])

    @private_inputs
    def test_versioned_request_matches_explicit_cli_and_refuses_override(self):
        request = {"format": "bb-seed-request-v1", "enemizer_seed": "12345",
                   "enemizer_rng_version": "slot-v2"}
        self.assertEqual(self.cli_plan(version="slot-v2"), self.cli_plan(request))
        with self.assertRaisesRegex(SystemExit, "conflicts"):
            self.cli_plan(request, "legacy-v1")
        request["enemizer_rng_version"] = "future-v3"
        with self.assertRaisesRegex(SystemExit, "unsupported"):
            self.cli_plan(request)

    def test_launcher_request_identity_defaults_and_validates_version(self):
        path = self.root / "request.json"
        request = _request_payload("bb-seed-request-v1")
        for version in (None, "legacy-v1", "slot-v2", "future-v3"):
            if version is not None:
                request["enemizer_rng_version"] = version
            path.write_text(json.dumps(request))
            if version == "future-v3":
                with self.assertRaisesRegex(ValidationError, "unsupported"):
                    _request_identity(path)
            else:
                self.assertEqual(version or "legacy-v1", _request_identity(path)["enemizer_rng_version"])
        self.assertIsNone(EnemizerOptions().rng_version)

    def test_integrated_ap_options_accept_only_known_version(self):
        self.assertIsNone(parse_enemizer_options({}).rng_version)
        self.assertEqual("slot-v2", parse_enemizer_options({"enemizer": {"rng_version": "slot-v2"}}).rng_version)
        with self.assertRaises(ProtocolError):
            parse_enemizer_options({"enemizer": {"rng_version": "future-v3"}})

    def test_integrated_ap_options_accept_vanilla_or_chosen_bosses(self):
        from bb_launcher.integrated.enemizer import enemizer_options_record

        vanilla = parse_enemizer_options({"enemizer": {"enabled": True, "boss_pool": "good"}})
        self.assertEqual(("reviewed", ()), (vanilla.boss_pool, vanilla.boss_selection))
        self.assertNotIn("boss_selection", enemizer_options_record(vanilla))
        chosen = parse_enemizer_options({"enemizer": {
            "enabled": True, "boss_pool": "custom", "boss_selection": ["rom", "ludwig"]}})
        self.assertEqual(("custom", ("ludwig", "rom")), (chosen.boss_pool, chosen.boss_selection))
        self.assertEqual(["ludwig", "rom"], enemizer_options_record(chosen)["boss_selection"])
        self.assertIsNone(parse_enemizer_options({"enemizer": {"boss_pool": "custom"}}).boss_pool)
        for bad in (["gehrman"], "ludwig", [1]):
            with self.subTest(bad=bad), self.assertRaises(ProtocolError):
                parse_enemizer_options({"enemizer": {
                    "enabled": True, "boss_pool": "custom", "boss_selection": bad}})

    def test_old_saved_setup_retains_legacy_and_fresh_setup_uses_slot(self):
        self.assertEqual("slot-v2", AppSettings().enemy_rng_version)
        old = AppSettings.from_mapping({"randomize_enemies": True})
        self.assertEqual("legacy-v1", old.enemy_rng_version)
        request = RandomizerRequest.from_settings(old, seed="old-seed")
        self.assertEqual("legacy-v1", request.enemy_rng_version)
        self.assertEqual("slot-v2", AppSettings.from_mapping({"enemy_rng_version": "slot-v2"}).enemy_rng_version)
        self.assertEqual("legacy-v1", EnemyOptions().rng_version)
        required = ["--seed", "x", "--gameparam", "g", "--paramdef", "p", "--item-writer", "w",
                    "--output", "o", "--apply"]
        self.assertEqual("slot-v2", _parse_args(required).enemy_options.rng_version)
        self.assertEqual("legacy-v1", _parse_args(required + ["--enemy-rng-version", "legacy-v1"]).enemy_options.rng_version)
        public = ["--seed", "x", "--game-root", "g", "--output", "o"]
        self.assertEqual("slot-v2", build_request(_build_parser().parse_args(public)).enemy_rng_version)
        self.assertEqual("legacy-v1", build_request(_build_parser().parse_args(
            public + ["--enemy-rng-version", "legacy-v1"])).enemy_rng_version)

    def test_standalone_rejects_plan_version_mismatch_but_reads_old_plan(self):
        path = self.root / "plan.json"
        plan = sample_plan("seed")
        path.write_text(json.dumps(plan))
        self.assertEqual(plan, _verify_enemy_plan(path, "seed"))
        with self.assertRaisesRegex(ValueError, "invalid"):
            _verify_enemy_plan(path, "seed", "slot-v2")
        plan["rng_version"] = "slot-v2"
        path.write_text(json.dumps(plan))
        self.assertEqual(plan, _verify_enemy_plan(path, "seed", "slot-v2"))

    def test_cache_versions_are_distinct_retained_and_checked(self):
        binder = self.root / "binder"
        binder.write_bytes(b"binder")
        maps = self.root / "maps"
        maps.mkdir()
        (maps / "m24_01_00_00.msb.dcx").write_bytes(b"map")
        path = self.root / "plan.json"
        plan = sample_plan("seed")
        cache = SeedCache(self.root / "cache")
        old = identity("seed", b"binder", enemizer_seed="seed")
        path.write_text(json.dumps(plan))
        for invalid in (False, "", "future-v3"):
            malformed = replace(old, options={**old.options, "enemy_rng_version": invalid})
            with self.assertRaisesRegex(ValidationError, "unsupported"):
                cache.build(malformed, binder, maps, enemizer_plan=path)
        legacy = cache.build(old, binder, maps, enemizer_plan=path)
        # A previous cache with no version in its manifest still verifies.
        manifest_path = legacy.path / "seed-manifest.json"
        record = json.loads(manifest_path.read_text())
        record["enemizer"]["plan"].pop("rng_version")
        manifest_path.write_text(json.dumps(record))
        cache.verify(legacy.path)
        modern = replace(old, options={**old.options, "enemy_rng_version": "slot-v2"})
        self.assertNotEqual(old.cache_key, modern.cache_key)
        with self.assertRaisesRegex(ValidationError, "RNG version"):
            cache.build(modern, binder, maps, enemizer_plan=path)
        plan["rng_version"] = "slot-v2"
        path.write_text(json.dumps(plan))
        built = cache.build(modern, binder, maps, enemizer_plan=path)
        self.assertEqual("slot-v2", built.manifest["enemizer"]["plan"]["rng_version"])
        self.assertTrue(cache.build(modern, binder, maps, enemizer_plan=path).reused)
        manifest_path = built.path / "seed-manifest.json"
        record = json.loads(manifest_path.read_text())
        record["enemizer"]["plan"]["rng_version"] = "legacy-v1"
        manifest_path.write_text(json.dumps(record))
        with self.assertRaisesRegex(ValidationError, "RNG version"):
            cache.verify(built.path)

    def test_toolchain_forwards_version_and_refuses_wrong_planner_receipt(self):
        from tests.player_inputs_fixture import write_player_inputs
        maps = self.root / "maps"
        maps.mkdir()
        (maps / 'm24_01_00_00.msb.dcx').write_bytes(b'map')
        gameparam, paramdef = self.root / 'gameparam', self.root / 'paramdef'
        gameparam.write_bytes(b'parameters')
        paramdef.write_bytes(b'definitions')
        writer = self.root / 'tools/BBEnemizerWriter.exe'
        writer.parent.mkdir()
        writer.write_bytes(b'writer')
        inventory = self.root / "inventory.tsv"
        inventory.write_text("inventory")
        commands = []
        wrong_version = False
        def runner(command, cwd, progress):
            commands.append(command)
            if command[1] == '--player-inputs':
                write_player_inputs(command[5], command[2], command[3], command[4])
                return
            plan = sample_plan("seed")
            plan["rng_version"] = "legacy-v1" if wrong_version else command[command.index("--rng-version") + 1]
            Path(command[command.index("--output") + 1]).write_text(json.dumps(plan))
        toolchain = EnemizerToolchain(ROOT, runner=runner, app_root=self.root)
        arguments = dict(seed="seed", inventory=inventory, map_studio_source=maps,
                         gameparam=gameparam, paramdef=paramdef,
                         output_root=self.root / "output",
                         allow_tier_mixing=True, preserve_locomotion=False,
                         plan_only=True, progress=lambda _: None, rng_version="slot-v2")
        built = toolchain.build(**arguments)
        self.assertEqual("slot-v2", built.manifest["rng_version"])
        self.assertEqual("slot-v2", commands[1][commands[1].index("--rng-version") + 1])
        wrong_version = True
        arguments['output_root'] = self.root / 'wrong-output'
        with self.assertRaisesRegex(ValidationError, "RNG version"):
            toolchain.build(**arguments)

    def test_export_binds_version_to_identity_and_reads_legacy_packages(self):
        overlay = make_overlay(self.root)
        validate_overlay(overlay)
        identity_path = overlay / BUILD_IDENTITY_NAME
        plan_path = overlay / "standalone-enemy-plan.json"
        receipt_path = overlay / BUILD_RECEIPT_NAME
        identity_value = json.loads(identity_path.read_text())
        identity_value["options"]["enemies"]["rng_version"] = "slot-v2"
        def update_receipt():
            identity_value["enemy_plan_sha256"] = hashlib.sha256(plan_path.read_bytes()).hexdigest()
            write_json(identity_path, identity_value)
            receipt = json.loads(receipt_path.read_text())
            receipt["identity_sha256"] = hashlib.sha256(identity_path.read_bytes()).hexdigest()
            receipt["files"] = [file_record(overlay, row["path"]) for row in receipt["files"]]
            write_json(receipt_path, receipt)
        update_receipt()
        with self.assertRaisesRegex(ValueError, "RNG version"):
            validate_overlay(overlay)
        plan = json.loads(plan_path.read_text())
        plan["rng_version"] = "slot-v2"
        write_json(plan_path, plan)
        update_receipt()
        self.assertEqual("slot-v2", validate_overlay(overlay).identity["options"]["enemies"]["rng_version"])
