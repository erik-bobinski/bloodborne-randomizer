import hashlib
import itertools
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from tools.bb_enemizer.model import Archetype, EnemyTag, Slot, SlotPolicy
from tools.bb_enemizer.model_cost import model_cost_report, read_plan
from tools.bb_enemizer.model_variety import maximum_family_assignment, plan_model_variety
from tools.bb_enemizer.planner import EnemizerConfig, compatible, plan_swaps


def slot(map_name, part, model, npc=100):
    return Slot(f"{map_name}.msb", map_name, part, 100, 0, "h000000", False,
                0, 0, 0, Archetype(model, npc, npc, 0))


class ModelCostTests(unittest.TestCase):
    def make_input(self):
        first = slot("m24_01_00_00", "a", "c1000")
        alternate = slot("m24_01_00_11", "a", "c1000")
        # Untouched and protected slots remain in the census, even when their
        # family also appears as a replacement or in another map state.
        retained = slot("m24_01_00_00", "protected", "c2000")
        overlap = slot("m24_01_00_11", "protected", "c3000")
        duplicate = slot("m24_01_00_11", "duplicate", "c2000", 101)
        plan = {"seed": "fixture", "swaps": [{"destination_keys": [first.key, alternate.key],
                                                 "target": {"model_name": "c3000"}}]}
        return [first, alternate, retained, overlap, duplicate], plan

    def test_retained_models_states_and_duplicate_families(self):
        slots, plan = self.make_input()
        report = model_cost_report(slots, plan)
        self.assertEqual(2, len(report["maps"]))
        self.assertEqual(1, len(report["areas"]))
        area = report["areas"][0]
        self.assertEqual(["c3000"], area["replacement_models"])
        self.assertEqual(["c2000", "c3000"], area["retained_models"])
        self.assertEqual((5, 2, 3, 2), (area["physical_slots"], area["replaced_slots"],
                                      area["retained_slots"], area["distinct_models"]))
        self.assertEqual(3, area["distinct_vanilla_models"])
        self.assertIsNone(area["archive_cost"]["complete_bytes"])
        self.assertEqual({"unknown"}, {r["status"] for r in area["archive_cost"]["unresolved"]})
        self.assertFalse(report["restrictions_added"])

    def test_archive_bytes_shared_aliases_and_overlay_precedence(self):
        slots, plan = self.make_input()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            update = root / "update"
            update.mkdir()
            for name, size in {"c1000.chrbnd.dcx": 2, "c2000.chrbnd.dcx": 3,
                               "c3000.chrbnd.dcx": 5, "c2000.anibnd.dcx": 7}.items():
                (root / name).write_bytes(b"x" * size)
            (update / "c2000.chrbnd.dcx").write_bytes(b"y" * 11)
            aliases = {"c3000": {"animation": "c2000.anibnd.dcx"}}
            report = model_cost_report(slots, plan, roots=[update, root], asset_map=aliases)
            cost = report["areas"][0]["archive_cost"]
            self.assertEqual((3, 23, 23), (cost["distinct_files"], cost["known_bytes"], cost["complete_bytes"]))
            self.assertTrue(report["archives"]["c3000"]["animation"]["alias"])
            # Vanilla c1000 animation remains explicitly missing, not zero.
            vanilla = report["areas"][0]["vanilla_archive_cost"]
            self.assertIsNone(vanilla["complete_bytes"])
            self.assertEqual([{"model": "c1000", "kind": "animation", "status": "missing"}],
                             vanilla["unresolved"])
            # Similar filenames do not establish sharing without evidence.
            unknown = model_cost_report(slots, plan, roots=[root])
            self.assertEqual("missing", unknown["archives"]["c3000"]["animation"]["status"])

    def test_inventory_mismatch_and_empty_population_are_not_silently_ignored(self):
        slots, plan = self.make_input()
        with self.assertRaisesRegex(ValueError, "nonempty"):
            model_cost_report([], {"swaps": []})
        with self.assertRaisesRegex(ValueError, "absent"):
            model_cost_report(slots[1:], plan)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            model_cost_report(slots, {"swaps": plan["swaps"] * 2})
        with self.assertRaisesRegex(ValueError, "source model mismatch"):
            plan["swaps"][0]["destination_sources"] = {slots[0].key: {"model_name": "c9999"}}
            model_cost_report(slots, plan)

    def test_explicit_added_boss_parts_are_counted_and_collisions_rejected(self):
        slots, plan = self.make_input()
        addition = {"destination_map": "m24_01_00_11.msb.dcx", "destination_part": "added",
                    "source_archetype": {"model_name": "c4000"}}
        plan["boss_actor_additions"] = [addition]
        area = model_cost_report(slots, plan)["areas"][0]
        self.assertEqual(["c4000"], area["added_models"])
        self.assertEqual((6, 1, 3, 3), (area["physical_slots"], area["added_slots"],
                                      area["retained_slots"], area["distinct_models"]))
        self.assertEqual(3, area["distinct_vanilla_models"])
        plan["boss_actor_additions"].append(addition)
        with self.assertRaisesRegex(ValueError, "collides"):
            model_cost_report(slots, plan)
        addition["destination_part"] = "protected"
        plan["boss_actor_additions"] = [addition]
        with self.assertRaisesRegex(ValueError, "collides"):
            model_cost_report(slots, plan)

    def test_invalid_archive_root_is_not_misreported_as_missing_assets(self):
        slots, plan = self.make_input()
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "not a directory"):
                model_cost_report(slots, plan, roots=[Path(directory) / "typo"])

    def test_seed_manifest_resolves_and_verifies_its_retained_plan(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            expected = {"swaps": [{"destination_keys": ["m24_01_00_00:a"],
                                    "target": {"model_name": "c1000"}}]}
            content = json.dumps(expected).encode()
            (root / "bb-enemizer-plan.json").write_bytes(content)
            manifest = root / "seed-manifest.json"
            manifest.write_text(json.dumps({"enemizer": {"plan": {
                "name": "bb-enemizer-plan.json", "sha256": hashlib.sha256(content).hexdigest()}}}))
            self.assertEqual(expected, read_plan(manifest)[0])
            (root / "bb-enemizer-plan.json").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "hash differs"):
                read_plan(manifest)


