"""Boss SFX additions land in the route's own receiving maps and regions."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parents[1] / "tools/bb_enemizer/native_plan_templates.json"


class NativePlanSfxTargetTests(unittest.TestCase):
    def test_sfx_additions_follow_the_receiving_arena(self):
        plans = json.loads(TEMPLATES.read_text(encoding="utf-8"))["plans"]
        checked = []
        for route, plan in sorted(plans.items()):
            sfx = plan.get("boss_sfx_additions", [])
            if not sfx:
                continue
            maps = ({row["destination_map"] for row in plan.get("primary_init_source_bindings", [])}
                    | {row["destination_map"] for row in plan.get("boss_region_additions", [])})
            added = {(row["destination_map"], row["destination_region"])
                     for row in plan.get("boss_region_additions", [])}
            for row in sfx:
                with self.subTest(route=route, event=row["destination_event"]):
                    self.assertIn(row["destination_map"], maps)
                    if row["destination_region_name"].startswith("ap_"):
                        # A region this route adds must be added in the same map.
                        self.assertIn((row["destination_map"], row["destination_region_name"]), added)
                checked.append(route)
        # Living Failures donor routes carry pinned universe SFX at every arena.
        self.assertGreaterEqual(len({route for route in checked if route.endswith("/living-failures")}), 20)

    def test_generator_spawn_parts_are_the_receiving_actors(self):
        plans = json.loads(TEMPLATES.read_text(encoding="utf-8"))["plans"]
        checked = 0
        for route, plan in sorted(plans.items()):
            actors = {(row["destination_map"], row["destination_part"])
                      for row in plan.get("primary_init_source_bindings", [])}
            for row in plan.get("boss_generator_additions", []):
                for part in row.get("spawn_part_map", {}).values():
                    if part.startswith("ap_"):
                        continue  # a helper part this plan adds
                    with self.subTest(route=route, event=row["destination_event"]):
                        # An original part must be this arena's receiving actor.
                        self.assertIn((row["destination_map"], part), actors)
                    checked += 1
        self.assertGreater(checked, 0)


if __name__ == "__main__":
    unittest.main()
