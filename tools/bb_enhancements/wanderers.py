"""Give every Wandering Nightmare the enemy shuffle places something to drop.

In the original game some Wandering Nightmares drop blood stones, once, and the others nothing.
The planner never copies the ones with a one-time drop, so a shuffled one always came from the
others and was empty. Each placement now gets a drop of its own that can be collected once, like
the original ones; the enemy itself comes back like whatever stood there before.
"""
from __future__ import annotations

import random
import struct
from collections import defaultdict
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .arena_ground import MAP_ROOT, PARTS, _entries, _text
from .formats import Bnd4, Dcx, Entry, add_rows, param_rows
from .shops import CONSUMABLES, GOODS, LOT_ROW, Item

WANDERERS = {"c1180": "Wandering Nightmare, small", "c1190": "Wandering Nightmare, large"}
BLOOD_STONES = ((3000, 3), (3010, 2), (3020, 2))        # what the original ones drop, with amounts
# Pebbles and coins would be a letdown, a second lantern useless, and Blood Rocks are too rare for this.
SUPPLIES = tuple(sorted(set(CONSUMABLES) - {1230, 1410, 1412, 3030}))
STONE_SHARE = 25                                        # % of the drops that stay blood stones
NPC_ROW, NPC_LOT = 388, 44
PART_TYPE_DATA, PART_NPC = 0xB8, 0x0C
FIRST_NPC, FIRST_LOT, LOT_STEP = 6_100_000, 97_000_000, 10  # lots with adjacent ids are one lot
TEMPLATE_LOT = 11800110                                 # a one-time drop of the original game
LOT_ITEM, LOT_CATEGORY, LOT_FLAG, LOT_AMOUNT = 4, 36, 128, 139  # its second slot, and its flag
# Numbers the game never mentions, inside the groups of "already collected" flags it saves.
FREE_FLAGS = (
    (52410651, 52410799), (52400512, 52400799), (52420321, 52420539), (52300531, 52300969),
    (52200501, 52200969), (52500481, 52500909), (52600611, 52600831), (52800711, 52800959),
    (53200111, 53200499), (53400601, 53400999), (53500311, 53500499), (53600801, 53600999),
)


def _item(rng: random.Random, shuffled: bool) -> Item:
    if not shuffled or rng.randrange(100) < STONE_SHARE:
        return Item(GOODS, *rng.choice(BLOOD_STONES))
    ident = rng.choice(SUPPLIES)
    return Item(GOODS, ident, CONSUMABLES[ident][1])


def placements(enemy_plan: Mapping[str, Any]) -> dict[str, tuple[str, list[str]]]:
    """Spot -> (enemy, its parts as ``map:part``) for every Wandering Nightmare put somewhere."""
    return {swap["logical_key"]: (swap["target"]["model_name"], swap["destination_keys"])
            for swap in enemy_plan["swaps"] if swap["target"]["model_name"] in WANDERERS}


def give_drops(stage: Path, gameparam: Path, enemy_plan: Mapping[str, Any], seed: str,
               shuffled: bool) -> list[dict[str, Any]]:
    """Edit the built maps and parameters; returns a readable record of the drops."""
    chosen = placements(enemy_plan)
    if not chosen:
        return []
    flags = [flag for first, last in FREE_FLAGS for flag in range(first, last + 1)]
    if len(chosen) > len(flags):
        raise ValueError("more Wandering Nightmares than one-time drops")
    archive = Dcx.read(gameparam.read_bytes())
    binder = Bnd4(archive.data)
    npcs = param_rows(binder, archive.data, "NpcParam.param", NPC_ROW)
    lots = param_rows(binder, archive.data, "ItemLotParam.param", LOT_ROW)
    template = archive.data[lots[TEMPLATE_LOT]:lots[TEMPLATE_LOT] + LOT_ROW]
    # Its own generator, so the drops never change the rest of a seed.
    rng = random.Random(f"{seed}/wandering-nightmares-v1")
    where: dict[str, dict[str, int]] = defaultdict(dict)
    for index, (_spot, (_model, parts)) in enumerate(sorted(chosen.items())):
        for part in parts:
            map_name, name = part.split(":", 1)
            where[map_name][name] = index
    before: dict[int, int] = {}
    for map_name, parts in sorted(where.items()):
        path = stage / MAP_ROOT / f"{map_name}.msb.dcx"
        place = Dcx.read(path.read_bytes())
        data, left = bytearray(place.data), dict(parts)
        for entry in _entries(place.data, PARTS):
            index = left.pop(_text(place.data, entry + struct.unpack_from("<q", data, entry + 8)[0]), None)
            if index is None:
                continue
            offset = entry + struct.unpack_from("<q", data, entry + PART_TYPE_DATA)[0] + PART_NPC
            npc = struct.unpack_from("<i", data, offset)[0]
            if before.setdefault(index, npc) != npc or npc not in npcs:
                raise ValueError(f"{map_name} places a Wandering Nightmare with unexpected stats")
            struct.pack_into("<i", data, offset, FIRST_NPC + index)
        if left:
            raise ValueError(f"{map_name} lacks a Wandering Nightmare of its plan")
        path.write_bytes(place.pack(bytes(data)))
    new_npcs, new_lots, record = {}, {}, []
    for index, (spot, (model, _parts)) in enumerate(sorted(chosen.items())):
        lot, item = FIRST_LOT + LOT_STEP * index, _item(rng, shuffled)
        npc = bytearray(archive.data[npcs[before[index]]:npcs[before[index]] + NPC_ROW])
        struct.pack_into("<6i", npc, NPC_LOT, lot, *(-1,) * 5)
        new_npcs[FIRST_NPC + index] = bytes(npc)
        drop = bytearray(template)
        struct.pack_into("<i", drop, LOT_ITEM, item.id)
        struct.pack_into("<i", drop, LOT_CATEGORY, item.category)
        struct.pack_into("<i", drop, LOT_FLAG, flags[index])
        drop[LOT_AMOUNT] = item.amount
        new_lots[lot] = bytes(drop)
        record.append({"enemy": WANDERERS[model], "spot": spot, "item": item.id,
                       "amount": item.amount, "item_lots": [lot], "flag": flags[index]})
    grown = {"NpcParam.param": (NPC_ROW, new_npcs), "ItemLotParam.param": (LOT_ROW, new_lots)}
    for position, entry in enumerate(binder.entries):
        name = entry.path.rsplit("\\", 1)[-1]
        if name in grown:
            binder.entries[position] = Entry(entry.flags, entry.id, entry.path, memoryview(
                add_rows(bytes(entry.data), *grown.pop(name))))
    if grown:
        raise ValueError("the parameter archive lacks " + ", ".join(sorted(grown)))
    gameparam.write_bytes(archive.pack(binder.pack()))
    return record