class ModelVarietyTests(unittest.TestCase):
    def test_matching_attains_bruteforce_optimum_in_adversarial_graphs(self):
        # Exhaust all nonempty candidate subsets for three slots. In particular
        # this includes cases where greedy "unused family" selection falls short.
        subsets = [(f,) for f in "abc"] + [("a", "b"), ("a", "c"), ("b", "c"), ("a", "b", "c")]
        examined = 0
        for choices in itertools.product(subsets, repeat=3):
            candidates = {str(i): {f: None for f in families} for i, families in enumerate(choices)}
            optimum = max(len(set(assignment)) for assignment in itertools.product(*choices))
            matching = maximum_family_assignment(candidates)
            self.assertEqual(optimum, len(matching))
            self.assertEqual(len(matching), len(set(matching.values())))
            examined += 1
        self.assertEqual(343, examined)
        # Hall-deficient: three families all depend on the same single slot;
        # two other slots can only use d. Four families/three slots yield two.
        deficient = {"one": {f: None for f in "abc"},
                     "two": {"d": None}, "three": {"d": None}}
        self.assertEqual(2, len(maximum_family_assignment(deficient)))

    def test_stress_uses_compatible_witnesses_and_preserves_ordinary_planning(self):
        slots = [slot("m24_01_00_00", "a", "c1000", 1000),
                 slot("m24_01_00_11", "a", "c1000", 1000),
                 slot("m24_01_00_00", "b", "c1000", 1000),
                 slot("m22_00_00_00", "donor", "c2000", 2000),
                 slot("m23_00_00_00", "donor", "c3000", 3000),
                 slot("m24_01_00_00", "protected", "c9000", 9000),
                 slot("m25_00_00_00", "too_large", "c4000", 4000)]
        policies = {s.key: SlotPolicy(True, "fixture", size_class="M") for s in slots}
        policies[slots[-2].key] = SlotPolicy(False, "protected fixture")
        tags = {s.archetype.key: EnemyTag(size_class="M") for s in slots}
        tags[slots[-1].archetype.key] = EnemyTag(size_class="XXL")
        # The first focused slot has only c2000, forcing matching to put c3000
        # in the other focused slot instead of consuming c2000 greedily twice.
        for s in slots[:2]:
            policies[s.key] = replace(policies[s.key], bans=(slots[4].archetype.key,))
        config = EnemizerConfig("ordinary")
        before = [s.json() for s in plan_swaps(slots, policies, tags, config)[0]]
        swaps, rejections, objectives = plan_model_variety(slots, policies, tags, config, focus="m24_01")
        self.assertEqual(2, len(swaps))
        self.assertEqual({"c2000", "c3000"}, {s.target.model_name for s in swaps})
        self.assertEqual((2, 2), (objectives[0]["maximum_distinct_replacement_families"],
                                 objectives[0]["achieved_distinct_replacement_families"]))
        self.assertEqual(2, len(swaps[0].destination_keys))
        self.assertTrue(rejections)
        for swap in swaps:
            self.assertTrue(compatible(policies[swap.destination_keys[0]], swap.target.key,
                                       tags[swap.target.key], config)[0])
        self.assertEqual(before, [s.json() for s in plan_swaps(slots, policies, tags, config)[0]])
        reverse = plan_model_variety(list(reversed(slots)), policies, tags, config, focus="m24_01")
        self.assertEqual([s.json() for s in swaps], [s.json() for s in reverse[0]])
