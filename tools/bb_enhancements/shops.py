"""Shuffle shop stock, quest gifts and ordinary pickups together on top of an item plan.

Only item, category, price and amount fields change. Every row keeps its unlock
flag and its "already collected" flag, so hunter badges and quests work as they
do in the original game. Keys, badges, workshop tools, umbilical cords and any
item the seed's own progression logic names are never moved.
"""
from __future__ import annotations

import collections
import random
import struct
from dataclasses import dataclass
from typing import Any, Mapping

from .formats import Bnd4, Dcx, fmg_text, param_rows
from .rules import Rules

WEAPON, ARMOR, GOODS, RUNE = 0, 1, 4, 8                 # item lot categories
SHOP_TO_LOT = {0: WEAPON, 1: ARMOR, 3: GOODS}
LOT_TO_SHOP = {lot: shop for shop, lot in SHOP_TO_LOT.items()}
NEW_GAME_CYCLES = 5
# Chalice Dungeon shops: first row -> name. Each has one copy per dungeon depth, 10000 rows
# apart, that sells the same things at rising prices.
CHALICE_SHOPS = {510000: "Chalice messengers", 610000: "Patches in the Chalice Dungeons"}
CHALICE_DEPTHS = 4
SHOP_ROW, LOT_ROW = 32, 148

# Ordinary consumables: goods id -> (Blood Echo price, amount when found in the world).
CONSUMABLES = {
    900: (160, 10), 1000: (180, 3), 1100: (300, 3), 1101: (600, 3), 1110: (1500, 2),
    1120: (3000, 2), 1200: (180, 5), 1201: (270, 4), 1210: (300, 6), 1220: (360, 4),
    1230: (10, 10), 1240: (100, 10), 1250: (190, 4), 1251: (290, 4), 1260: (1000, 3),
    1270: (3000, 2), 1300: (720, 3), 1320: (900, 3), 1330: (320, 5), 1400: (400, 3),
    1410: (20, 10), 1412: (2000, 1), 1500: (5000, 1), 1501: (12000, 1), 1515: (3000, 1),
    1516: (3500, 1), 1517: (4000, 1), 1518: (4500, 1), 1519: (5000, 1), 1590: (7000, 1),
    1591: (8000, 1), 1592: (12000, 1), 1593: (20000, 1), 2030: (4000, 2), 2090: (2000, 2),
    3000: (2000, 2), 3010: (10000, 2), 3020: (40000, 1), 3030: (150000, 1),
}
# Safe to sell without a stock limit.
ENDLESS = frozenset({1100, 1101, 1110, 1120, 1200, 1201, 1210, 1220, 1230, 1240, 1250, 1251,
                     1260, 1270, 1300, 1320, 1330, 1400, 1410, 1412, 2030, 2090, 3000, 3010})
BASIC_SUPPLIES = frozenset({900, 1000})
BASIC_ROWS = frozenset({100000, 100001})
# Chalice materials, multiplayer bells, and the Hunter Chief Emblem, whose sale is a
# route past the Cathedral Ward gate.
FIXED_ROWS = (frozenset({100607, 200000, 200001, 200070})
              | frozenset(range(100008, 100018)) | frozenset(range(200011, 200026)))
# Gifts a quest or a seed's route depends on, multiplayer tools, and repeatable healing blood.
FIXED_GIFTS = frozenset({10000, 10010, 10011, 10030, 10040, 10050, 14000, 17010, 23000,
                         28000, 30000, 32020, 39000})
# The Old Hunters: keys, brain fluid, oath runes, and the Firing Hammer Badge, whose
# shop stock is unlocked by this gift's own collected flag.
FIXED_DLC_GIFTS = frozenset({43000, 43010, 43020, 43021, 43030, 43040, 43120, 43130, 43221,
                             43400, 43500, 43800})
# What one-time enemies other than hunters drop, such as the Wandering Nightmares' blood
# stones. The enemy randomizer can move or replace these enemies, so nothing unique is ever
# put here; their own unique items join the pool instead.
ENEMY_DROPS = frozenset({
    11800100, 11800110, 11800120, 11800130, 11800140, 11800150, 11800200, 11800210, 11800220,
    11800300, 11800400, 11800410, 11800520, 11800700, 11800820, 11800900, 11800910, 11800920,
    11801000, 11801010, 11801030, 11801100, 11801110, 11801120, 11801130, 11801150, 11801160,
    11801180, 11801200, 11801220, 11801240, 11801260, 11801270, 11801290, 11801300, 11801310,
    11801320, 11801340, 11801350, 11801360, 11801390, 11900020, 11900040, 11900050, 11900070,
    11900090, 12702411})
