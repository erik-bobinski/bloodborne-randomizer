"""The standalone boss container stays equivalent to the research bundle."""
from __future__ import annotations

from tools.test_tiers import private_inputs
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import tools.bb_inputs as bb_inputs
from tools.bb_enemizer.scaling import load_params, load_scaling_params
from tools.bb_inputs import DEFAULT_BUNDLE, read_blob, read_prefix, redirect_default_bundle
from tools.build_standalone_enemy_data import (
    BOSS_INPUTS_OUTPUT,
    INVENTORY_SOURCE,
    LITERALS_PATH,
    SCALING_OUTPUT,
    boss_container_is_current,
    chalice_inventory_maps,
    read_boss_container,
    write_boss_container,
)
from tools.check_standalone_boss_inputs import SAMPLE_ROUTES, compare
from tools.standalone_boss_builder import main as boss_entry
from tools.build_standalone_enemy_data import BOSS_INPUTS_OUTPUT as BOSS_INPUTS

LITERAL = re.compile(rb"(?<![\w])-?\d+(?![\w])")


class RedirectedReads:
    def __enter__(self):
        redirect_default_bundle(BOSS_INPUTS)
        return self

    def __exit__(self, *_exc):
        redirect_default_bundle(None)


class SlimBossContainerTests(unittest.TestCase):
    @private_inputs
    def test_entry_point_and_generator_agree_and_the_container_is_current(self):
        self.assertEqual(BOSS_INPUTS, BOSS_INPUTS_OUTPUT)
        self.assertTrue(boss_container_is_current(DEFAULT_BUNDLE),
                        "run tools/build_standalone_enemy_data.py")

    @private_inputs
    def test_container_holds_only_the_declared_slim_inputs(self):
        files, meta = read_boss_container(BOSS_INPUTS)
        events = read_prefix(DEFAULT_BUNDLE, "event/")
        self.assertEqual(27, len(events))
        self.assertEqual(sorted([*events, INVENTORY_SOURCE, "params/NpcParam.csv",
                                 "params/SpEffectParam.csv", LITERALS_PATH]), sorted(files))
        for name, data in events.items():
            with self.subTest(event=name):
                self.assertEqual(data, files[name])
        self.assertEqual("bb-standalone-boss-inputs-v1", meta["format"])
        self.assertEqual(str(len(files)), meta["file_count"])

    @private_inputs
    def test_inventory_keeps_fixed_and_donor_chalice_rows_verbatim_in_order(self):
        files, _meta = read_boss_container(BOSS_INPUTS)
        full = read_blob(DEFAULT_BUNDLE, INVENTORY_SOURCE).decode("utf-8").splitlines(keepends=True)
        slim = files[INVENTORY_SOURCE].decode("utf-8").splitlines(keepends=True)
        self.assertEqual(full[0], slim[0])
        positions = {row: index for index, row in enumerate(full)}
        order = [positions[row] for row in slim]
        self.assertEqual(sorted(order), order)
        maps = {row.split("\t")[1] for row in slim[1:] if "/" in row.split("\t")[0]}
        self.assertEqual(set(chalice_inventory_maps()), maps)
        self.assertEqual(10, len(maps))
        self.assertLess(len(slim), len(full) // 10)

    @private_inputs
    def test_parameter_cells_are_exactly_the_shipped_scaling_cells(self):
        with RedirectedReads():
            npcs, effects = load_params(DEFAULT_BUNDLE)
        self.assertEqual(load_scaling_params(SCALING_OUTPUT), (npcs, effects))
        self.assertEqual(set(range(7401, 7414)), {key for key in effects if 7401 <= key <= 7413})

    @private_inputs
    def test_collision_literal_scans_see_the_same_integers(self):
        def literals() -> set[int]:
            values: set[int] = set()
            for prefix in ("event/", "mined/"):
                for blob in read_prefix(DEFAULT_BUNDLE, prefix).values():
                    values.update(int(value) for value in LITERAL.findall(blob))
            return values

        full = literals()
        with RedirectedReads():
            slim = literals()
        self.assertGreater(len(full), 40000)
        self.assertEqual(full, slim)

    @private_inputs
    def test_container_drift_is_detected_from_logical_content(self):
        files, meta = read_boss_container(BOSS_INPUTS)
        with tempfile.TemporaryDirectory() as raw:
            copy = Path(raw) / "copy.sqlite"
            write_boss_container(copy, files, meta)
            self.assertTrue(boss_container_is_current(DEFAULT_BUNDLE, copy))
            changed = dict(files)
            changed[LITERALS_PATH] = files[LITERALS_PATH] + b"1\n"
            write_boss_container(copy, changed, meta)
            self.assertFalse(boss_container_is_current(DEFAULT_BUNDLE, copy))


class BundleRedirectTests(unittest.TestCase):
    def tearDown(self):
        redirect_default_bundle(None)

    def test_without_a_redirect_every_bundle_path_is_used_as_given(self):
        other = Path("elsewhere/bundle.db")
        self.assertIs(other, bb_inputs._effective_bundle(other))
        self.assertIs(DEFAULT_BUNDLE, bb_inputs._effective_bundle(DEFAULT_BUNDLE))

    @private_inputs
    def test_redirect_serves_only_reads_addressed_to_the_default_bundle(self):
        redirect_default_bundle(BOSS_INPUTS)
        self.assertEqual(BOSS_INPUTS, bb_inputs._effective_bundle(DEFAULT_BUNDLE))
        other = Path("elsewhere/bundle.db")
        self.assertIs(other, bb_inputs._effective_bundle(other))
        self.assertEqual(4, len(read_prefix(DEFAULT_BUNDLE, "mined/"))
                         + len(read_prefix(DEFAULT_BUNDLE, "params/")))
        with self.assertRaisesRegex(SystemExit, "not in the bundle"):
            read_blob(DEFAULT_BUNDLE, "mined/msb_regions.tsv")
        redirect_default_bundle(None)
        self.assertGreater(len(read_blob(DEFAULT_BUNDLE, "mined/msb_regions.tsv")), 0)

    def test_redirect_to_a_missing_container_fails_closed(self):
        with self.assertRaisesRegex(SystemExit, "no slim input container"):
            redirect_default_bundle(Path("missing/standalone_boss_inputs.sqlite"))
        self.assertIsNone(bb_inputs._DEFAULT_BUNDLE_REDIRECT)


class StandaloneBossEntryTests(unittest.TestCase):
    def tearDown(self):
        redirect_default_bundle(None)

    def test_entry_refuses_ap_only_and_bundle_options(self):
        for refused in (["--bundle", "x.db"], ["--event-overrides", "x"], ["--arena", "rom"]):
            with self.subTest(refused=refused[0]), \
                    self.assertRaisesRegex(SystemExit, "does not accept"):
                boss_entry(["--pool", "reviewed", *refused])
        with self.assertRaisesRegex(SystemExit, "requires --pool"):
            boss_entry(["--pool", "finals"])
        self.assertIsNone(bb_inputs._DEFAULT_BUNDLE_REDIRECT)

    def test_entry_selects_player_patches_and_enforces_release_policy(self):
        seen = []

        def fake_main(arguments):
            seen.append((list(arguments), bb_inputs._effective_bundle(DEFAULT_BUNDLE)))
            return 0

        with patch("tools.build_boss_encounters.main", fake_main):
            self.assertEqual(0, boss_entry(["--pool", "good", "--seed", "s"]))
        from tools.standalone_boss_builder import NATIVE_ROUTES, NATIVE_PLANS
        self.assertEqual([(["--pool", "good", "--seed", "s", "--release-boss-policy",
                           "--native-routes", *map(str, NATIVE_ROUTES),
                           "--native-plans", str(NATIVE_PLANS)], DEFAULT_BUNDLE)], seen)
        self.assertIsNone(bb_inputs._DEFAULT_BUNDLE_REDIRECT)


class BossPlanEquivalenceTests(unittest.TestCase):
    @private_inputs
    def test_sample_routes_plan_identically_from_bundle_and_slim_container(self):
        # Full matrix: python -m tools.check_standalone_boss_inputs
        bundle, slim = compare(SAMPLE_ROUTES)
        self.assertEqual(len(SAMPLE_ROUTES), len(bundle))
        for route, digest in bundle.items():
            with self.subTest(route=route):
                self.assertRegex(digest, r"\A[0-9a-f]{64}\Z")
                self.assertEqual(digest, slim[route])


if __name__ == "__main__":
    unittest.main()
