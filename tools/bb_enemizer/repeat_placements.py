"""Give each repeated boss placement its own project identifiers.

A donor's route carries fixed allocations: the entity IDs and MSB names of the
actors, regions, objects, generators and SFX it adds, and some event IDs and
flags outside the per-arena relocation window (native_flags.py). Two
placements of one donor would share them. The first placement, by arena key,
keeps the reviewed values. Each later placement is rewritten consistently in
its plan and in its native event patch:

* shared entity and MSB-event IDs move down by 10,000 per arena slot, or by a
  further 220,000 at a time while a moved value is reserved (an original event
  operand). Reviewed allocations all lie in 980000-989999 (MSB events also in
  12990000-12997999), so the moved values stay clear of them and of each other;
* added part, region and MSB-event names get a per-arena suffix where another
  placement adds the same name to the same map;
* shared event IDs and stored flags move into a free block of the receiving
  arena's own flag window, keeping their offsets and slot room.

Flags in the unstored groups 12990-12997 read false and are never stored, so
sharing one changes nothing; they move only when they are added event IDs.
Every moved value is checked against the original event operands and against
the destination maps' entities by the caller.
"""
from __future__ import annotations

import base64
import copy
import struct
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from .native_flags import ARENA_WINDOWS, LOGICAL_FIRST, LOGICAL_LAST, WINDOW_SIZE

ENTITY_STEP = 10_000
GLOBAL_MINIMUM = 10_000_000
# Free flags kept after a moved block, so slotted events keep their room.
SLOT_ROOM = 8
_NAMED_ADDITIONS = {
    "boss_actor_additions": "destination_part",
    "boss_object_additions": "destination_part",
    "boss_region_additions": "destination_region",
    "boss_generator_additions": "destination_event",
    "boss_sfx_additions": "destination_event",
}
_ID_FIELDS = ("destination_entity_id", "destination_event_id")


@dataclass
class Remap:
    """Old to new identifiers and names for one placement."""

    ints: dict[int, int] = field(default_factory=dict)
    names: dict[tuple[str, str], str] = field(default_factory=dict)

    def __bool__(self) -> bool:
        return bool(self.ints or self.names)

    def record(self) -> dict:
        return {
            "format": "bb-repeat-placement-remap-v1",
            "identifiers": {str(old): new for old, new in sorted(self.ints.items())},
            "names": [{"map": map_name, "name": name, "renamed": new}
                      for (map_name, name), new in sorted(self.names.items())],
        }


def arena_slot(arena: str) -> int:
    """A stable 1-based slot per receiving arena."""
    return sorted(ARENA_WINDOWS).index(arena) + 1


def _bare(map_name: str) -> str:
    return map_name.removesuffix(".dcx").removesuffix(".msb")


