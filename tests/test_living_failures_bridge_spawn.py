import unittest
from tests import test_group_donors as fixtures
from tools.test_tiers import private_inputs
from tools.bb_enemizer import group_donors as group

@private_inputs
class LivingFailuresBridgeSpawnTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.GroupDonorTests.setUpClass()

    def test_bridge_waves_use_destination_anchor_placement(self):
        fixture = fixtures.GroupDonorTests
        for arena in group.portable_group_arenas("living-failures"):
            with self.subTest(arena=arena.key):
                plan = group.native_plan_group_donor(arena, "living-failures", fixture.slots,
                                                    fixture.npcs, fixture.effects, "group")
                generators = plan["boss_generator_additions"]
                self.assertEqual(4 * arena.destination_count, len(generators))
                for map_name in {row["destination_map"] for row in generators}:
                    rows = [row for row in generators if row["destination_map"] == map_name]
                    self.assertEqual(4, len({next(iter(row["spawn_part_map"].values())) for row in rows}))
                    points = {next(iter(row["spawn_point_map"].values())) for row in rows}
                    self.assertEqual({"ap_lf_spawn_1", "ap_lf_spawn_2", "ap_lf_spawn_3", "ap_lf_spawn_4"}, points)
                    for region in plan["boss_region_additions"]:
                        if region["destination_map"] == map_name:
                            expected = "destination-anchor" if (arena.key == "cleric-beast"
                                       and region["destination_region"].startswith("ap_lf_spawn_")) else None
                            self.assertEqual(expected, region.get("placement_policy"))
                    self.assertTrue(points.issubset({row["destination_region"]
                                                   for row in plan["boss_region_additions"]
                                                   if row["destination_map"] == map_name}))
