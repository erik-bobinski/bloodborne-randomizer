"""Give every origin its own start: the clothes it wakes up in, and its first weapons.

As in the original game nobody wakes up armed. The messengers in the Hunter's Dream still offer
three trick weapons and two firearms to pick one of each from, but every origin gets offers of its
own. Unless the player wants otherwise, those are weapons the origin has the stats for. What is
offered or worn is an extra copy, so nothing leaves the world or the shops.

Choosing by what each class can use, and dressing each class differently, comes from
HotPocketRemix's Dark Souls Item Randomizer.
"""
from __future__ import annotations

import random
import struct
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .events import INITIALIZE, Event, Instruction, Script, read_script
from .formats import Bnd4, Dcx, Entry, add_rows, param_rows
from .shops import ARMOR, SHOP_ROW, WEAPON, item_names
from .spots import EACH_PLAYER, EVENT_ROOT, drop_event

# In the order of the game's own class numbers.
ORIGINS = ("Milquetoast", "Lone Survivor", "Troubled Childhood", "Violent Past", "Professional",
           "Military Veteran", "Noble Scion", "Cruel Fate", "Waste of Skin")
ORIGIN_ROW, FIRST_ORIGIN = 300, 2000
FIRST_SHOWN, SHOWN_FIRST = 3000, (3500, 3501)   # the figure on the character creation screen
CLOTHES, STATS = 32, 197            # four pieces; strength, skill, bloodtinge and arcane
WEAPON_ROW, NEEDS = 316, 237
M = 1_000_000
ROOM = 10                           # rows a messengers' menu shows
# First shop row -> how many are offered, and what: base game, The Old Hunters.
MENUS = {
    2000: (3, (2 * M, 4 * M, 5 * M, 5_100_000, 7 * M, 7_100_000, 8 * M, 8_100_000, 9 * M, 10 * M,
               10_100_000, 11 * M, 12 * M, 13 * M, 22 * M),
           (23 * M, 24 * M, 25 * M, 26 * M, 27 * M, 28 * M, 29 * M, 30 * M, 31 * M, 32 * M, 38 * M)),
    2010: (2, (6 * M, 6_100_000, 14 * M, 14_100_000, 14_200_000, 15 * M, 18 * M, 18_100_000),
           (33 * M, 34 * M, 35 * M, 36 * M)),
}
SHOP_GATE = 16                      # offset of the flag that makes a shop row appear
# One per row, among the Hunter's Dream's own flags that every visit resets, where neither the game nor a
# moved boss uses any. Seamless co-op leaves those to each player's game, so everyone sees the menu of
# their own origin. (It has a range for each player's own flags, but there it also refuses what the
# player's own scripts set.)
MENU_FLAGS = 12_105_500
DREAM = "m21_00_00_00.emevd.dcx"
ATTEMPTS = 1000

# Everything a player can wear, by protector id // 10000. Most outfits have all four pieces.
WHOLE = (*range(1, 9), *range(10, 16), 18, *range(21, 24), 33, 34, 35, 37, 38, 39, 40)
PARTIAL = {19: (0, 1, 3), 20: (0, 1, 3), 24: (1, 2, 3), 25: (0,), 26: (0,), 27: (0,), 28: (0, 1),
           29: (0, 1, 3), 30: (1,), 31: (1, 3), 32: (0, 1), 36: (0, 1, 3), 43: (0,)}
OLD_HUNTERS = 33                    # everything from here on belongs to the DLC


@dataclass(frozen=True)
class Offers:
    """What the messengers show: shop row -> weapon, and per origin the rows it sees."""
    rows: Mapping[int, int]
    seen: tuple[tuple[int, ...], ...]


def _fits(needs: bytes, has: bytes) -> bool:
    return all(need <= stat for need, stat in zip(needs, has))


