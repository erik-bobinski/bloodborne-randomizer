import json
import unittest
from collections import Counter
from pathlib import Path

from tools.bb_enemizer.boss_selection import (
    CHALICE_FAMILIES, PRESETS, RELEASE_ARENAS, SELECTABLE_FAMILIES, SelectionError,
    assign_selected_bosses, family_of, max_placements, normalize_selection, repeat_conflicts,
)
from tools.bb_enemizer.release_boss_policy import release_route_allowed

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = json.loads((ROOT / "tools/bb_enemizer/native_plan_templates.json").read_text(encoding="utf-8"))["plans"]
ROUTES = [tuple(key.split("/")) for key in TEMPLATES]
CONFLICTS = repeat_conflicts(TEMPLATES)


def assign(seed, selection):
    """As a research-bundle build: repeated routes that share identifiers are avoided."""
    return assign_selected_bosses(seed, ROUTES, selection, forbidden_combinations=CONFLICTS)


def assign_native(seed, selection):
    """As a native build, which gives each repeated placement its own identifiers."""
    return assign_selected_bosses(seed, ROUTES, selection)


def complete_graph(arenas, donors):
    return [(arena, donor) for arena in arenas for donor in donors if arena != donor]


class SelectionNormalizationTests(unittest.TestCase):
    def test_presets_expand_and_merge_with_names(self):
        self.assertEqual(normalize_selection(["preset:chalice", "ludwig"]),
                         tuple(sorted((*CHALICE_FAMILIES, "ludwig"))))

    def test_unknown_names_and_empty_selections_are_refused(self):
        for selection in (["gehrman"], ["living-failures"], ["preset:main", "living-failures"],
                          ["preset:nope"], [], [" "]):
            with self.subTest(selection=selection), self.assertRaises(ValueError):
                normalize_selection(selection)

    def test_every_preset_names_selectable_families(self):
        for name, families in PRESETS.items():
            with self.subTest(preset=name):
                self.assertLessEqual(set(families), set(SELECTABLE_FAMILIES))
                self.assertNotIn("living-failures", normalize_selection(["preset:" + name]))
        self.assertEqual(len(PRESETS["good"]), len(RELEASE_ARENAS))


class SyntheticAssignmentTests(unittest.TestCase):
    def test_fewer_families_repeat_evenly_without_self_pairs(self):
        # Family names must be selectable, so use real names on a toy arena set.
        arenas = ("amygdala", "rom", "ebrietas", "micolash", "laurence")
        routes = complete_graph(arenas, ("ludwig", "rom"))
        result = assign_selected_bosses("s", routes, ["ludwig", "rom"], arenas=arenas, release=False)
        self.assertEqual(set(result.arena_to_donor), set(arenas))
        self.assertEqual(sorted(result.placements().values()), [2, 3])
        self.assertNotEqual(result.arena_to_donor["rom"], "rom")
        for arena, donor in result.arena_to_donor.items():
            self.assertNotEqual(arena, donor)
        self.assertFalse(result.self_pairs)

    def test_more_families_than_arenas_places_each_at_most_once(self):
        arenas = ("amygdala", "rom", "ebrietas")
        donors = ("ludwig", "laurence", "micolash", "lady-maria", "cleric-beast")
        result = assign_selected_bosses("s", complete_graph(arenas, donors), donors,
                                        arenas=arenas, release=False)
        self.assertEqual(len(set(result.arena_to_donor.values())), 3)

    def test_forbidden_repeat_pairs_are_avoided(self):
        arenas = ("amygdala", "rom", "ebrietas", "micolash")
        routes = complete_graph(arenas, ("ludwig", "laurence"))
        forbidden = [{("amygdala", "ludwig"), ("rom", "ludwig")},
                     {("amygdala", "laurence"), ("rom", "laurence")}]
        for seed in "abcdef":
            result = assign_selected_bosses(seed, routes, ["ludwig", "laurence"], arenas=arenas,
                                            release=False, forbidden_combinations=forbidden)
            self.assertNotEqual(result.arena_to_donor["amygdala"], result.arena_to_donor["rom"])

    def test_repeat_limits_are_reported_instead_of_searched(self):
        arenas = ("amygdala", "rom", "ebrietas")
        routes = complete_graph(arenas, ("ludwig",))
        forbidden = [{(a, "ludwig"), (b, "ludwig")} for a in arenas for b in arenas if a < b]
        with self.assertRaises(SelectionError) as raised:
            assign_selected_bosses("s", routes, ["ludwig"], arenas=arenas, release=False,
                                   forbidden_combinations=forbidden)
        self.assertEqual(raised.exception.report["max_placements"], {"ludwig": 1})

    def test_max_placements_counts_one_route_per_arena(self):
        routes = [("a", "x"), ("a", "y"), ("b", "x"), ("c", "x")]
        self.assertEqual(max_placements(routes, ()), 3)
        self.assertEqual(max_placements(routes, [frozenset({("b", "x"), ("c", "x")})]), 2)