DLC_ENEMY_DROPS = frozenset({3401700, 3401710, 3401720, 3501700, 3501710, 3501720, 3601000,
                             3601100, 11703510})
# Arianna's child can be replaced too, so its gift is limited in the same way.
CONSUMABLES_ONLY_GIFTS = frozenset({28040})
CORDS = frozenset({4320, 4321, 4322, 4323})
# Stands in for a quest's cord, because the seed already places all four itself.
CORD_REPLACEMENTS = (1500, 1501, 3010, 3020)
GIFTS = range(10000, 60000)
DLC_GIFTS = range(43000, 44000)
INSIGHT_VALUE = 4000                                    # echoes one insight is worth
BLOOD_STONES = frozenset({3000, 3010, 3020, 3030})

# "souls" prices, after HotPocketRemix's Dark Souls Item Randomizer: what a slot costs depends on
# how late it opens, not on what it sells, so an early shelf can hold a bargain. As pairs of
# (echoes, weight). The slots are sorted by when their badge or boss comes up in the original game.
EARLY, MIDDLE, LATE = range(3)
EARLY_GATES = frozenset({-1, 12101000, 12101004, 5901, 5910, 5912})
LATE_GATES = frozenset({12101001, 12101003, 12101007, 12101009, 5903, 5904, 6675, 6681,
                        *range(6683, 6698)})
SLOT_PRICES = {
    EARLY: ((10, 3), (50, 4), (100, 10), (200, 10), (300, 10), (500, 20), (750, 10), (1000, 15),
            (2000, 12), (5000, 5), (10000, 1)),
    MIDDLE: ((300, 1), (500, 3), (750, 5), (1000, 10), (2000, 11), (3000, 11), (5000, 20),
             (7500, 11), (10000, 11), (15000, 11), (20000, 4), (50000, 1), (1_000_000, 1)),
    LATE: ((1000, 1), (2000, 2), (4000, 5), (5000, 9), (7500, 9), (10000, 11), (15000, 11),
           (20000, 20), (30000, 11), (40000, 10), (50000, 6), (75000, 4), (1_000_000, 1)),
}
# Supplies with unlimited stock are bought by the dozen.
SUPPLY_PRICES = {
    EARLY: ((20, 15), (50, 20), (100, 35), (250, 15), (500, 10), (1000, 5)),
    MIDDLE: ((50, 10), (100, 20), (200, 30), (500, 25), (1000, 10), (2000, 5)),
    LATE: ((100, 5), (250, 15), (500, 30), (1000, 30), (2000, 15), (5000, 5)),
}
CHALICE_STAGES = (EARLY, MIDDLE, MIDDLE, LATE)          # one per depth
WEAPON_LEVELS, WEAPON_LEVEL_STEP = 11, 100
WEAPON_SELLS, GOODS_SELLS = 28, 16                      # offset of what the shops pay for one
ATTEMPTS = 25


@dataclass(frozen=True)
class Item:
    category: int
    id: int
    amount: int = 1

    @property
    def key(self) -> tuple[int, int]:
        return self.category, self.id


@dataclass(eq=False)
class Slot:
    kind: str                       # "endless", "single", "gift", "repeat", "drop", "pickup"
    where: str
    group: int = 0                  # shop rows sharing an unlock
    row: int = 0
    lots: tuple[tuple[int, int], ...] = ()


class Unsolvable(ValueError):
    pass


def _lot(data: bytes, offset: int, slot: int) -> Item:
    return Item(struct.unpack_from("<i", data, offset + 32 + 4 * slot)[0],
                struct.unpack_from("<i", data, offset + 4 * slot)[0], data[offset + 138 + slot])


def _variant_gate(gate: int) -> bool:
    """Uncanny and Lost weapons unlock from Chalice Dungeon pickups."""
    return 5100 <= gate < 5300 or 5500 <= gate < 5600


def _stage(gate: int) -> int:
    return EARLY if gate in EARLY_GATES else LATE if gate in LATE_GATES else MIDDLE