def _integers(value) -> Iterable[int]:
    if isinstance(value, bool):
        return
    if isinstance(value, int):
        yield value
    elif isinstance(value, Mapping):
        for item in value.values():
            yield from _integers(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _integers(item)


def _unstored(value: int) -> bool:
    return LOGICAL_FIRST <= value <= LOGICAL_LAST


def added_entities(plan: Mapping) -> set[int]:
    """Entity and MSB-event IDs the plan adds (any map)."""
    return {row[name] for field_name in _NAMED_ADDITIONS for row in plan.get(field_name, [])
            for name in _ID_FIELDS if isinstance(row.get(name), int) and row[name] >= 0}


def added_names(plan: Mapping) -> set[tuple[str, str]]:
    return {(_bare(row["destination_map"]), row[name])
            for field_name, name in _NAMED_ADDITIONS.items() for row in plan.get(field_name, [])}


def allocation_flags(plan: Mapping) -> set[int]:
    allocation = plan.get("boss_contract", {}).get("allocation", {})
    return {value for value in _integers(allocation) if value >= GLOBAL_MINIMUM}


@dataclass(frozen=True)
class Placement:
    arena: str
    donor: str
    plan: Mapping
    # Event IDs the route adds to its event file, and every value it writes.
    added_events: frozenset[int]
    route_values: frozenset[int]
    # Native flags the route's own relocation occupies in its arena window.
    relocated: frozenset[int]


def _owned(placement: Placement) -> tuple[set[int], set[int]]:
    """(entity IDs, flag/event IDs) that would clash with another placement."""
    entities = added_entities(placement.plan)
    flags = {value for value in allocation_flags(placement.plan) | placement.added_events
             if value not in entities
             and (not _unstored(value) or value in placement.added_events)}
    return entities, flags


def _window_blocks(placement: Placement, values: list[int], reserved: set[int]) -> dict[int, int]:
    """Move ``values`` into free runs of the arena window above everything the
    route already uses there, keeping offsets within each run of values."""
    start = ARENA_WINDOWS[placement.arena]
    window = set(range(start, start + WINDOW_SIZE))
    occupied = (set(placement.relocated) | set(placement.route_values) | set(_integers(placement.plan))
                | reserved)
    floor = max(occupied & window, default=start - 1) + 1
    runs: list[list[int]] = []
    for value in sorted(values):
        if runs and value - runs[-1][-1] <= SLOT_ROOM:
            runs[-1].append(value)
        else:
            runs.append([value])
    moved = {}
    for run in runs:
        width = run[-1] - run[0] + 1 + SLOT_ROOM
        if floor + width > start + WINDOW_SIZE:
            raise ValueError(f"{placement.arena} flag window has no room for a repeated "
                             f"{placement.donor} placement")
        moved.update({value: floor + value - run[0] for value in run})
        floor += width
    return moved


def _entity_offset(arena: str, values: set[int], reserved: set[int]) -> int:
    for band in range(4):
        offset = ENTITY_STEP * (arena_slot(arena) + len(ARENA_WINDOWS) * band)
        if not {value - offset for value in values} & reserved:
            return offset
    raise ValueError(f"no free entity band for a repeated placement in {arena}")


def plan_remaps(placements: Iterable[Placement], reserved: Iterable[int] = ()) -> dict[str, Remap]:
    """Remaps by arena for every placement after its donor's first.

    ``reserved`` values (original event operands) are never used as moved
    entity IDs.
    """
    reserved = set(reserved)
    by_donor: dict[str, list[Placement]] = {}
    for placement in placements:
        by_donor.setdefault(placement.donor, []).append(placement)
    remaps: dict[str, Remap] = {}
    for donor, group in by_donor.items():
        if len(group) < 2:
            continue
        group.sort(key=lambda item: item.arena)
        owned = {item.arena: _owned(item) for item in group}
        names_used = set(added_names(group[0].plan))
        for placement in group[1:]:
            entities, flags = owned[placement.arena]
            others = [owned[item.arena] for item in group if item is not placement]
            shared_entities = entities & set().union(*(other[0] for other in others))
            shared_flags = flags & set().union(*(other[1] for other in others))
            remap = Remap()
            offset = _entity_offset(placement.arena, shared_entities, reserved)
            remap.ints.update({value: value - offset for value in shared_entities})
            if shared_flags:
                remap.ints.update(_window_blocks(placement, sorted(shared_flags), reserved))
            # A clashing name is renamed in every map this placement adds it
            # to, so fields without a map still name one part.
            suffix = f"_r{arena_slot(placement.arena):02d}"
            clashing = {name for map_name, name in added_names(placement.plan)
                        if (map_name, name) in names_used}
            for key in sorted(added_names(placement.plan)):
                if key[1] in clashing:
                    remap.names[key] = key[1] + suffix
            names_used |= {(map_name, remap.names.get((map_name, name), name))
                           for map_name, name in added_names(placement.plan)}
            if remap:
                remaps[placement.arena] = remap
    return remaps


def remap_plan(plan: dict, remap: Remap) -> dict:
    """Rewrite identifiers anywhere and added names per map in a pair plan.

    Names are matched as string values (never dict keys or ``source_*``
    fields) of rows whose ``destination_map`` names their map; a field without
    a map (the boss contract) uses the only map that adds the name.
    """
    names_by_value: dict[str, set[str]] = {}
    for map_name, name in remap.names:
        names_by_value.setdefault(name, set()).add(map_name)

    def rename(value: str, map_name: str | None) -> str:
        maps = names_by_value.get(value)
        if not maps:
            return value
        if map_name is None:
            renamed = {remap.names[(item, value)] for item in maps}
            if len(renamed) != 1:
                raise ValueError(f"repeated placement name {value!r} has no unique rename")
            return renamed.pop()
        return remap.names.get((map_name, value), value)

    def walk(value, map_name: str | None, key: str | None):
        if isinstance(value, bool):
            return value
        if isinstance(value, int):
            return remap.ints.get(value, value)
        if isinstance(value, str):
            if key is not None and key.startswith("source"):
                return value
            return rename(value, map_name)
        if isinstance(value, dict):
            row_map = value.get("destination_map")
            here = _bare(row_map) if isinstance(row_map, str) else map_name
            return {item_key: walk(item, here, item_key) for item_key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return type(value)(walk(item, map_name, key) for item in value)
        return value

    result = walk(copy.deepcopy(plan), None, None)
    result.setdefault("boss_contract", {})["repeat_placement_remap"] = remap.record()
    return result


def remap_arguments(arg_data: str, ints: Mapping[int, int]) -> str:
    """Rewrite aligned 32-bit operands. Event arguments are naturally aligned."""
    data = bytearray(base64.b64decode(arg_data, validate=True))
    for offset in range(0, len(data) - 3, 4):
        value = struct.unpack_from("<i", data, offset)[0]
        if value in ints:
            struct.pack_into("<i", data, offset, ints[value])
    return base64.b64encode(bytes(data)).decode()


def instruction_values(instruction: Mapping) -> set[int]:
    data = base64.b64decode(instruction["arg_data"], validate=True)
    return {struct.unpack_from("<i", data, offset)[0] for offset in range(0, len(data) - 3, 4)}


def remap_instruction(instruction: dict, ints: Mapping[int, int]) -> dict:
    result = dict(instruction)
    result["arg_data"] = remap_arguments(instruction["arg_data"], ints)
    return result


def remap_event(event: dict, ints: Mapping[int, int]) -> dict:
    result = dict(event)
    result["id"] = ints.get(event["id"], event["id"])
    result["instructions"] = [remap_instruction(ins, ints) for ins in event["instructions"]]
    return result


def remap_route_record(record: dict, ints: Mapping[int, int]) -> dict:
    """Rewrite a native route's constructor witnesses and terminal bridges.

    Instructions stay references; NativeRoutes remaps them once resolved.
    """
    result = copy.deepcopy(record)
    for operation in result["constructor_operations"]:
        if operation.get("resets"):
            operation["resets"] = [ints.get(flag, flag) for flag in operation["resets"]]
        if operation.get("identities"):
            operation["identities"] = [[kind, *(ints.get(item, item) if type(item) is int else item
                                                 for item in rest)]
                                       for kind, *rest in operation["identities"]]
    for terminal in result["terminals"]:
        terminal["bridge_event_id"] = ints.get(terminal["bridge_event_id"], terminal["bridge_event_id"])
    result["original_bullet_owners"] = [ints.get(owner, owner) for owner in result["original_bullet_owners"]]
    return result
