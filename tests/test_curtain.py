"""What a moved boss brings along stays out of sight until its fight, on made-up scripts."""
from __future__ import annotations

import struct
import unittest

from test_enemy_spots import script, start, step
from tools.bb_enemizer.boss_activation import ACTIVATION_POLICIES
from tools.bb_enhancements import curtain
from tools.bb_enhancements.events import Event, Parameter, Script

BOSS, CUED, UNCUED, SKY = 2100810, 980009, 980103, 980027
FIGHT = 12104852


def switch(key, entity, on):
    return step(*key, "iB3x", entity, on)


def steps(event):
    return [(s.key, s.number(0), s.args[4]) for s in event.instructions
            if s.key in (curtain.SHOW, curtain.EFFECT)]


class CurtainTests(unittest.TestCase):
    def test_everything_is_put_away_first_and_comes_back_with_the_boss(self):
        built = script(
            Event(0, 0, [start(0, FIGHT, 0)]),
            Event(FIGHT, 0, [step(3, 0, "bBBxi", 0, 1, 0, 1), switch(curtain.SHOW, BOSS, 1),
                             switch(curtain.SHOW, CUED, 1)]))
        report = curtain.draw(built, {SKY}, {BOSS: {CUED, UNCUED}})
        again = Script(built.pack())
        self.assertEqual({entity for key, entity, on in steps(again.event(0)) if not on},
                         {BOSS, CUED, UNCUED, SKY})
        self.assertEqual(again.event(0).instructions[-1].key, (2000, 0))
        # The one without a cue of its own enters with the boss; the other keeps its cue.
        self.assertEqual(steps(again.event(FIGHT)), [
            (curtain.SHOW, UNCUED, 1), (curtain.SHOW, BOSS, 1), (curtain.SHOW, CUED, 1)])
        self.assertEqual(report, {"effects": 1, "characters": 3})

    def test_a_skipped_entrance_skips_the_helpers_too(self):
        built = script(Event(0), Event(FIGHT, 0, [
            step(1003, 1, "BBBxi", 1, 1, 0, 5), switch(curtain.SHOW, BOSS, 1), step(1000, 4, "B3x", 0)]))
        curtain.draw(built, set(), {BOSS: {UNCUED}})
        self.assertEqual(built.event(FIGHT).instructions[0].args[0], 2)

    def test_a_cue_can_come_from_the_starter(self):
        built = script(Event(0, 0, [start(0, FIGHT, CUED)]), Event(
            FIGHT, 0, [switch(curtain.SHOW, 0, 1), switch(curtain.SHOW, BOSS, 1)],
            [Parameter(0, 0, 0, 4)]))
        curtain.draw(built, set(), {BOSS: {CUED}})
        self.assertEqual(len(built.event(FIGHT).instructions), 2)

    def test_a_helper_that_could_never_return_is_refused(self):
        with self.assertRaises(ValueError):
            curtain.draw(script(Event(0)), set(), {BOSS: {UNCUED}})

    def test_a_boss_without_an_entrance_is_left_alone(self):
        built = script(Event(0))
        curtain.draw(built, set(), {BOSS: set()})
        self.assertEqual(len(built.event(0).instructions), 0)

    def test_the_surprise_arenas_exist(self):
        self.assertLess(curtain.SURPRISES, set(ACTIVATION_POLICIES))
        self.assertEqual(curtain._file("m24_01_00_11"), "m24_01_00_00.emevd.dcx")


if __name__ == "__main__":
    unittest.main()
