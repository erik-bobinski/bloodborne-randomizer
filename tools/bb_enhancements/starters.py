"""Shuffle the weapons the messengers offer on the first visit to the Hunter's Dream.

The player still picks one of three trick weapons and one of two firearms. The offers are extra
copies, so nothing leaves the world or the shops. A weapon that asks for more than a new character
has would do almost no damage, so the offered ones can be used by every origin.
"""
from __future__ import annotations

import random
import struct
from typing import Any

from .formats import Bnd4, Dcx, param_rows
from .shops import SHOP_ROW, WEAPON, WEAPON_LEVEL_STEP, WEAPON_LEVELS, item_names

WEAPON_ROW, NEEDS = 316, 237        # strength, skill, bloodtinge and arcane, one byte each
# The lowest any origin starts with.
EVERYONE_HAS = (9, 9, 5, 6)
M = 1_000_000
# Shop rows -> what they may offer: base game, The Old Hunters.
OFFERS = {
    (2000, 2001, 2002): (
        (2 * M, 4 * M, 5 * M, 5_100_000, 7 * M, 7_100_000, 8 * M, 8_100_000, 9 * M, 10 * M,
         10_100_000, 11 * M, 12 * M, 13 * M, 22 * M),
        (23 * M, 24 * M, 25 * M, 26 * M, 27 * M, 28 * M, 29 * M, 30 * M, 31 * M, 32 * M, 38 * M)),
    (2010, 2011): (
        (6 * M, 6_100_000, 14 * M, 14_100_000, 14_200_000, 15 * M, 18 * M, 18_100_000),
        (33 * M, 34 * M, 35 * M, 36 * M)),
}


def offer_random_starters(gameparam: bytes, item_text: bytes, seed: str, dlc: bool
                          ) -> tuple[bytes, list[dict[str, Any]]]:
    """Return the new parameter archive and a readable record of the offers."""
    archive = Dcx.read(gameparam)
    data, binder = bytearray(archive.data), Bnd4(archive.data)
    shop = param_rows(binder, archive.data, "ShopLineupParam.param", SHOP_ROW)
    weapons = param_rows(binder, archive.data, "EquipParamWeapon.param", WEAPON_ROW)
    names = item_names(item_text)
    rng = random.Random(f"{seed}/starting-weapons-v1")
    record = []
    for rows, (base, old_hunters) in OFFERS.items():
        usual = {struct.unpack_from("<i", data, shop[row])[0] for row in rows}
        while True:
            drawn = rng.sample(base + old_hunters if dlc else base, len(rows))
            if set(drawn) != usual:
                break
        for row, weapon in zip(rows, drawn):
            struct.pack_into("<i", data, shop[row], weapon)
            for level in range(WEAPON_LEVELS):
                offset = weapons[weapon + WEAPON_LEVEL_STEP * level] + NEEDS
                data[offset:offset + 4] = bytes(map(min, data[offset:offset + 4], EVERYONE_HAS))
            record.append({"kind": "Starting weapon", "item": names[WEAPON, weapon],
                           "shop_row": row})
    return archive.pack(bytes(data)), record
