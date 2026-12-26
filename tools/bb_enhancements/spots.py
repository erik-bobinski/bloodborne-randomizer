"""Let other enemies take the spots whose scripts were written for one particular enemy.

Many placements come with stage directions: sleep until the player is near, crawl out of a shell,
stay invisible until a flag is set. On another enemy those would leave it asleep, frozen or unseen,
so the original planner never moved them. For every such spot that did get another enemy, this pass
takes the directions aimed at that spot out of the event scripts. What the scripts do to the world
stays: when a spot is switched on or off, where it is moved to, what its death triggers.

A placement whose one-time drop would leave with it hands the item over when its replacement dies.
"""
from __future__ import annotations

import json
import struct
from collections import defaultdict
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .events import (
    INITIALIZE, SKIP_IF_EQUAL, Event, Instruction, Key, Parameter, Script, read_script,
)
from .formats import Bnd4, Dcx, param_rows

SPOTS_FILE = Path(__file__).with_name("spots.json")
EVENT_ROOT = "dvdroot_ps4/event"
COMMON = "common.emevd.dcx"
NPC_ROW, NPC_TEAM, ORDINARY_TEAM = 388, 303, 23
NPC_NEVER_SCALED = (0, 4, 8, 280)    # variation, resistances and textures: a copy has its source's
NPC_TEXTURES = 282      # the number of a character file with textures only, 65535 for none
BEAST_PATIENT_TEXTURES = 1099
UNNAMED_TEXTURES = (100060, 205230)

# Instruction -> offset of the character it directs.
DIRECTIONS: dict[Key, int] = {
    (2003, 5): 4,       # shoot a bullet from the character
    (2003, 18): 0,      # play an animation
    (2004, 1): 0,       # thinking on or off
    (2004, 2): 0,       # team
    (2004, 8): 0,       # apply an effect
    (2004, 10): 0,      # gravity
    (2004, 11): 0,      # event target
    (2004, 12): 0,      # immortality
    (2004, 14): 0,      # turn, with an animation
    (2004, 15): 0,      # invincibility
    (2004, 17): 0,      # command for the original's own mind
    (2004, 18): 0,      # event point
    (2004, 19): 0,      # swap the mind for one of the original's
    (2004, 21): 0,      # clear an effect
    (2004, 22): 0,      # limbs
    (2004, 23): 0,
    (2004, 24): 0,
    (2004, 26): 0,      # shown parts of the model
    (2004, 27): 0,      # parts that can be hit
    (2004, 30): 0,      # health bar
    (2004, 31): 0,      # collision with the world
    (2004, 37): 0,      # leave its loot lying around; one-time drops are handed over instead
    (2004, 39): 0,      # animation on or off
    (2004, 43): 0,      # animation reset
    (2004, 53): 0,
    (2004, 55): 0,      # apply an effect
}
CHARACTER_DEAD: Key = (4, 0)
HAS_MESSAGE: Key = (4, 8)       # a signal from the character's own animation
BRING_TO: Key = (2004, 42)      # warp one character to a point on another
LOCK_ON_POINT = 220             # the point every enemy model has; without one nobody is moved
SET_TEAM: Key = (2004, 2)
AWARD_LOT: Key = (2003, 36)     # also gives it to a co-op guest, unlike (2003, 4)
END_IF_FLAG: Key = (1003, 2)
EACH_PLAYER: Key = (2000, 2)    # with 0: co-op leaves the event to each player's own game
WAIT_SECONDS: Key = (1001, 0)


