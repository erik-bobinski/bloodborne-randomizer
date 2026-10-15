"""The one logic graph that generation, standalone placement and the tracker share.

docs/SPEC-in-game-tracker.md, section 5.1. The AP-free half pins what each
profile flag does to the graph. The Archipelago half pins that
`create_regions` installs exactly the graph, for every profile, so the world
and the standalone planner cannot drift apart again.
"""

from __future__ import annotations

import itertools
import unittest
from collections import Counter

from worlds.bloodborne.data import (
    ALTERNATE_GAOL_ENTRANCE_NAMES,
    ALTERNATE_GAOL_LOCATION_KEYS,
    ALTERNATE_GAOL_REGIONS,
    DLC_ENTRANCE_NAMES,
    DLC_LOCATION_KEYS,
    DLC_REGIONS,
    HEMWICK_GATE_ENTRANCE_NAME,
    HEMWICK_GATE_ENTRANCE_RULE,
    ONE_TIME_ENEMY_LOCATION_KEYS,
)
from worlds.bloodborne.logic_graph import (
    ALL_NETWORK_LOCATIONS,
    NATIVE_PASSWORD_GRANT,
    ORIGIN_REGION,
    ActiveGraph,
    GraphProfile,
    _validate,
    active_graph,
)
from worlds.bloodborne.model import Entrance

try:
    from worlds.bloodborne import BloodborneWorld
except ImportError:  # pragma: no cover - environment dependent
    BloodborneWorld = None

AP_PROFILES = tuple(
    GraphProfile(include_dlc=dlc, alternate_gaol=gaol, hemwick_gate=hemwick,
                 one_time_enemy_checks=ote)
    for dlc, gaol, hemwick, ote in itertools.product((False, True), repeat=4)
)


def _keys(graph: ActiveGraph) -> set[str]:
    return {location.key for location in graph.locations}


def _entrance_names(graph: ActiveGraph) -> set[str]:
    return {entrance.name for entrance in graph.entrances}


class ProfileShapeTests(unittest.TestCase):
    def test_all_sixteen_ap_profiles_build_a_closed_graph(self):
        self.assertEqual(16, len(set(AP_PROFILES)))
        for profile in AP_PROFILES:
            with self.subTest(profile=profile):
                graph = active_graph(profile)
                self.assertEqual(ORIGIN_REGION, graph.regions[0])
                self.assertEqual(len(graph.regions), len(set(graph.regions)))
                self.assertGreater(len(graph.locations), 400)
                self.assertGreater(len(graph.entrances), 15)
                self.assertNotIn(NATIVE_PASSWORD_GRANT, graph.implied)

    def test_dlc_flag_owns_exactly_the_dlc_regions_entrances_and_locations(self):
        off = active_graph(GraphProfile())
        on = active_graph(GraphProfile(include_dlc=True))
        self.assertEqual(set(on.regions) - set(off.regions), set(DLC_REGIONS))
        self.assertEqual(_entrance_names(on) - _entrance_names(off), set(DLC_ENTRANCE_NAMES))
        added = _keys(on) - _keys(off)
        self.assertTrue(added)
        self.assertLessEqual(added, set(DLC_LOCATION_KEYS))
        self.assertFalse(_keys(off) & set(DLC_LOCATION_KEYS))

    def test_gaol_flag_owns_exactly_the_alternate_routes(self):
        off = active_graph(GraphProfile())
        on = active_graph(GraphProfile(alternate_gaol=True))
        self.assertEqual(set(on.regions) - set(off.regions), set(ALTERNATE_GAOL_REGIONS))
        self.assertEqual(_entrance_names(on) - _entrance_names(off),
                         set(ALTERNATE_GAOL_ENTRANCE_NAMES))
        self.assertTrue(_keys(on) - _keys(off))
        self.assertLessEqual(_keys(on) - _keys(off), set(ALTERNATE_GAOL_LOCATION_KEYS))

    def test_one_time_enemy_flag_only_adds_those_locations(self):
        off = active_graph(GraphProfile())
        on = active_graph(GraphProfile(one_time_enemy_checks=True))
        self.assertEqual(off.regions, on.regions)
        self.assertEqual(off.entrances, on.entrances)
        self.assertEqual(_keys(on) - _keys(off), set(ONE_TIME_ENEMY_LOCATION_KEYS))

    def test_hemwick_flag_only_swaps_the_one_entrance_rule(self):
        off = active_graph(GraphProfile())
        on = active_graph(GraphProfile(hemwick_gate=True))
        self.assertEqual(off.locations, on.locations)
        self.assertEqual([e.name for e in off.entrances], [e.name for e in on.entrances])
        changed = [(a, b) for a, b in zip(off.entrances, on.entrances) if a != b]
        self.assertEqual(1, len(changed))
        vanilla, gated = changed[0]
        self.assertEqual(HEMWICK_GATE_ENTRANCE_NAME, gated.name)
        self.assertEqual(HEMWICK_GATE_ENTRANCE_RULE, gated.rule)
        self.assertNotEqual(HEMWICK_GATE_ENTRANCE_RULE, vanilla.rule)

    def test_locations_keep_the_published_manifest_order(self):
        graph = active_graph(GraphProfile(include_dlc=True, alternate_gaol=True,
                                          one_time_enemy_checks=True))
        order = {location.key: index for index, location in enumerate(ALL_NETWORK_LOCATIONS)}
        indices = [order[location.key] for location in graph.locations]
        self.assertEqual(sorted(indices), indices)
        self.assertEqual(len(ALL_NETWORK_LOCATIONS), len(graph.locations))


