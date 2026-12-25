"""The active logic graph for one set of options.

Generation (`BloodborneWorld.create_regions`), standalone placement
(`tools/bb_standalone/generate.py`) and the in-game tracker all walk the same
regions, entrances and locations. Each used to filter `data.py` on its own, and
the copies had already drifted: only the standalone one knew that Amelia's
altar grants the Forbidden Woods password natively. One builder means they
cannot disagree about an edge (docs/SPEC-in-game-tracker.md, section 5.1).

No Archipelago import: the standalone generator and the AP-free test tier use
this module directly.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import lru_cache
from typing import Any, Iterable

from .data import (
    ALTERNATE_GAOL_ENTRANCE_NAMES,
    ALTERNATE_GAOL_LOCATION_KEYS,
    ALTERNATE_GAOL_REGIONS,
    DLC_ENTRANCE_NAMES,
    DLC_LOCATION_KEYS,
    DLC_REGIONS,
    HEMWICK_GATE_ENTRANCE_NAME,
    HEMWICK_GATE_ENTRANCE_RULE,
    MODEL,
    ONE_TIME_ENEMY_LOCATION_KEYS,
    QUESTLINE_LOCATION_KEYS,
    SLICE_ENTRANCES,
    SLICE_LOCATION_KEYS,
    SLICE_REGIONS,
)
from .model import Entrance, Location

ORIGIN_REGION = "Menu"
TRACKER_LOGIC_FORMAT = "bb-tracker-logic-v1"

ALL_NETWORK_LOCATIONS = tuple(
    location for location in MODEL.locations
    if location.key in SLICE_LOCATION_KEYS
)


@dataclass(frozen=True)
class GraphProfile:
    """The options that change the graph's shape, and nothing else.

    Pool options (full pool, Uncanny weapons, armor) decide what gets placed,
    not where the player can walk, so they are not here.
    """

    include_dlc: bool = False
    alternate_gaol: bool = False
    hemwick_gate: bool = False
    one_time_enemy_checks: bool = False
    # Standalone seeds leave the password native: original event 12401803
    # grants it after Amelia's altar memory. AP seeds ship it as a pool item.
    native_password: bool = False
    # False when the Cathedral Ward Snatcher may be replaced by another enemy: the
    # Gaol is then only reached through Yahar'gul itself.
    snatcher_abduction: bool = True


@dataclass(frozen=True)
class ImpliedGrant:
    """Holding `when` grants `grants`, with no item or location in between."""

    when: str
    grants: str


NATIVE_PASSWORD_GRANT = ImpliedGrant("event_amelia_defeated", "forbidden_woods_password")


@dataclass(frozen=True)
class ActiveGraph:
    profile: GraphProfile
    # SLICE_REGIONS order, then the alternate gaol regions sorted; this is the
    # order `create_regions` has always added them to the multiworld.
    regions: tuple[str, ...]
    # Authored order, with the Hemwick-gated rule already substituted.
    entrances: tuple[Entrance, ...]
    locations: tuple[Location, ...]
    implied: tuple[ImpliedGrant, ...]

    def closure(self, inventory: Iterable[str]) -> tuple[set[str], set[str]]:
        """Regions reached from the origin, and the inventory grown by every
        reachable locked event and implied grant, to a fixed point."""
        reached = {ORIGIN_REGION}
        items = set(inventory)
        changed = True
        while changed:
            changed = False
            for entrance in self.entrances:
                if (
                    entrance.source in reached
                    and entrance.target not in reached
                    and entrance.rule.allows(items)
                ):
                    reached.add(entrance.target)
                    changed = True
            for location in self.locations:
                if (
                    location.locked_item
                    and location.locked_item not in items
                    and location.region in reached
                    and location.rule.allows(items)
                ):
                    items.add(location.locked_item)
                    changed = True
            for grant in self.implied:
                if grant.when in items and grant.grants not in items:
                    items.add(grant.grants)
                    changed = True
        return reached, items

    def reachable(self, inventory: Iterable[str]) -> tuple[set[str], set[str]]:
        """Location keys reachable from `inventory`, and the grown inventory."""
        reached, items = self.closure(inventory)
        return {
            location.key
            for location in self.locations
            if location.region in reached and location.rule.allows(items)
        }, items


@lru_cache(maxsize=None)
def active_graph(profile: GraphProfile) -> ActiveGraph:
    active_regions = set(SLICE_REGIONS)
    if profile.alternate_gaol:
        active_regions |= ALTERNATE_GAOL_REGIONS
    if not profile.include_dlc:
        active_regions -= DLC_REGIONS
    regions = tuple(
        name for name in (*SLICE_REGIONS, *sorted(ALTERNATE_GAOL_REGIONS))
        if name in active_regions
    )
    entrances = []
    for entrance in SLICE_ENTRANCES:
        if entrance.name in DLC_ENTRANCE_NAMES and not profile.include_dlc:
            continue
        if entrance.name == HEMWICK_GATE_ENTRANCE_NAME and profile.hemwick_gate:
            # `data.py` authors the vanilla entrance and states the gated
            # shape separately; the option decides which one applies.
            entrance = replace(entrance, rule=HEMWICK_GATE_ENTRANCE_RULE)
        entrances.append(entrance)
    if profile.alternate_gaol:
        entrances.extend(
            entrance for entrance in MODEL.entrances
            if entrance.name in ALTERNATE_GAOL_ENTRANCE_NAMES
            and (profile.snatcher_abduction or entrance.name != "Snatcher abduction")
        )
    locations = tuple(
        location for location in ALL_NETWORK_LOCATIONS
        if profile.include_dlc or location.key not in DLC_LOCATION_KEYS
        if profile.alternate_gaol or location.key not in ALTERNATE_GAOL_LOCATION_KEYS
        if profile.one_time_enemy_checks or location.key not in ONE_TIME_ENEMY_LOCATION_KEYS
    )
    implied = (NATIVE_PASSWORD_GRANT,) if profile.native_password else ()
    graph = ActiveGraph(profile, regions, tuple(entrances), locations, implied)
    _validate(graph)
    return graph


def _validate(graph: ActiveGraph) -> None:
    # Every consumer indexes regions by these names; a dangling one used to
    # surface as a KeyError deep inside create_regions.
    known = set(graph.regions)
    for entrance in graph.entrances:
        if entrance.source not in known or entrance.target not in known:
            raise ValueError(f"entrance {entrance.name} leaves the active graph")
    for location in graph.locations:
        if location.region not in known:
            raise ValueError(f"location {location.key} is in inactive region {location.region}")


def _clauses(rule) -> list[list[str]]:
    # Sorted so the table, and every digest of it, is stable across runs.
    return sorted(sorted(clause) for clause in rule.any_of)


def tracker_logic(graph: ActiveGraph, *, standalone: bool = False) -> dict[str, Any]:
    """The `bb-tracker-logic-v1` table (docs/SPEC-in-game-tracker.md, 5.2).

    The client evaluates it to show which regions are open and which checks
    are in logic. It carries logic only, never placements: what a location
    holds is the spoiler the tracker must not show.

    `standalone` adds each location's check flag and display name, for the
    standalone tracker, which has no slot data `runtime_locations` and no
    server datapackage to read them from. AP slot data leaves them out.
    """
    # Imported here: the package imports this module while it is still loading.
    from . import ITEM_ID_BY_KEY, LOCATION_ID_BY_KEY, STARTING_TOOL_KEYS
    from .runtime_bindings import LOCATION_BINDINGS

    referenced: set[str] = set(STARTING_TOOL_KEYS)
    entrances = []
    for entrance in graph.entrances:
        referenced |= entrance.rule.referenced_items
        entrances.append({
            "from": entrance.source,
            "to": entrance.target,
            "any_of": _clauses(entrance.rule),
        })
    locations: dict[str, dict[str, Any]] = {}
    for location in graph.locations:
        referenced |= location.rule.referenced_items
        row: dict[str, Any] = {
            "key": location.key,
            "region": location.region,
            "any_of": _clauses(location.rule),
            "event": location.locked_item,
            "questline": location.key in QUESTLINE_LOCATION_KEYS,
        }
        if location.locked_item:
            referenced.add(location.locked_item)
        if standalone:
            row["event_flag"] = LOCATION_BINDINGS[location.key].event_flag
            row["name"] = location.name
        locations[str(LOCATION_ID_BY_KEY[location.key])] = row
    for grant in graph.implied:
        referenced |= {grant.when, grant.grants}
    names = {item.key: item.name for item in MODEL.items}
    unknown = sorted(referenced - set(names))
    if unknown:
        raise ValueError(f"tracker logic references unknown keys: {unknown}")
    return {
        "format": TRACKER_LOGIC_FORMAT,
        "regions": list(graph.regions),
        "entrances": entrances,
        "locations": locations,
        # Only items the logic mentions: anything else received changes nothing.
        "items": {
            str(ITEM_ID_BY_KEY[key]): key
            for key in sorted(referenced) if key in ITEM_ID_BY_KEY
        },
        "starting": sorted(STARTING_TOOL_KEYS),
        "implied": [{"when": grant.when, "grants": grant.grants} for grant in graph.implied],
        "labels": {key: names[key] for key in sorted(referenced)},
    }


def evaluate_tracker_logic(
    table: dict[str, Any], *, held: Iterable[str], checked: Iterable[str]
) -> dict[str, Any]:
    """The reference for the client's evaluation (docs/SPEC-in-game-tracker.md, 5.3).

    `held` is item keys the player has received (AP items mapped through
    `items`, or a standalone plan's items at checked locations). `checked` is
    AP location ids, as strings. Works from the serialized table alone, the
    way the Rust client does, so the shared fixture tests both against it.
    """
    locations = table["locations"]
    checked = {str(location_id) for location_id in checked}
    inventory = set(table["starting"]) | set(held)
    inventory |= {
        locations[location_id]["event"] for location_id in checked
        if location_id in locations and locations[location_id]["event"]
    }
    changed = True
    while changed:
        changed = False
        for grant in table["implied"]:
            if grant["when"] in inventory and grant["grants"] not in inventory:
                inventory.add(grant["grants"])
                changed = True

    def allows(any_of: list[list[str]]) -> bool:
        return any(set(clause) <= inventory for clause in any_of)

    reached = {ORIGIN_REGION}
    frontier = [ORIGIN_REGION]
    while frontier:
        source = frontier.pop()
        for entrance in table["entrances"]:
            if (entrance["from"] == source and entrance["to"] not in reached
                    and allows(entrance["any_of"])):
                reached.add(entrance["to"])
                frontier.append(entrance["to"])

    in_logic, quest = [], []
    for location_id, row in locations.items():
        if location_id in checked or row["region"] not in reached or not allows(row["any_of"]):
            continue
        (quest if row["questline"] else in_logic).append(location_id)

    needs: dict[str, dict[str, Any]] = {}
    for region in table["regions"]:
        if region in reached:
            continue
        best: tuple[int, list[str]] | None = None
        parent = None
        for entrance in table["entrances"]:
            if entrance["to"] != region:
                continue
            if parent is None:
                parent = entrance["from"]
            if entrance["from"] not in reached:
                continue
            for clause in entrance["any_of"]:
                missing = sorted(set(clause) - inventory)
                # Strictly fewer: ties keep the earliest entrance and clause,
                # so the label does not flicker between equal answers.
                if best is None or len(missing) < best[0]:
                    best = (len(missing), missing)
        if best is not None:
            needs[region] = {"missing": best[1],
                             "label": ", ".join(table["labels"][key] for key in best[1])}
        else:
            needs[region] = {"parent": parent}
    return {
        "reached": [region for region in table["regions"] if region in reached],
        "in_logic": sorted(in_logic, key=int),
        "quest": sorted(quest, key=int),
        "needs": needs,
    }