class ShippedRouteAssignmentTests(unittest.TestCase):
    def test_presets_fill_every_release_arena_with_supported_routes(self):
        for preset in PRESETS:
            for seed in ("one", "two"):
                with self.subTest(preset=preset, seed=seed):
                    result = assign(seed, ["preset:" + preset])
                    self.assertEqual(set(result.arena_to_donor), set(RELEASE_ARENAS))
                    self.assertEqual(len(result.arena_to_donor), 21)
                    self.assertIn("living-failures", result.arena_to_donor)
                    self.assertNotIn("living-failures", result.arena_to_donor.values())
                    for arena, donor in result.arena_to_donor.items():
                        self.assertNotEqual(arena, donor)
                        self.assertIn((arena, donor), ROUTES)
                        self.assertTrue(release_route_allowed(arena, donor))
                    self.assertFalse(result.self_pairs)

    def test_small_selections_repeat_every_family_and_respect_conflicts(self):
        selection = ["father-gascoigne", "abhorrent-beast", "blood-starved-beast",
                     "lady-maria", "shadows-of-yharnam"]
        result = assign("seed", selection)
        self.assertEqual(set(result.placements()), set(selection))
        self.assertEqual(sorted(result.placements().values()), [4, 4, 4, 4, 5])
        chosen = set(result.arena_to_donor.items())
        for conflict in CONFLICTS:
            self.assertFalse(conflict <= chosen, sorted(conflict))

    def test_selection_is_deterministic_per_seed(self):
        self.assertEqual(assign("x", ["preset:chalice"]).as_dict(),
                         assign("x", ["preset:chalice"]).as_dict())

    def test_shared_identifiers_limit_repeats_without_native_remaps(self):
        with self.assertRaises(SelectionError) as raised:
            assign("seed", ["orphan-of-kos"])
        self.assertLess(raised.exception.report["max_placements"]["orphan-of-kos"], len(RELEASE_ARENAS))

    def test_every_boss_alone_fills_every_arena(self):
        for family in SELECTABLE_FAMILIES:
            with self.subTest(family=family):
                result = assign_native("oops", [family])
                self.assertEqual(set(RELEASE_ARENAS),
                                 set(result.arena_to_donor) | set(result.vanilla_arenas))
                self.assertFalse(set(result.arena_to_donor) & set(result.vanilla_arenas))
                # Only its own arena, and Micolash's when it does not fit,
                # keep their vanilla fights.
                self.assertLessEqual(set(result.vanilla_arenas), {family, "micolash"})
                self.assertEqual(result.self_pairs, tuple(a for a in (family,) if a in RELEASE_ARENAS))
                self.assertEqual({family}, set(result.placements()))
                for arena, donor in result.arena_to_donor.items():
                    self.assertTrue(release_route_allowed(arena, donor))

    def test_micolash_stays_vanilla_only_when_no_chosen_boss_fits(self):
        result = assign_native("seed", ["cleric-beast"])
        self.assertEqual(("cleric-beast", "micolash"), result.vanilla_arenas)
        self.assertEqual({"cleric-beast": 20}, result.placements())
        self.assertNotIn("micolash", result.arena_to_family)
        fits = assign_native("seed", ["cleric-beast", "orphan-of-kos"])
        self.assertEqual("orphan-of-kos", fits.arena_to_family["micolash"])
        self.assertEqual("bb-boss-selection-assignment-v2", fits.as_dict()["format"])

    def test_own_arena_is_used_only_when_needed(self):
        for seed in ("one", "two", "three"):
            with self.subTest(seed=seed):
                assignment = assign_native(seed, ["orphan-of-kos", "ludwig"])
                self.assertEqual(21, len(assignment.arena_to_family))
                self.assertEqual(0, len(assignment.self_pairs))

    def test_an_arena_no_selected_boss_fits_is_reported(self):
        arenas = ("amygdala", "rom")
        with self.assertRaises(SelectionError) as raised:
            assign_selected_bosses("s", [("amygdala", "ludwig")], ["ludwig"], arenas=arenas, release=False)
        self.assertEqual(["rom"], raised.exception.report["arenas_without_routes"])

    def test_repeat_conflicts_cover_the_fixed_gascoigne_allocation(self):
        self.assertIn(frozenset({("amygdala", "father-gascoigne"), ("ebrietas", "father-gascoigne")}),
                      CONFLICTS)
        self.assertTrue(all(len({family_of(d) for _a, d in pair}) == 1 for pair in CONFLICTS))

    def test_unstored_flags_do_not_count_as_shared(self):
        self.assertFalse([pair for pair in CONFLICTS
                          if {donor for _a, donor in pair} == {"moon-presence"}])


if __name__ == "__main__":
    unittest.main()
