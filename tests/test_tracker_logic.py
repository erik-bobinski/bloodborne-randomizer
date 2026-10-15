"""The `bb-tracker-logic-v1` table and its shared parity fixture.

docs/SPEC-in-game-tracker.md, sections 5.2, 7 and 9. The table goes into slot
data and into standalone plans; the fixture is what the clients repo's Rust
evaluator is tested against, so a stale fixture is a red here, not a silent
drift there.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from tools.bb_standalone import StandaloneOptions, generate_plan, verify_plan
from tools.bb_standalone.schema import GAMEPARAM_PATH, PARAMDEF_PATH
from tools.build_tracker_logic_cases import FIXTURE, FORMAT, build, render
from worlds.bloodborne import ITEM_ID_BY_KEY, LOCATION_ID_BY_KEY, STARTING_TOOL_KEYS
from worlds.bloodborne.logic_graph import (
    NATIVE_PASSWORD_GRANT,
    TRACKER_LOGIC_FORMAT,
    GraphProfile,
    active_graph,
    evaluate_tracker_logic,
    tracker_logic,
)
from worlds.bloodborne.runtime_bindings import LOCATION_BINDINGS

SOURCE_HASHES = {GAMEPARAM_PATH: "a" * 64, PARAMDEF_PATH: "b" * 64}
EVERYTHING = GraphProfile(include_dlc=True, alternate_gaol=True, hemwick_gate=True,
                          one_time_enemy_checks=True)


class TableShapeTests(unittest.TestCase):
    def test_every_name_the_table_uses_is_declared_in_it(self):
        table = tracker_logic(active_graph(EVERYTHING))
        self.assertEqual(TRACKER_LOGIC_FORMAT, table["format"])
        regions = set(table["regions"])
        self.assertGreater(len(regions), 20)
        used: set[str] = set(table["starting"])
        for entrance in table["entrances"]:
            self.assertIn(entrance["from"], regions)
            self.assertIn(entrance["to"], regions)
            used |= {key for clause in entrance["any_of"] for key in clause}
        for row in table["locations"].values():
            self.assertIn(row["region"], regions)
            used |= {key for clause in row["any_of"] for key in clause}
            if row["event"]:
                used.add(row["event"])
        self.assertIn("hemwick_access", used)
        self.assertEqual(used, set(table["labels"]))
        self.assertEqual(set(table["items"].values()), used & set(ITEM_ID_BY_KEY))

    def test_location_and_item_ids_are_the_published_ones(self):
        graph = active_graph(EVERYTHING)
        table = tracker_logic(graph)
        self.assertEqual(
            {str(LOCATION_ID_BY_KEY[location.key]): location.key for location in graph.locations},
            {location_id: row["key"] for location_id, row in table["locations"].items()},
        )
        for item_id, key in table["items"].items():
            self.assertEqual(str(ITEM_ID_BY_KEY[key]), item_id)
        self.assertEqual(sorted(STARTING_TOOL_KEYS), table["starting"])

    def test_flags_and_names_appear_only_in_the_standalone_table(self):
        graph = active_graph(GraphProfile(native_password=True))
        plain = tracker_logic(graph)
        flagged = tracker_logic(graph, standalone=True)
        self.assertNotIn("event_flag", next(iter(plain["locations"].values())))
        self.assertNotIn("name", next(iter(plain["locations"].values())))
        names = {location.key: location.name for location in graph.locations}
        for row in flagged["locations"].values():
            self.assertEqual(LOCATION_BINDINGS[row["key"]].event_flag, row["event_flag"])
            self.assertEqual(names[row["key"]], row["name"])
            self.assertTrue(row["name"])

    def test_implied_grants_come_from_the_profile(self):
        self.assertNotIn({"when": NATIVE_PASSWORD_GRANT.when, "grants": NATIVE_PASSWORD_GRANT.grants},
                         tracker_logic(active_graph(EVERYTHING))["implied"])
        self.assertEqual(
            [{"when": NATIVE_PASSWORD_GRANT.when, "grants": NATIVE_PASSWORD_GRANT.grants}],
            tracker_logic(active_graph(GraphProfile(native_password=True)))["implied"],
        )


class StandalonePlanTests(unittest.TestCase):
    def test_the_plan_carries_the_native_password_table_with_flags(self):
        options = StandaloneOptions(include_dlc=True)
        plan = generate_plan("tracker-plan", SOURCE_HASHES, options)
        verify_plan(plan)
        expected = tracker_logic(
            active_graph(GraphProfile(include_dlc=True, native_password=True)),
            standalone=True)
        self.assertEqual(expected, plan["tracker_logic"])

    def test_the_table_holds_no_placement(self):
        # Seed-independent, so it cannot be carrying what any seed placed:
        # the tracker shows where checks are, never what they hold.
        first = generate_plan("tracker-spoiler-a", SOURCE_HASHES)
        second = generate_plan("tracker-spoiler-b", SOURCE_HASHES)
        self.assertNotEqual(first["placements"], second["placements"])
        self.assertEqual(first["tracker_logic"], second["tracker_logic"])


class EvaluatorTests(unittest.TestCase):
    def setUp(self):
        self.table = tracker_logic(active_graph(EVERYTHING))
        self.gascoigne = str(LOCATION_ID_BY_KEY["boss_father_gascoigne"])

    def test_events_count_only_from_checked_locations(self):
        fresh = evaluate_tracker_logic(self.table, held=["oedon_tomb_key"], checked=[])
        self.assertNotIn("Cathedral Ward", fresh["reached"])
        self.assertEqual(["event_gascoigne_defeated"],
                         fresh["needs"]["Cathedral Ward"]["missing"])
        opened = evaluate_tracker_logic(self.table, held=["oedon_tomb_key"],
                                        checked=[self.gascoigne])
        self.assertIn("Cathedral Ward", opened["reached"])
        self.assertNotIn(self.gascoigne, opened["in_logic"])

    def test_a_region_behind_an_unreached_one_names_its_parent(self):
        fresh = evaluate_tracker_logic(self.table, held=[], checked=[])
        self.assertIn("Byrgenwerth", fresh["needs"])
        self.assertEqual({"parent": "Forbidden Woods"}, fresh["needs"]["Byrgenwerth"])

    def test_questline_checks_are_reported_apart(self):
        opened = evaluate_tracker_logic(self.table, held=["oedon_tomb_key"],
                                        checked=[self.gascoigne])
        self.assertTrue(opened["quest"])
        for location_id in opened["quest"]:
            self.assertTrue(self.table["locations"][location_id]["questline"])
        self.assertFalse(set(opened["quest"]) & set(opened["in_logic"]))

    def test_unknown_checked_ids_are_ignored_not_fatal(self):
        result = evaluate_tracker_logic(self.table, held=[], checked=["1"])
        self.assertIn("Hunter's Dream", result["reached"])


class FixtureTests(unittest.TestCase):
    def test_the_committed_fixture_is_current(self):
        self.assertTrue(FIXTURE.is_file())
        current = FIXTURE.read_text(encoding="utf-8")
        self.assertEqual(render(build()), current,
                         "run: python tools/build_tracker_logic_cases.py")

    def test_the_fixture_covers_the_named_gates_and_a_full_playthrough(self):
        document = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual(FORMAT, document["format"])
        self.assertEqual({"ap-all", "standalone-dlc"}, set(document["tables"]))
        names = [case["name"] for case in document["cases"]]
        for fragment in ("Oedon Tomb Key", "Hemwick", "password", "Moon Presence",
                         "DLC grasp", "standalone sphere 0"):
            self.assertTrue([name for name in names if fragment in name], fragment)
        first, last = (case["expect"] for case in
                       (document["cases"][names.index("standalone sphere 0")],
                        document["cases"][-1]))
        # The replay ends with every region open and nothing left in logic.
        self.assertTrue(first["in_logic"])
        self.assertEqual(document["tables"]["standalone-dlc"]["regions"], last["reached"])
        self.assertFalse(last["in_logic"])
        self.assertFalse(last["quest"])


if __name__ == "__main__":
    unittest.main()