def ready_to_move(gameparam: bytes, scaling: Mapping[str, Any]) -> bytes:
    """What some enemies need to stand anywhere, in their rows and the scaled copies ``scaling`` lists.

    - Boars and the beasts of the Hunter's Nightmare belong to teams of their own and would fight
      whatever they are placed next to: they join the ordinary enemies' team.
    - Two kinds of Beast Patient do not name the file their textures are in. At home others of
      their kind load it; elsewhere they were black.
    """
    newcomers = json.loads(SPOTS_FILE.read_text(encoding="utf-8"))["newcomers"]
    archive = Dcx.read(gameparam)
    data = bytearray(archive.data)
    rows = param_rows(Bnd4(archive.data), archive.data, "NpcParam.param", NPC_ROW)

    def with_copies(ours: set[int]) -> list[int]:
        found = {row: rows[row] for row in ours if row in rows}
        for change in scaling["changes"]:
            row, source = change["cloned_npc_param_id"], change["source_npc_param_id"]
            if source in ours:
                if row not in rows or any(archive.data[rows[row] + at:rows[row] + at + 4]
                                          != archive.data[rows[source] + at:rows[source] + at + 4]
                                          for at in NPC_NEVER_SCALED):
                    raise ValueError(f"NpcParam {row} is not the copy of {source} the plan says it is")
                found[row] = rows[row]
        return list(found.values())
    for offset in with_copies({int(key.split(":")[1]) for key in newcomers}):
        data[offset + NPC_TEAM] = ORDINARY_TEAM
    for offset in with_copies(set(UNNAMED_TEXTURES)):
        struct.pack_into("<H", data, offset + NPC_TEXTURES, BEAST_PATIENT_TEXTURES)
    return archive.pack(bytes(data))


def load_spots(path: Path = SPOTS_FILE) -> dict[str, dict[str, Any]]:
    document = json.loads(path.read_text(encoding="utf-8"))
    if document.get("format") != "bb-freed-spots-v1":
        raise ValueError("unsupported list of freed enemy spots")
    return document["spots"]


def map_of(logical_key: str) -> str:
    return logical_key.split(":", 1)[0]


