"""What a moved boss brings along stays out of sight until its fight, on made-up scripts."""
from __future__ import annotations

import os
import struct
import unittest
from pathlib import Path

from test_enemy_spots import script, start, step
from tools.bb_enemizer.boss_activation import ACTIVATION_POLICIES
from tools.bb_enhancements import curtain
from tools.bb_enhancements.events import Event, Parameter, Script, read_script

BOSS, CUED, UNCUED, SKY = 2100810, 980009, 980103, 980027
FIGHT, MET = 12104852, 12101852


def switch(key, entity, on):
    return step(*key, "iB3x", entity, on)


def put_away(event, on):
    """What is switched off as the area loads, with the flags ``on``."""
    gone, line = set(), 0
    while line < len(event.instructions):
        now = event.instructions[line]
        line += 1
        if now.key == curtain.SKIP_IF_FLAG:
            line += now.args[0] if (now.number(4) in on) == bool(now.args[1]) else 0
        elif now.key in (curtain.SHOW, curtain.EFFECT) and not now.args[4]:
            gone.add(now.number(0))
    return gone


def steps(event):
    return [(s.key, s.number(0), s.args[4]) for s in event.instructions
            if s.key in (curtain.SHOW, curtain.EFFECT)]


class CurtainTests(unittest.TestCase):
    def test_everything_is_put_away_first_and_comes_back_with_the_boss(self):
        built = script(
            Event(0, 0, [start(0, FIGHT, 0)]),
            Event(FIGHT, 0, [step(3, 0, "bBBxi", 0, 1, 0, 1), switch(curtain.SHOW, BOSS, 1),
                             switch(curtain.SHOW, CUED, 1)]))
        report = curtain.draw(built, {SKY}, {BOSS: {CUED, UNCUED}}, {BOSS: MET})
        again = Script(built.pack())
        self.assertEqual(put_away(again.event(0), set()), {BOSS, CUED, UNCUED, SKY})
        self.assertEqual(again.event(0).instructions[-1].key, (2000, 0))
        # The one without a cue of its own enters with the boss; the other keeps its cue.
        self.assertEqual(steps(again.event(FIGHT)), [
            (curtain.SHOW, UNCUED, 1), (curtain.SHOW, BOSS, 1), (curtain.SHOW, CUED, 1)])
        self.assertEqual(report, {"effects": 1, "characters": 3})

    def test_a_boss_that_was_met_is_there_on_the_next_try(self):
        other, theirs = 2100800, 12101802
        built = script(Event(0, 0, [start(0, FIGHT, 0)]), Event(FIGHT, 0, [
            switch(curtain.SHOW, BOSS, 1), switch(curtain.SHOW, other, 1)]))
        curtain.draw(built, {SKY}, {BOSS: {UNCUED}, other: set()}, {BOSS: MET, other: theirs})
        zero = built.event(0)
        self.assertEqual(put_away(zero, {MET}), {SKY, other})
        self.assertEqual(put_away(zero, {theirs}), {SKY, BOSS, UNCUED})
        self.assertEqual(put_away(zero, {MET, theirs}), {SKY})      # it comes back with every fight

    def test_a_skipped_entrance_skips_the_helpers_too(self):
        built = script(Event(0), Event(FIGHT, 0, [
            step(1003, 1, "BBBxi", 1, 1, 0, 5), switch(curtain.SHOW, BOSS, 1), step(1000, 4, "B3x", 0)]))
        curtain.draw(built, set(), {BOSS: {UNCUED}}, {BOSS: MET})
        self.assertEqual(built.event(FIGHT).instructions[0].args[0], 2)

    def test_a_cue_can_come_from_the_starter(self):
        built = script(Event(0, 0, [start(0, FIGHT, CUED)]), Event(
            FIGHT, 0, [switch(curtain.SHOW, 0, 1), switch(curtain.SHOW, BOSS, 1)],
            [Parameter(0, 0, 0, 4)]))
        curtain.draw(built, set(), {BOSS: {CUED}}, {BOSS: MET})
        self.assertEqual(len(built.event(FIGHT).instructions), 2)

    def test_a_helper_that_could_never_return_is_refused(self):
        with self.assertRaises(ValueError):
            curtain.draw(script(Event(0)), set(), {BOSS: {UNCUED}}, {BOSS: MET})

    def test_a_boss_without_an_entrance_is_left_alone(self):
        built = script(Event(0))
        curtain.draw(built, set(), {BOSS: set()}, {BOSS: MET})
        self.assertEqual(len(built.event(0).instructions), 0)

    def test_the_surprise_arenas_exist(self):
        self.assertLess(set(curtain.SURPRISES), set(ACTIVATION_POLICIES))
        self.assertEqual(curtain._file("m24_01_00_11"), "m24_01_00_00.emevd.dcx")


@unittest.skipUnless(os.environ.get("BB_TEST_GAME_ROOT"), "needs the original game files")
class RealMeetingTests(unittest.TestCase):
    def test_the_game_hides_these_bosses_only_until_their_first_meeting(self):
        for arena, meeting in curtain.SURPRISES.items():
            policy = ACTIVATION_POLICIES[arena]
            path = Path(os.environ["BB_TEST_GAME_ROOT"], "event", policy.event_file.removesuffix(".js"))
            event = read_script(path.read_bytes())[1].event(meeting)
            with self.subTest(arena=arena):
                self.assertLess(meeting % 10000, 4000)      # from there on, a visit resets the flag
                self.assertIn(policy.actor, {s.number(0) for s in event.instructions
                                             if s.key == curtain.SHOW and s.args[4]})
                self.assertTrue(any(s.key in ((1003, 2), (1003, 101)) and s.args[2] == 1
                                    and s.number(4) == 0 for s in event.instructions))


if __name__ == "__main__":
    unittest.main()
