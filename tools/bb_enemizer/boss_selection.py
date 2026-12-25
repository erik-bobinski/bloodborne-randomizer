"""Seeded assignment of a player-selected boss roster to every receiving arena.

The player picks boss *families*. With at least as many families as arenas,
each family is placed at most once. With fewer, every selected family is
placed and the rest of the arenas repeat families as evenly as possible.

A selected boss may keep its own arena's vanilla fight, which counts as one
of its appearances; other arenas are preferred while a complete assignment
exists without that. The Micolash arena only fits smaller bosses: when no
selected boss fits there it keeps its vanilla fight and is not counted.

A repeated family places the same donor package in several arenas. Native
builds give each later placement its own identifiers (repeat_placements.py);
:func:`repeat_conflicts` still finds the pairs that would clash without that,
for builds from the research bundle. This module never manufactures a missing
adapter.
"""
from __future__ import annotations

import itertools
import json
import random
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from .boss_pool import _forbidden_route_sets
from .native_flags import LOGICAL_FIRST, LOGICAL_LAST
from .release_boss_policy import release_route_allowed

# Families whose donors are read from the Chalice Dungeon (m29) files.
CHALICE_FAMILIES = (
    "abhorrent-beast", "beast-possessed-soul", "bloodletting-beast",
    "keeper-of-old-lords", "pthumerian-descendant", "pthumerian-elder",
    "undead-giant", "watchdog-of-the-old-lords",
)
MAIN_FAMILIES = (
    "amygdala", "blood-starved-beast", "celestial-emissary", "cleric-beast",
    "darkbeast-paarl", "ebrietas", "father-gascoigne", "gehrman", "lady-maria",
    "laurence", "living-failures", "ludwig", "martyr-logarius", "mergos-wet-nurse",
    "micolash", "moon-presence", "orphan-of-kos", "rom", "shadows-of-yharnam",
    "the-one-reborn", "vicar-amelia", "witch-of-hemwick",
)
SELECTABLE_FAMILIES = tuple(sorted(MAIN_FAMILIES + CHALICE_FAMILIES))
FAMILY_DONORS = {
    "bloodletting-beast": ("bloodletting-beast", "headless-bloodletting-beast"),
    "darkbeast-paarl": ("darkbeast-paarl", "loran-darkbeast"),
}
DONOR_FAMILY = {donor: family for family, donors in FAMILY_DONORS.items() for donor in donors}

# Every main-game and Old Hunters boss encounter.
RELEASE_ARENAS = (
    "amygdala", "blood-starved-beast", "celestial-emissary", "cleric-beast",
    "darkbeast-paarl", "ebrietas", "father-gascoigne", "gehrman", "lady-maria", "laurence",
    "living-failures", "ludwig", "martyr-logarius", "mergos-wet-nurse",
    "micolash", "moon-presence", "orphan-of-kos", "rom", "shadows-of-yharnam",
    "the-one-reborn", "vicar-amelia", "witch-of-hemwick",
)

# Player-facing names for every selectable family and every release arena.
BOSS_LABELS = {
    "abhorrent-beast": "Abhorrent Beast", "amygdala": "Amygdala",
    "beast-possessed-soul": "Beast-possessed Soul", "blood-starved-beast": "Blood-starved Beast",
    "bloodletting-beast": "Bloodletting Beast", "celestial-emissary": "Celestial Emissary",
    "cleric-beast": "Cleric Beast", "darkbeast-paarl": "Darkbeast Paarl", "ebrietas": "Ebrietas",
    "father-gascoigne": "Father Gascoigne", "gehrman": "Gehrman", "keeper-of-old-lords": "Keeper of the Old Lords",
    "lady-maria": "Lady Maria", "laurence": "Laurence", "living-failures": "Living Failures",
    "ludwig": "Ludwig", "martyr-logarius": "Martyr Logarius", "mergos-wet-nurse": "Mergo's Wet Nurse",
    "micolash": "Micolash", "moon-presence": "Moon Presence", "orphan-of-kos": "Orphan of Kos",
    "pthumerian-descendant": "Pthumerian Descendant", "pthumerian-elder": "Pthumerian Elder",
    "rom": "Rom", "shadows-of-yharnam": "Shadows of Yharnam", "the-one-reborn": "The One Reborn", "undead-giant": "Undead Giant",
    "vicar-amelia": "Vicar Amelia", "watchdog-of-the-old-lords": "Watchdog of the Old Lords",
    "witch-of-hemwick": "Witch of Hemwick",
}
ARENA_LABELS = BOSS_LABELS

