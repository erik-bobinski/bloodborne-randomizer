import unittest
from tools.bb_enemizer.release_boss_policy import MICOLASH_OVERSIZED_DONORS, release_graph, release_route_allowed
from tools.bb_enemizer.good_boss_pool import assign_good_bosses
from tools.bb_enemizer.boss_pool import assign_donors
from tools.build_boss_encounters import good_boss_routes, implemented_compatibility, reviewed_compatibility

ONCE_WITHHELD = ("gehrman", "living-failures", "the-one-reborn")


class ReleaseBossPolicyTests(unittest.TestCase):
    def test_every_arena_and_every_boss_takes_part(self):
        graph = release_graph(reviewed_compatibility())
        self.assertEqual(graph.keys(), implemented_compatibility().keys())
        self.assertEqual(len(graph), 22)
        donors = {donor for options in graph.values() for donor in options}
        self.assertEqual(donors, set(graph))
        for boss in ONCE_WITHHELD:
            self.assertGreaterEqual(sum(boss in options for options in graph.values()), 20)

    def test_the_usual_shuffle_moves_every_boss_once(self):
        graph = release_graph(reviewed_compatibility())
        for seed in range(30):
            assignment = assign_donors(str(seed), graph)
            self.assertEqual(set(assignment), set(graph))
            self.assertEqual(set(assignment.values()), set(graph))
            for arena, donor in assignment.items():
                self.assertNotEqual(arena, donor)
                self.assertTrue(release_route_allowed(arena, donor))

    def test_micolash_rejects_oversized_bodies_and_keeps_bsb(self):
        for donor in MICOLASH_OVERSIZED_DONORS:
            with self.subTest(donor=donor):
                self.assertFalse(release_route_allowed('micolash', donor))
        self.assertIn('blood-starved-beast', release_graph(reviewed_compatibility())['micolash'])

    def test_the_best_fights_fill_every_arena(self):
        for seed in range(30):
            assignment = assign_good_bosses(str(seed), good_boss_routes(), release=True, allow_self=False)
            self.assertEqual(len(assignment.arena_to_donor), 22)
            self.assertEqual(len(set(assignment.arena_to_family.values())), 22)
            for arena, donor in assignment.arena_to_donor.items():
                self.assertTrue(release_route_allowed(arena, donor))
                self.assertNotEqual(arena, donor)
            self.assertFalse(assignment.self_pairs)


if __name__ == "__main__":
    unittest.main()
