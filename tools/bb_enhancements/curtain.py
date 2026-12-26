"""Keep a moved boss out of sight until its own fight starts.

A boss brings helpers and stage effects along to its new arena. At home, whatever should not be
seen yet is put away when the area loads. The adapters made the boss's scripts wait for the fight
first, and that put-away step along with them. So the Living Failures' starry sky, with its sound,
played as soon as the player arrived in the Hunter's Dream, and in the arenas whose boss only
appears when the fight begins its helpers already stood there in plain sight.

This pass puts both away when the area loads. The boss's scripts bring the effects, and most of
the helpers, back at their cue; helpers without one appear together with the boss.

A boss makes its entrance only once. Whoever dies to it and comes back finds it waiting, so from the
first meeting on nothing of its cast is put away any more. The game does the same.
"""
from __future__ import annotations

import struct
from collections import defaultdict
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from tools.bb_enemizer.boss_activation import ACTIVATION_POLICIES

from .events import Event, Instruction, Key, Script, read_script

EVENT_ROOT = "dvdroot_ps4/event"
SHOW: Key = (2004, 5)
EFFECT: Key = (2006, 1)
SKIP_IF_FLAG: Key = (1003, 1)
# Arenas where the boss is hidden until the fight starts, and the event of that first meeting. Its
# flag stays on once the boss was met. Elsewhere the boss waits in plain sight.
SURPRISES = {
    "celestial-emissary": 12421702, "cleric-beast": 12411702, "father-gascoigne": 12411802,
    "gehrman": 12101802, "ludwig": 13401801, "mergos-wet-nurse": 12601802,
    "moon-presence": 12101852, "orphan-of-kos": 13601801, "the-one-reborn": 12801802,
    "vicar-amelia": 12401802, "witch-of-hemwick": 12201802}
# Helpers that stand near their boss: the other Failures, Rom's spiders, the One Reborn's upper body
# and Bell Maidens, the Shadows' remains, and the Witch's Mad Ones. The rest is invisible, or waits
# far above or below the arena.
HELPERS = frozenset({"c4030", "c1400", "c5071", "c1050", "c2121", "c2050"})
OFFSTAGE = frozenset({"c4030_0004", "c1050_0120"})


def _switch(key: Key, entity: int, on: bool) -> Instruction:
    return Instruction(*key, struct.pack("<iB3x", entity, on))


def _shows(script: Script, event: Event) -> list[tuple[int, set[int]]]:
    """Where ``event`` makes characters appear: (line, their entity IDs)."""
    starts = [struct.unpack_from(f"<{len(step.args) // 4}i", step.args)[2:]
              for step in script.starters(event.ident)]
    found = []
    for index, step in enumerate(event.instructions):
        if step.key != SHOW or not step.args[4]:
            continue
        source = event.sources(index).get(0)
        found.append((index, {step.number(0)} if source is None else {
            values[source // 4] for values in starts if source // 4 < len(values)}))
    return found


def draw(script: Script, effects: set[int], casts: Mapping[int, set[int]],
         meetings: Mapping[int, int]) -> dict[str, int]:
    """Edit one map's script. ``casts`` is boss -> its helpers, for bosses that should start hidden,
    and ``meetings`` is boss -> the flag that is on once it was met."""
    zero = script.event(0)
    if zero is None:
        raise ValueError("event script has no start event")
    shown = {entity for event in script.events for _line, names in _shows(script, event)
             for entity in names}
    hidden: dict[int, set[int]] = {}
    for boss, helpers in casts.items():
        uncued = sorted(helpers - shown)
        entrances = 0
        for event in script.events:
            for line, names in reversed(_shows(script, event)):
                if names == {boss}:
                    entrances += 1
                    for helper in uncued:
                        # In front, so whatever skips the boss's entrance skips theirs too.
                        event.insert(line, _switch(SHOW, helper, True))
        if uncued and not entrances:
            raise ValueError(f"nothing brings boss {boss} on stage")
        # Two bosses lost the arena's own step that hides them.
        hidden[boss] = helpers | ({boss} if entrances else set())
    for boss, entities in hidden.items():
        for entity in sorted(entities, reverse=True):
            zero.insert(0, _switch(SHOW, entity, False))
        if entities:
            zero.insert(0, Instruction(*SKIP_IF_FLAG, struct.pack(
                "<BBBxi", len(entities), 1, 0, meetings[boss])))
    for entity in sorted(effects, reverse=True):
        zero.insert(0, _switch(EFFECT, entity, False))
    return {"effects": len(effects), "characters": sum(map(len, hidden.values()))}


def _file(map_name: str) -> str:
    """The event file of a map; versions of one map for another time of day share it."""
    return f"{map_name[:10]}00.emevd.dcx"


def draw_curtains(stage: Path, plan: Mapping[str, Any]) -> dict[str, dict[str, int]]:
    """Edit the built event scripts; returns file -> what was put away."""
    surprises = {ACTIVATION_POLICIES[arena].actor: event for arena, event in SURPRISES.items()}
    bosses = {(row["destination_map"], row["destination_part"]): row["destination_entity_id"]
              for row in plan.get("boss_actor_initializations", [])}
    effects: dict[str, set[int]] = defaultdict(set)
    casts: dict[str, dict[int, set[int]]] = defaultdict(lambda: defaultdict(set))
    for row in plan.get("boss_sfx_additions", []):
        if not row["start_disabled"]:
            effects[_file(row["destination_map"])].add(row["destination_entity_id"])
    for (map_name, _part), boss in bosses.items():
        if boss in surprises:
            casts[_file(map_name)][boss] = set()
    for row in plan.get("boss_actor_additions", []):
        boss = bosses.get((row["destination_map"], row["destination_anchor_part"]))
        if (boss in surprises and row["source_archetype"]["model_name"] in HELPERS
                and row["source_part"] not in OFFSTAGE):
            casts[_file(row["destination_map"])][boss].add(row["destination_entity_id"])
    report = {}
    for name in sorted({*effects, *casts}):
        path = stage / EVENT_ROOT / name
        archive, script = read_script(path.read_bytes())
        report[name] = draw(script, effects.get(name, set()), casts.get(name, {}), surprises)
        path.write_bytes(archive.pack(script.pack()))
    return report