def _drawn_price(rng: random.Random, stage: int, item: Item, endless: bool) -> int | None:
    """A price for the slot, or None where the item keeps its own.

    Blood stones without a stock limit do, or upgrades would cost next to nothing.
    """
    if endless and item.category == GOODS and item.id in BLOOD_STONES:
        return None
    table = (SUPPLY_PRICES if endless and item.category == GOODS else SLOT_PRICES)[stage]
    return rng.choices([price for price, _weight in table], [weight for _price, weight in table])[0]


def _stop_resale(data: bytearray, binder: Bnd4, source: bytes,
                 cheapest: Mapping[tuple[int, int], int]) -> None:
    """Never let the shops pay more for something than its price on an endless shelf."""
    for category, name, size in _equipment_tables(binder, source):
        sells = {WEAPON: WEAPON_SELLS, GOODS: GOODS_SELLS}.get(category)
        if sells is None:
            continue
        rows = param_rows(binder, source, name, size)
        for (kind, ident), price in cheapest.items():
            if kind != category:
                continue
            levels = WEAPON_LEVELS if category == WEAPON else 1
            for row in range(ident, ident + WEAPON_LEVEL_STEP * levels, WEAPON_LEVEL_STEP):
                if row in rows and struct.unpack_from("<i", data, rows[row] + sells)[0] > price:
                    struct.pack_into("<i", data, rows[row] + sells, price)


