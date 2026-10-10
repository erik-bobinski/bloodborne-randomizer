import unittest
from tools.bb_enemizer.release_boss_policy import MICOLASH_OVERSIZED_DONORS, release_graph, release_route_allowed
from tools.bb_enemizer.good_boss_pool import GOOD_FAMILIES, assign_good_bosses
from tools.bb_enemizer.boss_pool import assign_donors
from tools.build_boss_encounters import good_boss_routes, reviewed_compatibility

class ReleaseBossPolicyTests(unittest.TestCase):
    def test_gehrman_is_neither_donor_nor_destination(self):
        graph = release_graph(reviewed_compatibility())
        self.assertNotIn('gehrman', graph)
        self.assertEqual(len(graph), 20)
        for donors in graph.values():
            self.assertNotIn('gehrman', donors)

    def test_micolash_rejects_oversized_bodies_and_keeps_bsb(self):
        for donor in MICOLASH_OVERSIZED_DONORS:
            with self.subTest(donor=donor):
                self.assertFalse(release_route_allowed('micolash', donor))
        self.assertIn('blood-starved-beast', release_graph(reviewed_compatibility())['micolash'])

    def test_one_reborn_donor_is_excluded_everywhere(self):
        arenas = set(reviewed_compatibility()) | {'unobserved-future-arena'}
        for arena in arenas:
            with self.subTest(arena=arena):
                self.assertFalse(release_route_allowed(arena, 'the-one-reborn'))
        graph = release_graph(reviewed_compatibility())
        for donors in graph.values():
            self.assertNotIn('the-one-reborn', donors)
        self.assertNotIn('the-one-reborn', graph)
        self.assertNotIn('the-one-reborn', GOOD_FAMILIES)

    def test_reviewed_pool_preserves_native_one_reborn_and_has_complete_matching(self):
        graph = release_graph(reviewed_compatibility())
        for seed in range(30):
            assignment = assign_donors(str(seed), graph)
            self.assertNotIn('the-one-reborn', assignment)
            self.assertEqual(len(assignment), 20)
            self.assertNotIn('the-one-reborn', assignment.values())

    def test_release_good_pool_covers_21_families_across_seeds(self):
        for seed in range(30):
            assignment = assign_good_bosses(str(seed), good_boss_routes(), release=True, allow_self=False)
            self.assertEqual(len(assignment.arena_to_donor), 21)
            self.assertIn("the-one-reborn", assignment.arena_to_donor)
            self.assertNotIn("the-one-reborn", assignment.arena_to_donor.values())
            self.assertEqual(len(set(assignment.arena_to_family.values())), 21)
            for arena, donor in assignment.arena_to_donor.items():
                self.assertTrue(release_route_allowed(arena, donor))
                self.assertNotEqual(arena, donor)
            self.assertFalse(assignment.self_pairs)