PRESETS = {
    # Eligible main-game bosses repeat as needed to fill the release arenas.
    "main": MAIN_FAMILIES,
    # The former "Only the good bosses" roster.
    "good": (
        "father-gascoigne", "lady-maria", "orphan-of-kos", "cleric-beast",
        "pthumerian-elder", "vicar-amelia", "abhorrent-beast",
        "pthumerian-descendant", "martyr-logarius", "mergos-wet-nurse",
        "blood-starved-beast", "amygdala", "moon-presence", "darkbeast-paarl",
        "ludwig", "undead-giant", "keeper-of-old-lords", "beast-possessed-soul",
        "shadows-of-yharnam", "bloodletting-beast", "watchdog-of-the-old-lords", "gehrman",
    ),
    "all": SELECTABLE_FAMILIES,
    "chalice": CHALICE_FAMILIES,
}

# Arenas that keep their vanilla fight when no selected boss fits there.
VANILLA_FALLBACK_ARENAS = ("micolash",)
# Internal donor marker for an arena that keeps its own vanilla fight.
VANILLA = "<vanilla>"

# Event flags are global; entities and MSB events are unique within one map.
GLOBAL_FLAG_MINIMUM = 10_000_000
_ADDITIONS = ("boss_actor_additions", "boss_region_additions", "boss_generator_additions",
              "boss_sfx_additions", "boss_object_additions")


TEMPLATES_PATH = Path(__file__).with_name("native_plan_templates.json")


def uses_chalice(pool: str, bosses: Sequence[str] = ()) -> bool:
    """Whether a boss pool reads the Chalice Dungeon (m29) donor files."""
    return pool == "good" or (pool == "custom" and any(b in CHALICE_FAMILIES for b in bosses))


def selection_problem(selection: Sequence[str], seed: str = "check",
                      templates_path: Path = TEMPLATES_PATH) -> str | None:
    """A player-facing reason the selection cannot fill every arena, or None.

    Effect-bank conflicts are only known while building and are avoided then;
    this catches arenas no chosen boss fits and bosses that cannot repeat.
    """
    templates = json.loads(templates_path.read_text(encoding="utf-8"))["plans"]
    routes = [tuple(key.split("/", 1)) for key in templates]
    try:
        assign_selected_bosses(seed, routes, selection)
    except SelectionError as error:
        report = error.report
        if report.get("arenas_without_routes"):
            arenas = ", ".join(ARENA_LABELS.get(a, a) for a in report["arenas_without_routes"])
            return (f"None of the chosen bosses can fight in: {arenas}. Add a boss that fits "
                    "there.")
        limits = report.get("max_placements")
        if limits:
            capped = ", ".join(f"{BOSS_LABELS.get(b, b)} (at most {n})"
                               for b, n in sorted(limits.items(), key=lambda item: item[1])
                               if n < report["arena_count"])
            return ("The chosen bosses cannot fill every arena because some can only appear "
                    f"a few times: {capped}. Choose more bosses.")
        return f"The chosen bosses cannot fill every arena: {error}."
    return None


class SelectionError(ValueError):
    """The selection cannot fill every arena; ``report`` says why."""

    def __init__(self, message: str, report: dict):
        super().__init__(message)
        self.report = report