def _draw(rng: random.Random, pool: Sequence[int], count: int, usual: set[int],
          usable: Sequence[set[int]]) -> list[list[int]]:
    """``count`` weapons per origin out of the ones it can use, from at most ROOM in all.

    What fewer origins can use comes up more often for them, or most would see the same few.
    """
    users = {weapon: sum(weapon in mine for mine in usable) for weapon in pool}
    pool = [weapon for weapon in pool if users[weapon]]
    for _attempt in range(ATTEMPTS):
        menu = rng.sample(pool, min(ROOM, len(pool)))
        drawn = []
        for mine in usable:
            fitting = [weapon for weapon in menu if weapon in mine]
            if len(fitting) < count:
                break
            offer = sorted(fitting, key=lambda w: rng.random() ** users[w] ** 0.5)[-count:]
            # The original offer again would look as if nothing had changed.
            if set(offer) == usual and len(mine.intersection(pool)) > count:
                break
            drawn.append(offer)
        else:
            return drawn
    raise ValueError("no set of starting weapons suits every origin")


def offer_weapons(gameparam: bytes, item_text: bytes, seed: str, dlc: bool, usable_only: bool
                  ) -> tuple[bytes, Offers, list[dict[str, Any]]]:
    """Return the new parameter archive, the menus, and a readable record."""
    archive = Dcx.read(gameparam)
    binder, names = Bnd4(archive.data), item_names(item_text)
    shop = param_rows(binder, archive.data, "ShopLineupParam.param", SHOP_ROW)
    weapons = param_rows(binder, archive.data, "EquipParamWeapon.param", WEAPON_ROW)
    origins = param_rows(binder, archive.data, "CharaInitParam.param", ORIGIN_ROW)
    data = bytearray(archive.data)
    # Its own generator, so the offers never change the rest of a seed.
    rng = random.Random(f"{seed}/starting-weapons-v2")
    rows: dict[int, int] = {}
    seen: list[list[int]] = [[] for _origin in ORIGINS]
    new: dict[int, bytes] = {}
    for first, (count, base, old_hunters) in MENUS.items():
        pool = base + old_hunters if dlc else base
        usual = {struct.unpack_from("<i", data, shop[first + n])[0] for n in range(count)}
        usable = []
        for number in range(len(ORIGINS)):
            at = origins[FIRST_ORIGIN + number] + STATS
            usable.append({weapon for weapon in pool if not usable_only or _fits(
                data[weapons[weapon] + NEEDS:weapons[weapon] + NEEDS + 4], data[at:at + 4])})
        drawn = _draw(rng, pool, count, usual, usable)
        placed = {weapon: first + n for n, weapon in enumerate(sorted({w for o in drawn for w in o}))}
        template = bytes(data[shop[first]:shop[first] + SHOP_ROW])
        for weapon, row in placed.items():
            line = bytearray(data[shop[row]:shop[row] + SHOP_ROW] if row in shop else template)
            struct.pack_into("<i", line, 0, weapon)
            struct.pack_into("<i", line, SHOP_GATE, MENU_FLAGS + row - FIRST_ORIGIN)
            if row in shop:
                data[shop[row]:shop[row] + SHOP_ROW] = line
            else:
                new[row] = bytes(line)
            rows[row] = weapon
        for mine, offer in zip(seen, drawn):
            mine += [placed[weapon] for weapon in offer]
    binder = Bnd4(bytes(data))
    for position, entry in enumerate(binder.entries):
        if entry.name == "shoplineupparam.param" and new:
            binder.entries[position] = Entry(entry.flags, entry.id, entry.path, memoryview(
                add_rows(bytes(entry.data), SHOP_ROW, new)))
    record = [{"kind": "Starting weapon", "location": origin, "item": names[WEAPON, rows[row]],
               "shop_row": row} for origin, mine in zip(ORIGINS, seen) for row in mine]
    return archive.pack(binder.pack()), Offers(rows, tuple(map(tuple, seen))), record