def shuffle_shops(
    *, gameparam: bytes, original_gameparam: bytes, item_text: bytes,
    plan: Mapping[str, Any], seed: str, rules: Rules,
) -> tuple[bytes, dict[str, Any]]:
    """Return the new parameter archive and a readable record of the shuffle."""
    source = Dcx.read(gameparam)
    data = bytearray(source.data)
    original = Dcx.read(original_gameparam).data
    binder, before = Bnd4(source.data), Bnd4(original)
    lots = param_rows(binder, source.data, "ItemLotParam.param", LOT_ROW)
    shop = param_rows(binder, source.data, "ShopLineupParam.param", SHOP_ROW)
    vanilla_lots = param_rows(before, original, "ItemLotParam.param", LOT_ROW)
    known = {category: set(param_rows(binder, source.data, name, size))
             for category, name, size in _equipment_tables(binder, source.data)}
    names = item_names(item_text)

    def shop_row(row: int) -> tuple[int, ...]:
        return struct.unpack_from("<iiiiihBB", source.data, shop[row])

    slots: list[Slot] = []
    pool: list[Item] = []
    prices: dict[tuple[int, int], int] = {}
    insight_prices: dict[tuple[int, int], int] = {}
    for row in sorted(shop):
        echo, insight = 100000 <= row < 102000, 200000 <= row < 201000
        if not (echo or insight):
            continue
        ident, value, _material, _flag, gate, stock, _type, kind = shop_row(row)
        key = (SHOP_TO_LOT[kind], ident)
        (insight_prices if insight else prices).setdefault(key, value)
        if (row in FIXED_ROWS or _variant_gate(gate) or 101110 <= row < 102000
                or not (rules.shuffle_insight_shop if insight else rules.shuffle_echo_shop)
                or rules.keep_basic_supplies and row in BASIC_ROWS):
            continue
        if kind == 3 and ident not in CONSUMABLES:
            raise ValueError(f"shop row {row} sells an unexpected item {ident}")
        for cycle in range(NEW_GAME_CYCLES):
            if shop_row(row + 10000 * cycle)[0] != ident:
                raise ValueError(f"shop row {row} differs between New Game cycles")
        slots.append(Slot("single" if stock == 1 else "endless",
                          "Insight shop" if insight else "Echo shop", gate, row))
        pool.append(Item(*key, CONSUMABLES[ident][1] if kind == 3 else 1))

    rng = random.Random(f"{seed}/shops-and-quests-v2")
    covered = {target["item_lot_id"] for placement in plan["placements"]
               for target in placement["award_targets"]}
    placed = {(placement["reward"]["item_category"], placement["reward"]["item_id"])
              for placement in plan["placements"]}
    dlc = bool(plan["options"]["include_dlc"])
    repeat_items: list[Item] = []
    if rules.shuffle_quest_gifts:
        # Lots sharing a collected flag are alternatives for one gift.
        gifts: dict[tuple[Any, ...], list[tuple[int, int]]] = {}
        for lot in sorted(lots):
            drop = lot in ENEMY_DROPS or dlc and lot in DLC_ENEMY_DROPS
            if (not (drop or lot in GIFTS) or lot in covered or lot in FIXED_GIFTS | FIXED_DLC_GIFTS
                    or lot in DLC_GIFTS and not dlc):
                continue
            filled = [slot for slot in range(8) if _lot(source.data, lots[lot], slot).id > 0]
            if len(filled) != 1:
                continue
            item = _lot(source.data, lots[lot], filled[0])
            flag = struct.unpack_from("<i", source.data, lots[lot] + 128)[0]
            if item.category == GOODS and item.id in CORDS:
                if item.key not in placed:
                    continue
                spare = rng.choice(CORD_REPLACEMENTS)
                item = Item(GOODS, spare, CONSUMABLES[spare][1])
            limited = drop or lot in CONSUMABLES_ONLY_GIFTS
            gifts.setdefault((limited, flag if flag > 0 else -lot, item), []).append(
                (lot, filled[0]))
        for (limited, flag, item), targets in gifts.items():
            if limited:
                where = "Enemy drop" if targets[0][0] not in GIFTS else "Quest gift"
                slots.append(Slot("drop", where, lots=tuple(targets)))
                pool.append(item)
            elif flag < 0 and item.category != WEAPON:
                # May be handed out more than once, so only consumables trade here.
                if item.category == GOODS and item.id in CONSUMABLES:
                    slots.append(Slot("repeat", "Quest gift", lots=tuple(targets)))
                    repeat_items.append(item)
            else:
                slots.append(Slot("gift", "Quest gift", lots=tuple(targets)))
                pool.append(item)

    needed = set(plan["tracker_logic"]["items"].values())
    locations = {row["key"]: row["name"] for row in plan["tracker_logic"]["locations"].values()}
    weapons, supplies = [], []
    for placement in plan["placements"]:
        reward = placement["reward"]
        item = Item(reward["item_category"], reward["item_id"], reward["quantity"])
        ordinary = item.category == WEAPON or item.category == GOODS and item.id in CONSUMABLES
        targets = tuple((target["item_lot_id"], target["slot"] - 1)
                        for target in placement["award_targets"])
        if (placement["item_key"] in needed or not ordinary
                or any(lot not in lots or _lot(source.data, lots[lot], slot) != item
                       for lot, slot in targets)):
            continue
        slot = Slot("pickup", locations.get(placement["location_key"], placement["location_key"]),
                    lots=targets)
        (weapons if item.category == WEAPON else supplies).append((slot, item))
    armor: list[Item] = []
    if rules.return_armor:
        have = {item.key for item in pool}
        dropped = {_lot(original, vanilla_lots[target["item_lot_id"]], target["slot"] - 1).key
                   for placement in plan["placements"] for target in placement["award_targets"]
                   if target["source"]["item_category"] == ARMOR
                   and target["item_lot_id"] in vanilla_lots}
        armor = [Item(*key) for key in sorted(dropped - have - placed)
                 if key in names and key[1] in known[ARMOR]]
    rng.shuffle(supplies)
    if len(supplies) < len(armor):
        raise ValueError("this item plan has too few ordinary pickups to return the armor")
    supplies = supplies[:len(armor) + rules.extra_pickups]
    if rules.extra_pickups == 0:
        weapons = []
    slots += [slot for slot, _item in weapons + supplies]
    # Returned armor replaces that many ordinary consumables.
    pool += [item for _slot, item in weapons] + armor + [item for _slot, item in supplies[len(armor):]]

    for attempt in range(ATTEMPTS):
        try:
            assignment = _assign(slots, pool, rng, rules)
            break
        except Unsolvable:
            if attempt == ATTEMPTS - 1:
                raise ValueError(
                    "these shop rules leave too few suitable items; mix in more pickups") from None
    rng.shuffle(repeat_items)
    assignment.update(zip([slot for slot in slots if slot.kind == "repeat"], repeat_items))

    def echo_price(item: Item) -> int:
        if item.key in prices:
            return prices[item.key]
        if item.category == GOODS and item.id in CONSUMABLES:
            return CONSUMABLES[item.id][0]
        if item.category == ARMOR:
            return 8000 if item.id // 1000 % 10 == 1 else 4000
        return 10000 if item.category == WEAPON else 6000

    # Its own generator, so the prices never change the rest of a seed.
    price_rng = random.Random(f"{seed}/shelf-prices-v1")

    def price(slot: Slot, item: Item) -> int:
        insight = slot.row >= 200000
        drawn = (_drawn_price(price_rng, _stage(slot.group), item, slot.kind == "endless")
                 if rules.price_mode == "souls" else None)
        if drawn is not None:
            value = max(1, round(drawn / INSIGHT_VALUE)) if insight else drawn
        elif rules.price_mode == "slot":
            value = shop_row(slot.row)[1]
        elif insight:
            value = insight_prices.get(item.key) or max(1, round(echo_price(item) / INSIGHT_VALUE))
        else:
            value = echo_price(item)
        if rules.price_mode == "random":
            value *= rng.uniform(0.5, 2.0)
        return max(1, min(99 if insight else 9_999_999, round(value * rules.price_percent / 100)))

    record = []
    cheapest: dict[tuple[int, int], int] = {}           # what unlimited stock costs, in echoes
    for slot in slots:
        item = assignment[slot]
        if item.category in known and item.id not in known[item.category]:
            raise ValueError(f"shuffled item {item.key} does not exist")
        row = {"kind": slot.where if slot.kind != "pickup" else "Pickup",
               "item": names.get(item.key, f"Caryll Rune or Blood Gem {item.id}")}
        if slot.kind in ("endless", "single"):
            cost = price(slot, item)
            if slot.kind == "endless":
                echoes = cost * (INSIGHT_VALUE if slot.row >= 200000 else 1)
                cheapest[item.key] = min(echoes, cheapest.get(item.key, echoes))
            for cycle in range(NEW_GAME_CYCLES):
                offset = shop[slot.row + 10000 * cycle]
                struct.pack_into("<ii", data, offset, item.id, cost)
                data[offset + 23] = LOT_TO_SHOP[item.category]
            row |= {"shop_row": slot.row, "unlock_flag": slot.group, "price": cost}
        else:
            for lot, index in slot.lots:
                offset = lots[lot]
                struct.pack_into("<i", data, offset + 4 * index, item.id)
                struct.pack_into("<i", data, offset + 32 + 4 * index, item.category)
                data[offset + 138 + index] = item.amount
            row |= {"location": slot.where, "amount": item.amount,
                    "item_lots": [lot for lot, _index in slot.lots]}
        record.append(row)
    chalice = _stock_chalice_shops(data, shop, shop_row, echo_price, names, seed, rules, dlc,
                                   cheapest)
    record += chalice
    _stop_resale(data, binder, source.data, cheapest)
    counts = collections.Counter(slot.kind for slot in slots)
    return source.pack(bytes(data)), {
        "counts": {"shop_rows": counts["endless"] + counts["single"] + len(chalice),
                   "quest_gifts": counts["gift"] + counts["repeat"] + counts["drop"],
                   "pickups": counts["pickup"], "armor_returned": len(armor)},
        "placements": record}


