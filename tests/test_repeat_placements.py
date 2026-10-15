import base64
import json
import struct
import unittest
from collections import Counter
from pathlib import Path

from tools.bb_enemizer.boss_selection import (
    RELEASE_ARENAS, SELECTABLE_FAMILIES, assign_selected_bosses, plan_repeat_conflicts,
)
from tools.bb_enemizer.native_flags import ARENA_WINDOWS
from tools.bb_enemizer.repeat_placements import (
    ENTITY_STEP, Placement, arena_slot, plan_remaps, remap_arguments, remap_plan,
)

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tools" / "bb_enemizer"


def plan(map_name="m23_00_00_00", entity=983000, flags=None):
    return {
        "boss_contract": {"allocation": {"phase_event": 12414780, "readiness_flag": 12995105,
                                         "owner_part": "ap_owner", **(flags or {})}},
        "boss_actor_additions": [{
            "destination_map": map_name, "destination_part": "ap_owner",
            "destination_entity_id": entity, "source_part": "ap_owner",
        }],
    }


def placement(arena, value):
    return Placement(arena, "donor", value, frozenset(), frozenset(), frozenset())


class SyntheticRemapTests(unittest.TestCase):
    def test_first_placement_keeps_reviewed_identifiers(self):
        remaps = plan_remaps([placement("rom", plan()), placement("amygdala", plan())])
        self.assertEqual(["rom"], list(remaps))

    def test_later_placement_moves_entities_flags_and_same_map_names(self):
        remap = plan_remaps([placement("blood-starved-beast", plan()),
                             placement("darkbeast-paarl", plan())])["darkbeast-paarl"]
        slot = arena_slot("darkbeast-paarl")
        self.assertEqual(983000 - ENTITY_STEP * slot, remap.ints[983000])
        # The stored flag moves into the arena's own window; the unstored
        # readiness flag is never stored, so sharing it changes nothing.
        self.assertEqual(ARENA_WINDOWS["darkbeast-paarl"], remap.ints[12414780])
        self.assertNotIn(12995105, remap.ints)
        self.assertEqual({("m23_00_00_00", "ap_owner"): f"ap_owner_r{slot:02d}"}, remap.names)
        moved = remap_plan(plan(), remap)
        self.assertEqual(f"ap_owner_r{slot:02d}", moved["boss_contract"]["allocation"]["owner_part"])
        row = moved["boss_actor_additions"][0]
        self.assertEqual((f"ap_owner_r{slot:02d}", "ap_owner", remap.ints[983000]),
                         (row["destination_part"], row["source_part"], row["destination_entity_id"]))
        self.assertEqual("bb-repeat-placement-remap-v1",
                         moved["boss_contract"]["repeat_placement_remap"]["format"])

    def test_reserved_entity_values_move_to_the_next_band(self):
        slot = arena_slot("rom")
        reserved = {983000 - ENTITY_STEP * slot}
        remap = plan_remaps([placement("amygdala", plan()), placement("rom", plan())], reserved)["rom"]
        self.assertEqual(983000 - ENTITY_STEP * (slot + len(ARENA_WINDOWS)), remap.ints[983000])

    def test_names_in_other_maps_are_kept(self):
        remap = plan_remaps([placement("amygdala", plan("m33_00_00_00")),
                             placement("rom", plan("m32_00_00_00"))])["rom"]
        self.assertFalse(remap.names)

    def test_flag_runs_keep_offsets_above_used_window_flags(self):
        window = ARENA_WINDOWS["rom"]
        flags = {"cleanup_event": 12414784, "notification_flag": 12414785}
        later = Placement("rom", "donor", plan(flags=flags), frozenset(), frozenset({window + 3}),
                          frozenset({window, window + 1}))
        remap = plan_remaps([placement("amygdala", plan(flags=flags)), later])["rom"]
        self.assertEqual([window + 4, window + 8, window + 9],
                         [remap.ints[v] for v in (12414780, 12414784, 12414785)])

    def test_unstored_added_event_moves(self):
        value = plan(flags={"phase_event": 12995200})
        first = Placement("amygdala", "donor", value, frozenset({12995200}), frozenset(), frozenset())
        later = Placement("rom", "donor", value, frozenset({12995200}), frozenset(), frozenset())
        self.assertIn(12995200, plan_remaps([first, later])["rom"].ints)

    def test_full_window_is_refused(self):
        window = ARENA_WINDOWS["rom"]
        later = Placement("rom", "donor", plan(), frozenset(), frozenset({window + 95}), frozenset())
        with self.assertRaisesRegex(ValueError, "no room"):
            plan_remaps([placement("amygdala", plan()), later])

    def test_arguments_are_rewritten_only_when_aligned(self):
        data = struct.pack("<ii", 983000, 7) + b"\x00" + struct.pack("<i", 983000)[:3]
        rewritten = base64.b64decode(remap_arguments(base64.b64encode(data).decode(), {983000: 973000}))
        self.assertEqual(struct.pack("<ii", 973000, 7), rewritten[:8])
        self.assertEqual(data[8:], rewritten[8:])


class ShippedTemplateRemapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.templates = json.loads((DATA / "native_plan_templates.json").read_text(encoding="utf-8"))["plans"]
        routes = json.loads((DATA / "native_routes_update.json").read_text(encoding="utf-8"))
        cls.routes, cls.events = routes["routes"], routes["events"]

    def placements(self, family):
        assignment = assign_selected_bosses("remap", [tuple(k.split("/", 1)) for k in self.templates], [family])
        result = []
        for arena, donor in assignment.arena_to_donor.items():
            key = f"{arena}/{donor}"
            record = self.routes[key]
            relocation = record.get("relocation") or {}
            relocated = {flag for unit in relocation.get("units", ())
                         for flag in range(unit["native"], unit["native"] + unit["width"])}
            event_ids = {self.events[event]["id"] for event in record["events"]}
            result.append(Placement(arena, donor, self.templates[key], frozenset(),
                                    frozenset(event_ids), frozenset(relocated)))
        return result

    def test_every_one_boss_roster_gets_disjoint_identifiers_and_names(self):
        self.assertGreater(len(SELECTABLE_FAMILIES), 0)
        examined_names = examined_entities = 0
        for family in SELECTABLE_FAMILIES:
            with self.subTest(family=family):
                placements = self.placements(family)
                self.assertGreater(len(placements), 0)
                remaps = plan_remaps(placements)
                plans = [remap_plan(dict(p.plan), remaps[p.arena]) if p.arena in remaps else p.plan
                         for p in placements]
                conflicts = plan_repeat_conflicts(
                    (p.arena, p.donor, moved) for p, moved in zip(placements, plans))
                self.assertEqual(0, len(conflicts))
                names = Counter((row["destination_map"], row[field]) for moved in plans
                                for kind, field in (("boss_actor_additions", "destination_part"),
                                                    ("boss_object_additions", "destination_part"),
                                                    ("boss_region_additions", "destination_region"),
                                                    ("boss_generator_additions", "destination_event"),
                                                    ("boss_sfx_additions", "destination_event"))
                                for row in moved.get(kind, []))
                examined_names += len(names)
                duplicates = [name for name, count in names.items() if count > 1]
                self.assertEqual(0, len(duplicates))
                entities = Counter(row["destination_entity_id"] for moved in plans
                                   for row in moved.get("boss_actor_additions", []))
                per_placement = [{row["destination_entity_id"] for row in moved.get("boss_actor_additions", [])}
                                 for moved in plans]
                shared = [e for e in entities if sum(e in ids for ids in per_placement) > 1]
                examined_entities += len(entities)
                self.assertEqual(0, len(shared))
                self.assertLessEqual(len(placements), len(RELEASE_ARENAS))
        self.assertGreater(examined_names, 0)
        self.assertGreater(examined_entities, 0)


if __name__ == "__main__":
    unittest.main()