def menu_event(ident: int, offers: Offers) -> Event:
    """Show each origin its own rows, and anyone the game can't place the last origin's."""
    def show(row: int) -> Instruction:
        return Instruction(2003, 2, struct.pack("<iB3x", MENU_FLAGS + row - FIRST_ORIGIN, 1))

    last = MENU_FLAGS + len(MENUS) * ROOM - 1
    steps = [Instruction(*EACH_PLAYER, bytes(4)),
             Instruction(2003, 22, struct.pack("<iiB3x", MENU_FLAGS, last, 0))]
    steps += [Instruction(4, 11, struct.pack("<bB2x", number + 1, number))
              for number in range(len(offers.seen))]
    for number, mine in enumerate(offers.seen):
        steps.append(Instruction(1000, 1, struct.pack("<BBbx", len(mine) + 1, 0, number + 1)))
        steps += [show(row) for row in mine]
        steps.append(Instruction(1000, 4, bytes(4)))
    return Event(ident, 0, steps + [show(row) for row in offers.seen[-1]])


def open_menus(stage: Path, events: Mapping[str, Path], offers: Offers) -> None:
    """Add the event that picks the menu to the Hunter's Dream's script."""
    target = stage / EVENT_ROOT / DREAM
    archive, script = read_script((target if target.is_file() else events[DREAM]).read_bytes())
    add_menu_event(script, offers)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(archive.pack(script.pack()))


def add_menu_event(script: Script, offers: Offers) -> int:
    zero = script.event(0)
    if zero is None:
        raise ValueError("event script has no start event")
    taken = set(range(MENU_FLAGS, MENU_FLAGS + len(MENUS) * ROOM))
    if any(event.ident in taken or taken.intersection(struct.unpack_from(
            f"<{len(step.args) // 4}i", step.args)) for event in script.events
           for step in event.instructions):
        raise ValueError("the first menus' flags are in use")
    ident = drop_event(DREAM[:12], script, 1)
    script.events.append(menu_event(ident, offers))
    zero.instructions.append(Instruction(*INITIALIZE, struct.pack("<3i", 0, ident, 0)))
    return ident


def wardrobe(dlc: bool) -> list[list[int]]:
    """Every head, body, arms and legs piece."""
    pieces: list[list[int]] = [[], [], [], []]
    for family, slots in sorted({**dict.fromkeys(WHOLE, range(4)), **PARTIAL}.items()):
        for slot in slots:
            if dlc or family < OLD_HUNTERS:
                pieces[slot].append(family * 10_000 + slot * 1000)
    return pieces


def dress_origins(gameparam: bytes, item_text: bytes, seed: str, dlc: bool
                  ) -> tuple[bytes, list[dict[str, Any]]]:
    """Return the new parameter archive and a readable record of who wears what.

    Every piece is drawn on its own, and no two origins share one. The character creation screen
    reads its figure's clothes from rows of its own: one per origin, and one per gender for when it
    opens with the first origin chosen.
    """
    archive = Dcx.read(gameparam)
    data, names = bytearray(archive.data), item_names(item_text)
    origins = param_rows(Bnd4(archive.data), archive.data, "CharaInitParam.param", ORIGIN_ROW)
    rng = random.Random(f"{seed}/starting-clothes-v1")
    drawn = zip(*(rng.sample(pieces, len(ORIGINS)) for pieces in wardrobe(dlc)))
    record = []
    for number, (origin, worn) in enumerate(zip(ORIGINS, drawn)):
        shown = (FIRST_SHOWN + number, *(SHOWN_FIRST if number == 0 else ()))
        for row in (FIRST_ORIGIN + number, *shown):
            struct.pack_into("<4i", data, origins[row] + CLOTHES, *worn)
        record.append({"kind": "Starting clothes", "location": origin,
                       "item": ", ".join(names[ARMOR, piece] for piece in worn)})
    return archive.pack(bytes(data)), record