def _stock_chalice_shops(data, shop, shop_row, echo_price, names, seed: str, rules: Rules,
                         dlc: bool, cheapest: dict[tuple[int, int], int]) -> list[dict[str, Any]]:
    """Give the Chalice Dungeon shops a random stock.

    Many players never enter these dungeons, so nothing is moved out of the main game to
    fill the shops: they sell extra copies. Root chalices, and the Uncanny and Lost weapons
    that unlock with their ordinary version, stay as they are.
    """
    if not rules.shuffle_chalice_shops:
        return []
    # Its own generator, so this choice never changes the rest of a seed.
    rng = random.Random(f"{seed}/chalice-shops-v1")
    price_rng = random.Random(f"{seed}/chalice-prices-v1")
    weapons = set()
    for row in shop:
        if 100000 <= row < (102000 if dlc else 101110):
            ident, _value, _material, _flag, gate, _stock, _type, kind = shop_row(row)
            if SHOP_TO_LOT[kind] == WEAPON and not _variant_gate(gate):
                weapons.add(ident)
    weapons = sorted(weapons)
    supplies = sorted(ENDLESS)
    record = []
    for first, where in CHALICE_SHOPS.items():
        rows = [row for row in sorted(shop) if first <= row < first + 100
                and shop_row(row)[4] == -1 and shop_row(row)[5] == -1
                and not (rules.keep_basic_supplies and shop_row(row)[0] in BASIC_SUPPLIES)]
        sold: set[tuple[int, int]] = set()
        for row in rows:
            while True:
                item = (Item(WEAPON, rng.choice(weapons))
                        if rng.randrange(100) < rules.shop_weapon_share
                        else Item(GOODS, rng.choice(supplies)))
                if item.key not in sold:
                    break
            sold.add(item.key)
            spread = rng.uniform(0.5, 2.0) if rules.price_mode == "random" else 1.0
            costs = []
            for depth in range(CHALICE_DEPTHS):
                offset = shop[row + 10000 * depth]
                drawn = (_drawn_price(price_rng, CHALICE_STAGES[depth], item, True)
                         if rules.price_mode == "souls" else None)
                value = (drawn if drawn is not None
                         else shop_row(row + 10000 * depth)[1] if rules.price_mode == "slot"
                         else echo_price(item) * spread)
                costs.append(max(1, min(9_999_999, round(value * rules.price_percent / 100))))
                struct.pack_into("<ii", data, offset, item.id, costs[-1])
                data[offset + 23] = LOT_TO_SHOP[item.category]
            cheapest[item.key] = min(*costs, cheapest.get(item.key, costs[0]))
            record.append({"kind": where, "item": names.get(item.key, str(item.id)),
                           "shop_row": row, "unlock_flag": -1, "price": costs[0]})
    return record