@dataclass(frozen=True)
class BossSelectionAssignment:
    # Arenas that keep their vanilla fight have no donor.
    arena_to_donor: dict[str, str]
    # Includes an arena keeping its own boss; not a Micolash fallback.
    arena_to_family: dict[str, str]
    selected_families: tuple[str, ...]
    self_pairs: tuple[str, ...]
    seed: str
    vanilla_arenas: tuple[str, ...] = ()

    def placements(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for family in self.arena_to_family.values():
            counts[family] = counts.get(family, 0) + 1
        return dict(sorted(counts.items()))

    def as_dict(self) -> dict:
        return {
            "format": "bb-boss-selection-assignment-v2",
            "seed": self.seed,
            "selected_families": list(self.selected_families),
            "arena_to_donor": dict(sorted(self.arena_to_donor.items())),
            "arena_to_family": dict(sorted(self.arena_to_family.items())),
            "placements": self.placements(),
            "self_pairs": list(self.self_pairs),
            "vanilla_arenas": list(self.vanilla_arenas),
        }


def family_of(donor: str) -> str:
    return DONOR_FAMILY.get(donor, donor)


def normalize_selection(selection: Iterable[str]) -> tuple[str, ...]:
    """Expand preset names, check family names, and return a sorted roster."""
    families: set[str] = set()
    for item in selection:
        name = item.strip()
        if not name:
            continue
        if name.startswith("preset:"):
            preset = name.removeprefix("preset:")
            if preset not in PRESETS:
                raise ValueError(f"unknown boss preset {preset!r}")
            families.update(PRESETS[preset])
        elif name in SELECTABLE_FAMILIES:
            families.add(name)
        else:
            raise ValueError(f"unknown boss {name!r}")
    if not families:
        raise ValueError("select at least one boss")
    return tuple(sorted(families))


def _project_identifiers(plan: Mapping) -> set[tuple]:
    """Identifiers a route adds that would clash if the route ran twice."""
    owned: set[tuple] = set()

    def integers(value) -> Iterable[int]:
        if isinstance(value, bool):
            return
        if isinstance(value, int):
            yield value
        elif isinstance(value, Mapping):
            for item in value.values():
                yield from integers(item)
        elif isinstance(value, (list, tuple)):
            for item in value:
                yield from integers(item)

    # Flags in the unstored groups 12990-12997 are never stored and read
    # false, so placements may share them (native_flags.py).
    owned.update(("flag", value) for value in integers(plan.get("boss_contract", {}).get("allocation", {}))
                 if value >= GLOBAL_FLAG_MINIMUM and not LOGICAL_FIRST <= value <= LOGICAL_LAST)
    for field in _ADDITIONS:
        for row in plan.get(field, []):
            map_name = row["destination_map"].removesuffix(".dcx").removesuffix(".msb")
            if row["destination_entity_id"] >= 0:
                owned.add(("entity", map_name, row["destination_entity_id"]))
            if "destination_event_id" in row:
                owned.add(("map-event", map_name, row["destination_event_id"]))
    return owned


def repeat_conflicts(templates: Mapping[str, Mapping]) -> set[frozenset[tuple[str, str]]]:
    """Same-donor route pairs whose project identifiers overlap.

    ``templates`` maps ``"arena/donor"`` to its native plan template.
    """
    by_donor: dict[str, list[tuple[str, set[tuple]]]] = {}
    for key, plan in templates.items():
        arena, donor = key.split("/", 1)
        by_donor.setdefault(donor, []).append((arena, _project_identifiers(plan)))
    conflicts = set()
    for donor, routes in by_donor.items():
        for (first, first_ids), (second, second_ids) in itertools.combinations(sorted(routes, key=lambda r: r[0]), 2):
            if first_ids & second_ids:
                conflicts.add(frozenset(((first, donor), (second, donor))))
    return conflicts


def plan_repeat_conflicts(pairs: Iterable[tuple[str, str, Mapping]]) -> set[frozenset[tuple[str, str]]]:
    """The same check over the pair plans of one build (arena, donor, plan)."""
    return repeat_conflicts({f"{arena}/{donor}": plan for arena, donor, plan in pairs})


def max_placements(routes: Iterable[tuple[str, str]],
                   forbidden: Iterable[frozenset[tuple[str, str]]]) -> int:
    """Most arenas one family can fill at once: one route per arena, no
    pairwise-forbidden routes together (an exact maximum independent set)."""
    nodes = sorted(set(routes))
    index = {route: position for position, route in enumerate(nodes)}
    clash = [0] * len(nodes)
    for first, second in itertools.combinations(range(len(nodes)), 2):
        if nodes[first][0] == nodes[second][0]:
            clash[first] |= 1 << second
            clash[second] |= 1 << first
    for conflict in forbidden:
        members = [index[route] for route in conflict if route in index]
        if len(members) == 2 and len(conflict) == 2:
            clash[members[0]] |= 1 << members[1]
            clash[members[1]] |= 1 << members[0]
    arena_masks: dict[str, int] = {}
    for position, (arena, _donor) in enumerate(nodes):
        arena_masks[arena] = arena_masks.get(arena, 0) | 1 << position
    best = 0

    def grow(candidates: int, size: int) -> None:
        nonlocal best
        if candidates == 0:
            best = max(best, size)
            return
        # At most one route per arena can still be added.
        if size + sum(1 for mask in arena_masks.values() if candidates & mask) <= best:
            return
        node = candidates.bit_length() - 1
        grow(candidates & ~(1 << node) & ~clash[node], size + 1)
        grow(candidates & ~(1 << node), size)

    grow((1 << len(nodes)) - 1, 0)
    return best


def quotas(families: tuple[str, ...], arena_count: int, seed: str,
           limits: Mapping[str, int]) -> dict[str, int]:
    """How many arenas each family fills: once each, or balanced repeats up
    to each family's limit. Raise when the selection cannot fill them all."""
    if len(families) >= arena_count:
        return {family: 1 for family in families}
    counts = {family: 1 for family in families}
    order = list(families)
    random.Random("bb-boss-selection-quota-v1:" + seed).shuffle(order)
    for _ in range(arena_count - len(families)):
        open_families = [family for family in order if counts[family] < limits[family]]
        if not open_families:
            raise SelectionError(
                "the selected bosses cannot fill every arena: some can only appear a few "
                "times; select more bosses",
                {"arena_count": arena_count, "selected_families": list(families),
                 "max_placements": {family: limits[family] for family in sorted(families)}})
        family = min(open_families, key=lambda item: (counts[item], order.index(item)))
        counts[family] += 1
    return counts


def assign_selected_bosses(seed: str, routes: Iterable[tuple[str, str]], selection: Iterable[str], *,
                           arenas: Iterable[str] = RELEASE_ARENAS,
                           release: bool = True,
                           forbidden_combinations: Iterable[Iterable[tuple[str, str]]] = (),
                           ) -> BossSelectionAssignment:
    """Fill every arena from the selected families, or fail with a report.

    Self pairs (an arena receiving its own boss, by route or by keeping its
    vanilla fight) are avoided whenever a complete assignment exists without
    them.
    """
    if not isinstance(seed, str) or not seed:
        raise ValueError("boss selection requires a nonempty seed")
    families = normalize_selection(selection)
    arena_list = tuple(arenas)
    if len(set(arena_list)) != len(arena_list):
        raise ValueError("boss selection arenas repeat")
    pairs = {tuple(route) for route in routes}
    if release:
        pairs = {pair for pair in pairs if release_route_allowed(*pair)}
    forbidden = _forbidden_route_sets(forbidden_combinations)
    donors_by_family: dict[str, dict[str, list[str]]] = {arena: {} for arena in arena_list}
    for arena, donor in sorted(pairs):
        family = family_of(donor)
        if arena in donors_by_family and family in families:
            donors_by_family[arena].setdefault(family, []).append(donor)
    for arena in arena_list:
        if arena in families:
            donors_by_family[arena].setdefault(arena, []).append(VANILLA)
    fallback = tuple(arena for arena in arena_list
                     if arena in VANILLA_FALLBACK_ARENAS and not donors_by_family[arena])
    for arena in fallback:
        del donors_by_family[arena]
    arena_list = tuple(arena for arena in arena_list if arena not in fallback)
    report = {
        "arena_count": len(arena_list),
        "selected_families": list(families),
        "vanilla_fallback_arenas": list(fallback),
        "arenas_without_routes": sorted(a for a, options in donors_by_family.items() if not options),
        "families_without_routes": sorted(f for f in families
                                          if not any(f in options for options in donors_by_family.values())),
    }
    if report["arenas_without_routes"] or report["families_without_routes"]:
        raise SelectionError("the selected bosses cannot reach every arena", report)
    limits = {} if len(families) >= len(arena_list) else {family: max_placements(
                  ((arena, donor) for arena, options in donors_by_family.items()
                   for donor in options.get(family, ())), forbidden)
              for family in families}
    capacity = quotas(families, len(arena_list), seed, limits)
    for allow_self in (False, True):
        result = _search(seed, arena_list, donors_by_family, capacity, forbidden,
                         allow_self=allow_self)
        if result is not None:
            return BossSelectionAssignment(
                arena_to_donor={arena: donor for arena, (_family, donor) in result.items()
                                if donor != VANILLA},
                arena_to_family={arena: family for arena, (family, _donor) in result.items()},
                selected_families=families,
                self_pairs=tuple(sorted(a for a, (family, _d) in result.items() if family == a)),
                seed=seed,
                vanilla_arenas=tuple(sorted({*fallback, *(a for a, (_f, donor) in result.items()
                                                         if donor == VANILLA)})),
            )
    report["forbidden_combination_count"] = len(forbidden)
    raise SelectionError("no assignment of the selected bosses fills every arena", report)


# Bound the backtracking; a selection that exhausts it is reported as unfillable.
SEARCH_BUDGET = 200_000


def _search(seed, arenas, donors_by_family, capacity, forbidden, *, allow_self):
    rng = random.Random("bb-boss-selection-v1:" + seed + (":self" if allow_self else ":no-self"))
    options: dict[str, list[tuple[str, str]]] = {}
    for arena in arenas:
        candidates = []
        for family in sorted(donors_by_family[arena]):
            if family == arena and not allow_self:
                continue
            donors = list(donors_by_family[arena][family])
            rng.shuffle(donors)
            candidates.extend((family, donor) for donor in donors)
        rng.shuffle(candidates)
        options[arena] = candidates
    by_route = {}
    for conflict in forbidden:
        for route in conflict:
            by_route.setdefault(route, []).append(conflict)
    used: dict[str, int] = {}
    chosen: dict[str, tuple[str, str]] = {}
    routes: set[tuple[str, str]] = set()

    def feasible(remaining: tuple[str, ...]) -> bool:
        # Arena-to-family flow with remaining capacities, ignoring pairwise
        # conflicts; with repeats every selected family must still appear.
        owners: dict[str, list[str]] = {}

        def augment(arena: str, seen: set[str]) -> bool:
            for family in dict.fromkeys(family for family, _donor in options[arena]):
                if family in seen:
                    continue
                seen.add(family)
                holders = owners.setdefault(family, [])
                if len(holders) + used.get(family, 0) < capacity[family]:
                    holders.append(arena)
                    return True
                for index, holder in enumerate(holders):
                    if augment(holder, seen):
                        holders[index] = arena
                        return True
            return False

        return all(augment(arena, set()) for arena in remaining)

    steps = 0

    def search(remaining: tuple[str, ...]) -> bool:
        nonlocal steps
        if not remaining:
            return True
        steps += 1
        if steps > SEARCH_BUDGET:
            return False
        if not feasible(remaining):
            return False
        arena = min(remaining, key=lambda item: (
            sum(used.get(family, 0) < capacity[family] for family, _d in options[item]), item))
        rest = tuple(item for item in remaining if item != arena)
        for family, donor in options[arena]:
            if used.get(family, 0) >= capacity[family]:
                continue
            route = (arena, donor)
            routes.add(route)
            if not any(conflict <= routes for conflict in by_route.get(route, ())):
                used[family] = used.get(family, 0) + 1
                chosen[arena] = (family, donor)
                if search(rest):
                    return True
                del chosen[arena]
                used[family] -= 1
            routes.discard(route)
        return False

    return dict(chosen) if search(tuple(arenas)) else None
