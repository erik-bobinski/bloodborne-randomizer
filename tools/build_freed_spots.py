#!/usr/bin/env python3
"""List the ordinary enemy spots that ``tools/bb_enhancements/spots.py`` can free.

Development tool. It reads the original game files and the committed protection tables, and
writes ``tools/bb_enhancements/spots.json``: every spot of an ordinary enemy that the earlier
release lists leave alone, with the entity IDs its scripts use, its one-time drops, and its team
when it belongs to one that fights other enemies.

    python tools/build_freed_spots.py --game-root <CUSA03173> --inventory <enemy-inventory.tsv>
"""
from __future__ import annotations

import argparse
import collections
import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.bb_enemizer.cli import load_release_files
from tools.bb_enemizer.inventory import (
    apply_archetype_tag, classify_slot, load_slot_overrides, load_slots, load_tags,
)
from tools.bb_enhancements.formats import Bnd4, Dcx, param_rows

DATA = ROOT / "research" / "enemizer"
OUTPUT = ROOT / "tools" / "bb_enhancements" / "spots.json"
# The "scripted" list only serves builds with bosses, so its spots are listed here as well.
TRANCHES = ("contracts", "spawns", "chara", "wakeup")
# Enemies that were never in the pool because all their spots were scripted or because they
# belong to a team of their own: one version of each that behaves without a script.
NEWCOMERS = (
    "c1270:127400:127500:0", "c1270:127500:127400:0", "c1270:127800:127000:0",
    "c1271:127600:127600:0", "c2150:215000:215000:0", "c2150:215010:215010:0",
    "c4140:414000:109950:0",
)
LOT_ROW, LOT_FLAG = 148, 128
SNATCHER = "m24_00_00_00:c2020_0000"        # the way into Yahar'gul; its own rule covers it
FIGHTS_OTHERS, BRAWL = 24, "m34_"           # the Nightmare's beasts and hunters fight each other

# Families that are not ordinary enemies.
PEOPLE = frozenset("c0000 c1091 c1130 c2521 c4023 c4051 c4150 c4160 c8010 c8030 c8040 c8060 "
                   "c9010 c9011 c9020 c9030 c9040 c9050".split())
BOSSES = frozenset("c2120 c2121 c2320 c2321 c2510 c2570 c2571 c2710 c2711 c2712 c2720 c4030 "
                   "c4031 c4500 c4510 c4511 c4520 c4540 c4541 c4542 c4543 c4550 c5000 c5020 "
                   "c5070 c5071 c5072 c5080 c5100 c5120 c5130 c5400 c5510 c8050".split())
PIECES = frozenset("c2501 c2531 c2561 c3060 c4090 c5033 c8070".split())
# Great creatures that are part of the scenery: Amygdalas on the buildings, the Brain of Mensis,
# the tower's gun, the Hemwick carriage, and a hunter's stand-in.
SCENERY = frozenset("c5140 c5150 c5160 c7100 c7110 c7500".split())
# Single characters whose family is otherwise ordinary: NpcParam -> why it stays.
CHARACTERS = {
    105810: "bell maiden of The One Reborn's fight",
    111010: "Patches", 111012: "Patches", 6200: "Patches",
    209000: "Blood-starved Beast's own fight",
    210020: "Witch of Hemwick's own fight",
    250080: "Celestial Emissary's own fight", 250081: "Celestial Emissary's own fight",
    256699: "the hidden source of the Brain of Mensis' stare",
    263095: "a dying townsman in a scene", 402021: "an actor in a scene",
    405020: "a mummy, part of the scenery",
    504020: "the beggar at Forbidden Woods", 504030: "the beggar at Forbidden Woods",
    507000: "The One Reborn's own fight",
}


def ordinary(slot) -> bool:
    archetype = slot.archetype
    return (archetype.model_name.startswith("c")
            and archetype.model_name not in PEOPLE | BOSSES | PIECES | SCENERY
            and archetype.npc_param_id > 0
            and archetype.think_param_id > 1
            and archetype.npc_param_id not in CHARACTERS
            and slot.logical_key != SNATCHER)


def build(game_root: Path, inventory: Path) -> dict:
    slots = load_slots(inventory)
    overrides = load_slot_overrides(DATA / "slot_policy.json")
    release = load_release_files([str(DATA / f"release_{name}.json") for name in TRANCHES])
    tags = load_tags(DATA / "enemy_tags.json")
    carriers = json.loads((DATA / "quest_drop_carriers.json").read_text(encoding="utf-8"))["carriers"]
    raw = Dcx.read((game_root / "dvdroot_ps4/param/gameparam/gameparam.parambnd.dcx").read_bytes()).data
    binder = Bnd4(raw)
    lots = param_rows(binder, raw, "ItemLotParam.param", LOT_ROW)
    grouped = collections.defaultdict(list)
    for slot in slots:
        grouped[slot.logical_key].append(slot)
    spots = {}
    for key, copies in sorted(grouped.items()):
        policies = [apply_archetype_tag(classify_slot(slot, overrides, release),
                                        tags.get(slot.archetype.key)) for slot in copies]
        if all(policy.randomize for policy in policies) or not all(map(ordinary, copies)):
            continue
        tag = tags.get(copies[0].archetype.key)
        if tag is None or "row missing" in tag.notes:
            continue                # a leftover the game itself cannot spawn
        entities = sorted({slot.entity_id for slot in copies if slot.entity_id > 0})
        record = {"enemy": copies[0].archetype.model_name, "entities": entities}
        carrier = carriers.get(key)
        if carrier is not None:
            if not entities:
                continue            # nothing would notice its death
            offset = lots[carrier["item_lot_id"]] + LOT_FLAG
            flag = struct.unpack_from("<i", raw, offset)[0]
            if flag <= 0:
                raise ValueError(f"{key}: its drop is not a one-time drop")
            record["drops"] = [{"lot": carrier["item_lot_id"], "flag": flag}]
        if entities and key.startswith(BRAWL) and f"team={FIGHTS_OTHERS};" in tag.notes:
            record["team"] = FIGHTS_OTHERS
        spots[key] = record
    return {"format": "bb-freed-spots-v1", "newcomers": list(NEWCOMERS), "spots": spots}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game-root", type=Path, required=True)
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    document = build(args.game_root, args.inventory)
    args.output.write_text(json.dumps(document, indent=1, sort_keys=True) + "\n",
                           encoding="utf-8", newline="\n")
    counts = collections.Counter(spot["enemy"] for spot in document["spots"].values())
    print(len(document["spots"]), "spots;", dict(sorted(counts.items())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