def _drop_directions(event: Event, ours: set[int], starts: list[tuple[int, ...]]) -> int:
    """Remove what ``event`` tells our characters to do; ``starts`` are its starters' arguments."""
    changed, index = 0, 0
    while index < len(event.instructions):
        step = event.instructions[index]
        offset = DIRECTIONS.get(step.key)
        if offset is None:
            index += 1
            continue
        source = event.sources(index).get(offset)
        if source is None:
            if step.number(offset) in ours:
                event.blank(index)
                changed += 1
            index += 1
            continue
        named = {values[source // 4] for values in starts if source // 4 < len(values)}
        mine = sorted(named & ours)
        if not mine:
            index += 1
            continue
        if named <= ours:
            event.blank(index)
            changed += 1
            index += 1
            continue
        # The event also directs characters that are still the original: skip only for ours.
        for following, entity in enumerate(reversed(mine)):
            guard = Instruction(*SKIP_IF_EQUAL, struct.pack("<bb2xii", following + 1, 0, 0, entity))
            event.insert(index, guard, ((4, source, 4),))
        changed += 1
        index += len(mine) + 1
    return changed


def _death_instead_of_signal(event: Event, ours: set[int], starts: list[tuple[int, ...]]) -> None:
    """An event that brings in others on our character's signal waits for its death instead.

    The parasites that crawl out of a Silverbeast's body then come out of its replacement.
    """
    if not any(step.key == BRING_TO for step in event.instructions):
        return
    for index, step in enumerate(event.instructions):
        source = event.sources(index).get(4)
        if step.key != HAS_MESSAGE:
            continue
        named = ({values[source // 4] for values in starts} if source is not None
                 else {step.number(4)})
        if not named <= ours:
            continue
        event.instructions[index] = Instruction(
            *CHARACTER_DEAD, step.args[:8] + struct.pack("<b3x", 1), step.layer)
        for later in event.instructions[index + 1:]:
            if later.key == BRING_TO:       # the replacement may lack the original's point
                later.args = later.args[:12] + struct.pack("<i", LOCK_ON_POINT) + later.args[16:]


def free_spots(map_name: str, script: Script, common: Script,
               spots: Mapping[str, Mapping[str, Any]]) -> dict[str, int]:
    """Edit one map's script for the replaced ``spots`` (logical key -> its record)."""
    ours = {entity for spot in spots.values() for entity in spot["entities"]}
    touched = 0
    for event in script.events:
        starts = [struct.unpack_from(f"<{len(step.args) // 4}i", step.args)[2:]
                  for step in script.starters(event.ident)]
        _death_instead_of_signal(event, ours, starts)
        touched += _drop_directions(event, ours, starts)
    # A shared event cannot be edited for one map, so the start that names our character goes.
    shared = {event.ident for event in common.events}
    for event in script.events:
        for index, step in enumerate(event.instructions):
            if step.key != INITIALIZE or step.number(4) not in shared:
                continue
            values = struct.unpack_from(f"<{len(step.args) // 4}i", step.args)[2:]
            if ours & set(values):
                event.blank(index)
                touched += 1
    drops = [(spot["entities"][0], drop["lot"], drop["flag"])
             for _key, spot in sorted(spots.items()) for drop in spot.get("drops", ())]
    zero = script.event(0)
    if zero is None:
        raise ValueError("event script has no start event")
    if drops:
        ident = drop_event(map_name, script, len(drops))
        script.events.append(_drop_handler(ident))
        for slot, (entity, lot, flag) in enumerate(drops):
            zero.instructions.append(Instruction(*INITIALIZE, struct.pack(
                "<6i", slot, ident, entity, lot, flag, 0)))
    teams = [(entity, spot["team"]) for _key, spot in sorted(spots.items()) if "team" in spot
             for entity in spot["entities"]]
    for entity, team in teams:
        zero.instructions.append(Instruction(*SET_TEAM, struct.pack("<iB3x", entity, team)))
    return {"directions": touched, "drops": len(drops), "teams": len(teams)}


def drop_event(map_name: str, script: Script, slots: int) -> int:
    """A free ID, with room for ``slots`` starts, among the map's scripts that reset on loading.

    An event started in slot N also sets flag ID + N when it ends, so that whole range must be
    free of other events and of every number the scripts use.
    """
    base = int(f"1{map_name[1:3]}{map_name[5]}0000")         # m24_01_00_00 -> 12410000
    used = {event.ident for event in script.events}
    for event in script.events:
        for step in event.instructions:
            values = struct.unpack_from(f"<{len(step.args) // 4}i", step.args)
            used.update(values)
            if step.key == INITIALIZE:
                used.add(values[1] + values[0])
    for start in range(base + 6000 - slots, base + 4000, -1):
        if not used & set(range(start, start + slots)):
            return start
    raise ValueError("event script has no room for the one-time drops")


def _drop_handler(ident: int) -> Event:
    """END IF the item was already given; wait for the death; give the item. In co-op everyone gets it."""
    event = Event(ident, 0)
    event.instructions = [
        Instruction(*EACH_PLAYER, bytes(4)),
        Instruction(*END_IF_FLAG, struct.pack("<BBBxi", 0, 1, 0, 0)),
        Instruction(*CHARACTER_DEAD, struct.pack("<b3xib3x", 0, 0, 0)),
        Instruction(*CHARACTER_DEAD, struct.pack("<b3xib3x", 0, 0, 1)),
        Instruction(*WAIT_SECONDS, struct.pack("<f", 1.0)),
        Instruction(*AWARD_LOT, struct.pack("<i", 0)),
    ]
    event.parameters = [Parameter(1, 4, 8, 4), Parameter(2, 4, 0, 4), Parameter(3, 4, 0, 4),
                        Parameter(5, 0, 4, 4)]
    return event


def apply_spots(stage: Path, events: Mapping[str, Path], enemy_plan: Mapping[str, Any]
                ) -> dict[str, Any]:
    """Edit the event files of every map where a freed spot was given to another enemy."""
    spots, by_map = load_spots(), defaultdict(dict)
    for swap in enemy_plan["swaps"]:
        spot = spots.get(swap["logical_key"])
        if spot is not None:
            by_map[map_of(swap["logical_key"])][swap["logical_key"]] = spot
    _archive, common = read_script(events[COMMON].read_bytes())
    report = {}
    for map_name, chosen in sorted(by_map.items()):
        name = f"{map_name}.emevd.dcx"
        target = stage / EVENT_ROOT / name
        source = target if target.is_file() else events[name]
        archive, script = read_script(source.read_bytes())
        report[map_name] = {"spots": len(chosen), **free_spots(map_name, script, common, chosen)}
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(archive.pack(script.pack()))
    return report