class NativePasswordTests(unittest.TestCase):
    """Standalone seeds leave the Forbidden Woods password to the game itself."""

    def test_native_password_adds_only_the_implied_grant(self):
        ap = active_graph(GraphProfile(include_dlc=True))
        standalone = active_graph(GraphProfile(include_dlc=True, native_password=True))
        self.assertEqual(ap.regions, standalone.regions)
        self.assertEqual(ap.entrances, standalone.entrances)
        self.assertEqual(ap.locations, standalone.locations)
        self.assertEqual((NATIVE_PASSWORD_GRANT,), standalone.implied)

    def test_the_grant_fires_from_amelia_and_from_nothing_else(self):
        graph = active_graph(GraphProfile(native_password=True))
        _reached, items = graph.closure({NATIVE_PASSWORD_GRANT.when})
        self.assertIn(NATIVE_PASSWORD_GRANT.grants, items)
        _reached, items = active_graph(GraphProfile()).closure({NATIVE_PASSWORD_GRANT.when})
        self.assertNotIn(NATIVE_PASSWORD_GRANT.grants, items)

    def test_closure_grows_monotonically_from_the_origin(self):
        graph = active_graph(GraphProfile(native_password=True))
        reached, items = graph.closure(set())
        self.assertIn(ORIGIN_REGION, reached)
        self.assertGreater(len(reached), 1)
        reachable, _items = graph.reachable(items)
        more_reachable, _more = graph.reachable(items | {"oedon_tomb_key"})
        self.assertLessEqual(reachable, more_reachable)


class ValidationTests(unittest.TestCase):
    def test_a_dangling_entrance_is_refused(self):
        graph = active_graph(GraphProfile())
        broken = ActiveGraph(
            graph.profile, graph.regions,
            graph.entrances + (Entrance("Nowhere", ORIGIN_REGION, "Not A Region"),),
            graph.locations, graph.implied,
        )
        with self.assertRaisesRegex(ValueError, "Nowhere"):
            _validate(broken)

    def test_a_location_in_an_inactive_region_is_refused(self):
        graph = active_graph(GraphProfile())
        dlc_location = next(
            location for location in ALL_NETWORK_LOCATIONS
            if location.region in DLC_REGIONS
        )
        broken = ActiveGraph(graph.profile, graph.regions, graph.entrances,
                             graph.locations + (dlc_location,), graph.implied)
        with self.assertRaisesRegex(ValueError, dlc_location.key):
            _validate(broken)


@unittest.skipIf(BloodborneWorld is None, "requires Archipelago core")
class CreateRegionsParityTests(unittest.TestCase):
    """create_regions installs the graph: same regions, edges, rules, events."""

    class _Options:
        full_item_pool = 1
        uncanny_weapons = 0
        randomize_armor = 0
        include_dlc_gear = 1
        questlines_hold_progression = 0

        def __init__(self, profile: GraphProfile):
            self.include_dlc = int(profile.include_dlc)
            self.alternate_hypogean_gaol_routes = int(profile.alternate_gaol)
            self.hemwick_access_gate = int(profile.hemwick_gate)
            self.one_time_enemy_checks = int(profile.one_time_enemy_checks)

    def _build(self, profile: GraphProfile):
        from BaseClasses import MultiWorld

        multiworld = MultiWorld(1)
        multiworld.game[1] = "Bloodborne"
        multiworld.player_name = {1: "Tester"}
        world = BloodborneWorld(multiworld, 1)
        world.options = self._Options(profile)
        multiworld.worlds = {1: world}
        world.create_regions()
        return world

    def test_every_ap_profile_matches_its_graph(self):
        from worlds.bloodborne import EVENT_ITEMS

        event_names = {item.key: item.name for item in EVENT_ITEMS}
        for profile in AP_PROFILES:
            with self.subTest(profile=profile):
                graph = active_graph(profile)
                world = self._build(profile)
                regions = world.multiworld.regions
                self.assertEqual(list(graph.regions), [region.name for region in regions])
                real = [
                    (location.name, location.parent_region.name, location.access_rule.bb_rule)
                    for region in regions for location in region.locations
                    if location.address is not None
                ]
                self.assertEqual(
                    Counter((data.name, data.region, data.rule) for data in graph.locations),
                    Counter(real),
                )
                events = [
                    (location.name, location.parent_region.name, location.access_rule.bb_rule)
                    for region in regions for location in region.locations
                    if location.address is None
                ]
                self.assertEqual(
                    Counter((event_names[data.locked_item], data.region, data.rule)
                            for data in graph.locations if data.locked_item),
                    Counter(events),
                )
                exits = [
                    (exit_.name, region.name, exit_.connected_region.name,
                     exit_.access_rule.bb_rule)
                    for region in regions for exit_ in region.exits
                ]
                self.assertEqual(
                    Counter((data.name, data.source, data.target, data.rule)
                            for data in graph.entrances),
                    Counter(exits),
                )


if __name__ == "__main__":
    unittest.main()
