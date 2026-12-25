"""Corrections to the reviewed boss routes, applied to their resolved instructions.

The shipped routes are compiled once from adapters that need Peliarch's private research files,
so a mistake in an adapter is corrected here instead, on the instructions it produced.

Living Failures: the adapters gave two pairs of the fight's switches one flag each. "Count the
bodies" (13505669) shares a flag with "health is below 60%" (13504869), and "send in the next
body" (13505668) with "the first meteor has been called" (13504868). Asking for a count then
looks like low health, which starts the meteor phase early and uses up requests for new bodies.
Both halves get their own flag again.

Micolash: the adapters left another boss's name on the health bar in most arenas.

Witch of Hemwick: her route was written for Amygdala's arena and carried to the others. Three
scripts kept asking whether the player is in Amygdala's arena, so elsewhere the second Witch never
came and the first, who cannot die while there may be two, could not be killed.

Health checks: "IF Character HP Value" compares the given number with the health, not the health
with the number. The adapters' own "health is Greater than 0" is therefore never true, and what
waited for it (the second Witch, and the Celestial Emissary's giant at Rom's lake) never happened.

Ebrietas' arena: the fight starts when the player hits the boss. Seven adapters keep their boss
invincible until the fight starts, and the Celestial Emissary's keeps it hidden, so there it never
did. Amygdala also hangs out of reach; she drops down when the player comes in, as in her own arena.
"""
from __future__ import annotations

import base64
import struct
from collections.abc import Iterable

from .boss_activation import ACTIVATION_POLICIES
from .native_flags import ARENA_WINDOWS, WINDOW_SIZE

Key = tuple[int, int]
SET_FLAG, SET_RANDOM, HP_RATIO = (2003, 2), (2003, 17), (4, 2)
GOTO_IF_FLAG, SKIP_IF_GROUP, END = (1003, 101), (1000, 1), (1000, 4)
HEALTH_BAR, MICOLASH_NAME = (2003, 11), 899000
IN_MAP, IN_AREA = (3, 8), (3, 2)
HP_VALUE, GREATER, LESS = (4, 14), 2, 3
INVINCIBLE, SHOWN, HIT_BY, WAIT_FOR_FLAG = (2004, 15), (2004, 5), (3, 23), (3, 0)
STARTS_WITH_A_HIT, PLAYER = "ebrietas", 10000


def _key(step: dict) -> Key:
    return step["bank"], step["id"]


def _args(step: dict) -> bytes:
    return base64.b64decode(step["arg_data"], validate=True)


def _flag(step: dict) -> int:
    """The flag a set, or a jump on an ordinary flag, names."""
    data = _args(step)
    return struct.unpack_from("<i", data, 0 if _key(step) == SET_FLAG else 4)[0]


def _with_flag(step: dict, flag: int) -> dict:
    data = bytearray(_args(step))
    struct.pack_into("<i", data, 0 if _key(step) == SET_FLAG else 4, flag)
    return {**step, "arg_data": base64.b64encode(data).decode()}


def _set_flag(flag: int, on: bool) -> dict:
    return {"bank": 2003, "id": 2, "layer": None,
            "arg_data": base64.b64encode(struct.pack("<iB3x", flag, on)).decode()}


def _numbers(events: Iterable[dict]) -> set[int]:
    found = set()
    for event in events:
        found.add(event["id"])
        for step in event["instructions"]:
            data = _args(step)
            found.update(struct.unpack_from(f"<{len(data) // 4}i", data))
    return found


def _free_flags(arena: str, used: set[int], count: int) -> list[int]:
    start = ARENA_WINDOWS[arena]
    free = [flag for flag in range(start + WINDOW_SIZE - 1, start - 1, -1) if flag not in used]
    if len(free) < count:
        raise ValueError(f"{arena} has no room for the Living Failures' own flags")
    return free[:count]


def _separate_living_failures_flags(arena: str, original: list[dict], edits: list[dict]) -> None:
    waves = [event for event in edits
             if sum(_key(step) == SET_RANDOM for step in event["instructions"]) == 3]
    if len(waves) != 1:
        raise ValueError("Living Failures route has no unique attack chooser")
    wave = waves[0]
    jumps = [index for index, step in enumerate(wave["instructions"])
             if _key(step) == GOTO_IF_FLAG and _args(step)[1:3] == b"\1\0"][-2:]
    counting, sending = (_flag(wave["instructions"][index]) for index in jumps)
    marks = [index for index, step in enumerate(wave["instructions"])
             if _key(step) == SET_FLAG and _flag(step) == sending]
    # The schedule ends every round by noting whether the shared health is below 60%.
    notes = []
    for event in edits:
        steps = event["instructions"]
        for index in range(2, len(steps) - 1):
            if (_key(steps[index]) == SET_FLAG and _flag(steps[index]) == counting
                    and _key(steps[index - 1]) == SKIP_IF_GROUP and _key(steps[index + 1]) == END
                    and _key(steps[index - 2]) == HP_RATIO):
                notes.append((event, index))
    starts = [event for event in edits if sum(
        _key(step) == (2004, 33) for step in event["instructions"]) >= 4]
    if len(jumps) != 2 or len(marks) != 1 or len(notes) != 1 or len(starts) != 1 or (
            counting == sending):
        raise ValueError("Living Failures route differs from the reviewed one")
    low_health, called = _free_flags(arena, _numbers([*original, *edits]), 2)
    for index, flag in ((jumps[0], low_health), (jumps[1], called), (marks[0], called)):
        wave["instructions"][index] = _with_flag(wave["instructions"][index], flag)
    event, index = notes[0]
    event["instructions"][index] = _with_flag(event["instructions"][index], low_health)
    # Both start off, as they do whenever the original arena loads. The first instruction of the
    # health-bar event ends it once the boss is dead, so nothing jumps over these.
    start = starts[0]
    for parameter in start["parameters"]:
        if parameter["instruction_index"] >= 1:
            parameter["instruction_index"] += 2
    start["instructions"][1:1] = [_set_flag(low_health, False), _set_flag(called, False)]


