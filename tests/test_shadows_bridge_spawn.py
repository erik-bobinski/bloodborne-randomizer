"""Keep the carriage correction in the plans shipped to standalone players."""
import json
import unittest
from pathlib import Path

from tools.bb_enemizer.player_boss_inputs import with_seed


class ShadowsBridgeSpawnTests(unittest.TestCase):
    def test_packaged_plan_places_third_shadow_at_bridge_anchor_in_every_state(self):
        path = Path(__file__).resolve().parents[1] / "tools/bb_enemizer/native_plan_templates.json"
        template = json.loads(path.read_text(encoding="utf-8"))["plans"][
            "cleric-beast/shadows-of-yharnam"]
        plan = with_seed(template, "alaric-boss-2026-10-13")
        actors = plan["boss_actor_additions"]
        corrected = [row for row in actors if row["source_entity_id"] == 2700802]
        self.assertEqual({"m24_01_00_00", "m24_01_00_01", "m24_01_00_11"},
                         {row["destination_map"] for row in corrected})
        self.assertEqual(3, len(corrected))
        for row in corrected:
            self.assertEqual("destination-anchor", row.get("placement_policy"))
            self.assertEqual("c5000_0000", row["destination_anchor_part"])
            self.assertEqual(981301, row["destination_entity_id"])
        for row in actors:
            if row["source_entity_id"] != 2700802:
                self.assertIsNone(row.get("placement_policy"))
        templates = json.loads(path.read_text(encoding="utf-8"))["plans"]
        for route, template in templates.items():
            if route.endswith('/shadows-of-yharnam') and route != 'cleric-beast/shadows-of-yharnam':
                for row in template.get('boss_actor_additions', []):
                    if row['source_entity_id'] == 2700802:
                        self.assertIsNone(row.get('placement_policy'))
