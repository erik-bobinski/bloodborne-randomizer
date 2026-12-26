"""The event that shows each origin its own first weapons, on a made-up script."""
from __future__ import annotations

import struct
import unittest
from csv import DictReader
from pathlib import Path

from test_enemy_spots import script
from tools.bb_enhancements import starters
from tools.bb_enhancements.events import Event, Instruction, Script

OFFERS = starters.Offers({2000: 1, 2001: 2, 2003: 3, 2010: 4},
                         ((2000, 2010), (2001, 2010), (2000, 2001, 2003)))


def play(event: Event, origin: int | None) -> set[int]:
    """The flags left on after the event ran for a player of ``origin``."""
    on, groups, line = {starters.MENU_FLAGS + 7}, {}, 0         # one left over from another seed
    while line < len(event.instructions):
        step = event.instructions[line]
        line += 1
        if step.key == (2003, 22):
            first, last = struct.unpack_from("<2i", step.args)
            on -= set(range(first, last + 1))
        elif step.key == (4, 11):
            group, number = struct.unpack_from("<bB", step.args)
            groups[group] = number == origin
        elif step.key == (1000, 1):
            count, wanted, group = struct.unpack_from("<BBb", step.args)
            line += count if groups[group] == bool(wanted) else 0
        elif step.key == (2003, 2):
            on.add(step.number(0))
        elif step.key == (1000, 4):
            break
    return on


class MenuTests(unittest.TestCase):
    def test_each_origin_sees_only_its_own_rows(self):
        event = starters.menu_event(12104000, OFFERS)
        for origin, mine in [*enumerate(OFFERS.seen), (None, OFFERS.seen[-1])]:
            with self.subTest(origin=origin):
                self.assertEqual(play(event, origin), {
                    starters.MENU_FLAGS + row - 2000 for row in mine})

    def test_in_co_op_everyone_keeps_their_own_menu(self):
        self.assertEqual((2000, 2), starters.menu_event(12104000, OFFERS).instructions[0].key)
        flags = range(starters.MENU_FLAGS, starters.MENU_FLAGS + len(starters.MENUS) * starters.ROOM)
        self.assertTrue(set(flags) <= set(range(12_105_000, 12_106_000)))   # reset by every visit
        with self.assertRaises(ValueError):
            starters.add_menu_event(script(Event(0), Event(12104300, 0, [
                Instruction(2003, 2, struct.pack("<iB3x", starters.MENU_FLAGS + 3, 1))])), OFFERS)

    def test_the_dream_starts_it(self):
        built = script(Event(0))
        ident = starters.add_menu_event(built, OFFERS)
        again = Script(built.pack())
        self.assertEqual(struct.unpack("<3i", again.event(0).instructions[-1].args), (0, ident, 0))
        self.assertEqual(len(again.event(ident).instructions),
                         len(starters.menu_event(ident, OFFERS).instructions))

    def test_origins_that_can_use_little_still_get_a_choice(self):
        import random

        pool, usual = list(range(20)), {0, 1, 2}
        usable = [set(range(20)), {0, 1, 2, 3}, {0, 1, 2}]
        for seed in range(30):
            offers = starters._draw(random.Random(seed), pool, 3, usual, usable)
            self.assertLessEqual(len({weapon for offer in offers for weapon in offer}), starters.ROOM)
            self.assertIn(3, offers[1])                 # never just the original three again
            self.assertEqual(set(offers[2]), usual)     # unless there is nothing else


class WardrobeTests(unittest.TestCase):
    def test_it_holds_every_piece_a_player_can_own(self):
        folder = Path(__file__).resolve().parents[1] / "worlds/bloodborne"
        listed = {}
        for name in ("starting_attire_catalog.tsv", "attire_additions.tsv"):
            with (folder / name).open(encoding="utf-8") as file:
                listed |= {int(row["protector_id"]): row for row in DictReader(file, delimiter="\t")}
        del listed[292_000]                             # listed, but the game has no such piece
        pieces = starters.wardrobe(True)
        self.assertEqual({piece for slot in pieces for piece in slot}, set(listed))
        for slot, name in zip(pieces, ("head", "body", "arms", "legs")):
            self.assertEqual({listed[piece]["slot"] for piece in slot}, {name})
        base = {piece for slot in starters.wardrobe(False) for piece in slot}
        self.assertEqual(set(listed) - base, {piece for piece in listed if piece >= 330_000})
        self.assertGreaterEqual(min(map(len, starters.wardrobe(False))), len(starters.ORIGINS))


if __name__ == "__main__":
    unittest.main()