def _name_micolash(edits: list[dict]) -> None:
    bars = [(event, index) for event in edits for index, step in enumerate(event["instructions"])
            if _key(step) == HEALTH_BAR and _args(step)[0]]
    if len(bars) != 1:
        raise ValueError("Micolash's route has no unique health bar")
    event, index = bars[0]
    data = bytearray(_args(event["instructions"][index]))
    struct.pack_into("<i", data, 12, MICOLASH_NAME)
    event["instructions"][index] = {**event["instructions"][index],
                                    "arg_data": base64.b64encode(data).decode()}


def _place(arena: str) -> tuple[bytes, int]:
    """The map (area, block) and the area entity a fight in ``arena`` takes place in."""
    policy = ACTIVATION_POLICIES[arena]
    area = policy.predicate.rsplit(", ", 1)[1].rstrip(")")
    return bytes([int(policy.event_file[1:3]), int(policy.event_file[4:6])]), int(area)


def _bring_witch_checks_along(arena: str, edits: list[dict]) -> None:
    (old_map, old_area), (new_map, new_area) = _place("amygdala"), _place(arena)
    for event in edits:
        steps = event["instructions"]
        for index, step in enumerate(steps):
            data = bytearray(_args(step))
            if _key(step) == IN_MAP and data[2:4] == old_map:
                data[2:4] = new_map
            elif _key(step) == IN_AREA and struct.unpack_from("<i", data, 8)[0] == old_area:
                struct.pack_into("<i", data, 8, new_area)
            else:
                continue
            steps[index] = {**step, "arg_data": base64.b64encode(data).decode()}


def _turn_health_checks_around(edits: list[dict]) -> None:
    for event in edits:
        for index, step in enumerate(event["instructions"]):
            data = bytearray(_args(step))
            if _key(step) == HP_VALUE and data[8] == GREATER:
                data[8] = LESS
                event["instructions"][index] = {**step, "arg_data": base64.b64encode(data).decode()}


def _drop_amygdala_on_entry(edits: list[dict]) -> None:
    boss, (_map, area) = ACTIVATION_POLICIES[STARTS_WITH_A_HIT].actor, _place(STARTS_WITH_A_HIT)
    for event in edits:
        for index, step in enumerate(event["instructions"]):
            data = _args(step)
            if _key(step) == HIT_BY and struct.unpack_from("<i", data, 4)[0] == boss:
                entered = struct.pack("<bBxxii", data[0], 1, PLAYER, area)
                event["instructions"][index] = {
                    **step, "bank": IN_AREA[0], "id": IN_AREA[1],
                    "arg_data": base64.b64encode(entered).decode()}


def _let_a_hit_start_the_fight(edits: list[dict]) -> None:
    boss = ACTIVATION_POLICIES[STARTS_WITH_A_HIT].actor
    for event in edits:
        steps = event["instructions"]
        waits_for_hit = any(_key(step) == HIT_BY and struct.unpack_from("<i", _args(step), 4)[0] == boss
                            for step in steps)
        for index, step in enumerate(steps):
            if index and _key(step) == WAIT_FOR_FLAG:
                break               # from here on the event waits for something first
            data = bytearray(_args(step))
            wanted = {INVINCIBLE: 0, **({SHOWN: 1} if waits_for_hit else {})}.get(_key(step))
            if (wanted is not None and struct.unpack_from("<i", data)[0] == boss
                    and data[4] != wanted):
                data[4] = wanted
                steps[index] = {**step, "arg_data": base64.b64encode(data).decode()}


def repair_route(route: str, original: list[dict], edits: list[dict]) -> list[dict]:
    """``original`` are the arena file's events and ``edits`` the route's own (changed in place)."""
    arena, _, donor = route.partition("/")
    _turn_health_checks_around(edits)
    if arena == STARTS_WITH_A_HIT:
        if donor == "amygdala":
            _drop_amygdala_on_entry(edits)
        else:
            _let_a_hit_start_the_fight(edits)
    if donor == "living-failures":
        _separate_living_failures_flags(arena, original, edits)
    elif donor == "micolash":
        _name_micolash(edits)
    elif donor == "witch-of-hemwick":
        _bring_witch_checks_along(arena, edits)
    return edits