def _assign(slots: list[Slot], pool: list[Item], rng: random.Random, rules: Rules) -> dict[Slot, Item]:
    remaining, result = pool[:], {}
    rng.shuffle(remaining)

    def endless(item: Item) -> bool:
        return item.category == WEAPON or item.category == GOODS and item.id in ENDLESS

    def single(item: Item) -> bool:
        return item.category in (WEAPON, ARMOR) or (
            item.category == GOODS and item.id not in ENDLESS | BASIC_SUPPLIES)

    for kind, allowed in (("endless", endless), ("single", single)):
        rows = [slot for slot in slots if slot.kind == kind]
        rng.shuffle(rows)
        sold: dict[int, set] = collections.defaultdict(set)
        for slot in rows:
            choices = [index for index, item in enumerate(remaining)
                       if allowed(item) and item.key not in sold[slot.group]]
            if not choices:
                raise Unsolvable
            if kind == "endless" and rng.randrange(100) < rules.shop_weapon_share:
                choices = [index for index in choices
                           if remaining[index].category == WEAPON] or choices
            item = remaining.pop(rng.choice(choices))
            sold[slot.group].add(item.key)
            result[slot] = item
    ordinary = [index for index, item in enumerate(remaining)
                if item.category == GOODS and item.id in CONSUMABLES]
    drops = [slot for slot in slots if slot.kind == "drop"]
    if len(ordinary) < len(drops):
        raise Unsolvable
    chosen = rng.sample(ordinary, len(drops))
    result.update(zip(drops, (remaining[index] for index in chosen)))
    remaining = [item for index, item in enumerate(remaining) if index not in set(chosen)]
    rest = [slot for slot in slots if slot.kind in ("gift", "pickup")]
    if len(rest) != len(remaining):
        raise ValueError("shop shuffle lost track of its items")
    result.update(zip(rest, remaining))
    return result


def _equipment_tables(binder: Bnd4, data: bytes) -> list[tuple[int, str, int]]:
    tables = []
    for category, name in ((WEAPON, "EquipParamWeapon.param"), (ARMOR, "EquipParamProtector.param"),
                           (GOODS, "EquipParamGoods.param")):
        base = binder.offsets[name][0]
        first, second = (struct.unpack_from("<q", data, base + 72 + 24 * index)[0]
                         for index in (0, 1))
        tables.append((category, name, second - first))
    return tables


def item_names(item_text: bytes) -> dict[tuple[int, int], str]:
    archive = Dcx.read(item_text).data
    binder = Bnd4(archive)
    names = {}
    for category, table in ((WEAPON, "武器名.fmg"), (ARMOR, "防具名.fmg"), (GOODS, "アイテム名.fmg")):
        offset, size = binder.offsets[table]
        for ident, text in fmg_text(archive[offset:offset + size]).items():
            names[category, ident] = text
    return names
