"""Freed enemy spots, arena ground and boss route repairs, on small made-up data."""
from __future__ import annotations

import base64
import json
import os
import struct
import unittest
from pathlib import Path

from tools.bb_enemizer.boss_activation import ACTIVATION_POLICIES
from tools.bb_enemizer.route_repairs import repair_route
from tools.bb_enhancements import spots
from tools.bb_enhancements.arena_ground import LIFT, OFFSTAGE, ground, load_floors
from tools.bb_enhancements.events import Event, Instruction, Parameter, Script
from tools.bb_enhancements.formats import Bnd4, Dcx, param_rows

ROOT = Path(__file__).resolve().parents[1]


def step(bank, ident, layout="", *values):
    return Instruction(bank, ident, struct.pack("<" + layout, *values) if layout else b"")


def script(*events) -> Script:
    empty = b"EVD\0" + bytes(8)
    blank = Script.__new__(Script)
    blank.head, blank.links, blank.text, blank.events = empty, b"", b"", list(events)
    return Script(blank.pack())


def start(slot, ident, *values):
    return step(2000, 0, f"{2 + len(values)}i", slot, ident, *values)


class ScriptTests(unittest.TestCase):
    def test_rewriting_keeps_the_bytes(self):
        event = Event(12700000, 1, [step(1000, 3, "B3x", 1), step(2003, 2, "iB3x", 5, 1),
                                    step(1000, 4, "B3x", 0)], [Parameter(1, 0, 0, 4)])
        first = script(Event(0, 0, [start(0, 12700000, 5)]), event)
        self.assertEqual(Script(first.pack()).pack(), first.pack())

    def test_inserting_moves_skips_and_starter_values(self):
        event = Event(1, 0, [step(1000, 3, "B3x", 2), step(1001, 0, "f", 1), step(1001, 0, "f", 2),
                             step(2003, 2, "iB3x", 0, 1)], [Parameter(3, 0, 4, 4)])
        event.insert(2, step(1001, 0, "f", 9))
        self.assertEqual(event.instructions[0].args[0], 3)
        self.assertEqual(event.parameters[0].instruction, 4)
        # A skip that landed on this very line now lands on the guard in front of it.
        event.insert(4, step(1001, 0, "f", 9))
        self.assertEqual(event.instructions[0].args[0], 3)
        self.assertEqual(event.parameters[0].instruction, 5)


class FreedSpotTests(unittest.TestCase):
    SLEEP = 12700100

    def freed(self, starters, body, parameters, chosen, common=()):
        built = script(Event(0, 0, list(starters)), Event(self.SLEEP, 0, body, parameters))
        report = spots.free_spots("m27_00_00_00", built, script(Event(0), *common), chosen)
        return Script(built.pack()), report

    def test_directions_go_and_world_effects_stay(self):
        body = [step(2004, 1, "iB3x", 0, 0), step(2003, 18, "ii3Bx", 0, 7000, 1, 0, 0),
                step(2004, 5, "iB3x", 0, 1), step(2003, 2, "iB3x", 72700300, 1)]
        built, report = self.freed([start(0, self.SLEEP, 2700100)], body,
                                   [Parameter(n, 0, 0, 4) for n in range(3)],
                                   {"m27_00_00_00:c1": {"entities": [2700100]}})
        self.assertEqual([i.key for i in built.event(self.SLEEP).instructions],
                         [(1000, 3), (1000, 3), (2004, 5), (2003, 2)])
        self.assertEqual(report["directions"], 2)

    def test_what_crawled_out_of_the_original_comes_out_of_the_replacement(self):
        built, _report = self.freed(
            [start(0, self.SLEEP, 2700100, 2700110)],
            [step(4, 8, "b3xiiB3x", 0, 0, 100, 1), step(2004, 42, "iB3x3i", 0, 2, 0, 30, 0)],
            [Parameter(0, 4, 0, 4), Parameter(1, 0, 4, 4), Parameter(1, 8, 0, 4), Parameter(1, 16, 0, 4)],
            {"m27_00_00_00:c1": {"entities": [2700100]}})
        death, bring = built.event(self.SLEEP).instructions
        self.assertEqual((death.key, death.args[8]), ((4, 0), 1))
        # A point every enemy model has; the game moves nobody when there is none.
        self.assertEqual(struct.unpack_from("<i", bring.args, 12)[0], 220)

    def test_an_event_shared_with_an_original_enemy_still_directs_that_one(self):
        built, _report = self.freed(
            [start(0, self.SLEEP, 2700100), start(1, self.SLEEP, 2700200)],
            [step(2004, 19, "ii", 0, 5), step(2003, 2, "iB3x", 7, 1)], [Parameter(0, 0, 0, 4)],
            {"m27_00_00_00:c1": {"entities": [2700100]}})
        guard, direction, _flag = built.event(self.SLEEP).instructions
        self.assertEqual((guard.key, guard.args[0], guard.number(8)), ((1000, 5), 1, 2700100))
        self.assertEqual(direction.key, (2004, 19))
        self.assertEqual(built.event(self.SLEEP).sources(0), {4: 0})

    def test_each_replaced_enemy_skips_exactly_the_direction(self):
        everyone = [2700100, 2700101, 2700102, 2700200]
        built, _report = self.freed(
            [start(n, self.SLEEP, entity) for n, entity in enumerate(everyone)],
            [step(2004, 19, "ii", 0, 5), step(2003, 2, "iB3x", 7, 1)], [Parameter(0, 0, 0, 4)],
            {f"m27_00_00_00:c{n}": {"entities": [n]} for n in everyone[:3]})
        steps = built.event(self.SLEEP).instructions
        self.assertEqual([(i.args[0], i.number(8)) for i in steps[:3]],
                         [(3, 2700100), (2, 2700101), (1, 2700102)])
        self.assertEqual([i.key for i in steps[3:]], [(2004, 19), (2003, 2)])

    def test_a_one_time_drop_is_handed_over_at_death(self):
        built, report = self.freed(
            [start(0, self.SLEEP, 2700100)], [step(2003, 2, "iB3x", 7, 1)], [],
            {"m27_00_00_00:c1": {"entities": [2700100], "drops": [{"lot": 11, "flag": 22}]},
             "m27_00_00_00:c2": {"entities": [2700101], "drops": [{"lot": 33, "flag": 44}],
                                 "team": 24}})
        added = [i for i in built.event(0).instructions[1:] if i.key == (2000, 0)]
        self.assertEqual([[i.number(0), i.number(8), i.number(12), i.number(16)] for i in added],
                         [[0, 2700100, 11, 22], [1, 2700101, 33, 44]])
        handler = built.event(added[0].number(4))
        self.assertEqual([i.key for i in handler.instructions],
                         [(2000, 2), (1003, 2), (4, 0), (4, 0), (1001, 0), (2003, 36)])
        self.assertTrue(12704000 < handler.ident < 12706000)
        self.assertEqual((report["drops"], report["teams"]), (2, 1))

    def test_the_shipped_list_names_only_known_newcomers(self):
        document = json.loads(spots.SPOTS_FILE.read_text(encoding="utf-8"))
        tags = json.loads((ROOT / "research/enemizer/enemy_tags.json").read_text(encoding="utf-8"))
        roster = json.loads((ROOT / "tools/bb_enhancements/roster.json").read_text(encoding="utf-8"))
        self.assertGreater(len(document["spots"]), 480)
        for key in document["newcomers"]:
            self.assertIn(key, tags)
            self.assertIn(key.split(":")[0], roster["enemies"])
        self.assertNotIn("m24_00_00_00:c2020_0000", document["spots"])


@unittest.skipUnless(os.environ.get("BB_TEST_GAME_ROOT"), "needs BB_TEST_GAME_ROOT, a 1.09 dvdroot_ps4")
class RealEnemyTests(unittest.TestCase):
    def test_the_beast_patients_name_the_file_their_textures_are_in(self):
        root = Path(os.environ["BB_TEST_GAME_ROOT"])
        archive = Dcx.read((root / "param/gameparam/gameparam.parambnd.dcx").read_bytes())
        rows = param_rows(Bnd4(archive.data), archive.data, "NpcParam.param", spots.NPC_ROW)
        # 109000 stands in for the planner's scaled copy of the first one.
        before, copy = bytearray(archive.data), rows[100060]
        before[rows[109000]:rows[109000] + spots.NPC_ROW] = archive.data[copy:copy + spots.NPC_ROW]
        packed = archive.pack(bytes(before))

        def scaling(clone):
            return {"changes": [{"source_npc_param_id": 100060, "cloned_npc_param_id": clone}]}
        after = Dcx.read(spots.ready_to_move(packed, scaling(109000))).data
        with self.assertRaisesRegex(ValueError, "109010 is not the copy of 100060"):
            spots.ready_to_move(packed, scaling(109010))        # a list from before the rows were renumbered
        for row in (100060, 205230, 109000):
            self.assertEqual((65535, 1099), tuple(struct.unpack_from(
                "<H", data, rows[row] + spots.NPC_TEXTURES)[0] for data in (before, after)))
        allowed = {offset + at for offset in rows.values()
                   for at in (spots.NPC_TEXTURES, spots.NPC_TEXTURES + 1, spots.NPC_TEAM)}
        self.assertEqual(len(before), len(after))
        self.assertLessEqual({at for at in range(len(after)) if before[at] != after[at]}, allowed)

        def files(name):
            return {entry.name for entry in Bnd4(Dcx.read((root / "chr" / name).read_bytes()).data).entries}
        self.assertNotIn("c1090.tpf", files("c1090.chrbnd.dcx"))
        self.assertIn("c1099.tpf", files("c1099.chrbnd.dcx"))


class ArenaGroundTests(unittest.TestCase):
    FLOOR = [(x * 2.0, 10.0, z * 2.0) for x in range(-5, 6) for z in range(-5, 6)]
    BOSS = (0.0, 10.1, 0.0)

    def test_buried_helpers_are_lifted_and_far_ones_brought_inside(self):
        self.assertEqual(ground((4.0, 9.0, 4.0), self.BOSS, self.FLOOR, []),
                         (4.0, 10.0 + LIFT, 4.0))
        taken = []
        first = ground((40.0, 10.0, 0.0), self.BOSS, self.FLOOR, taken)
        second = ground((40.0, 10.0, 0.0), self.BOSS, self.FLOOR, taken)
        self.assertEqual(first, (10.0, 10.0 + LIFT, 0.0))
        self.assertNotEqual(first, second)
        self.assertLessEqual(max(map(abs, second)), 10.0 + LIFT)

    def test_hidden_helpers_and_parts_of_the_boss_stay(self):
        self.assertIsNone(ground((0, 10.1 - OFFSTAGE - 1, 0), self.BOSS, self.FLOOR, []))
        self.assertIsNone(ground((0, 9.9, 0), self.BOSS, self.FLOOR, []))
        self.assertIsNone(ground((4.0, 10.1, 4.0), self.BOSS, self.FLOOR, []))

    def test_every_arena_has_floor_under_its_boss(self):
        arenas = load_floors()
        self.assertEqual(set(arenas), set(ACTIVATION_POLICIES))
        for name, arena in arenas.items():
            with self.subTest(arena=name):
                near = min(arena["floor"], key=lambda p: (p[0] - arena["boss"][0]) ** 2
                           + (p[2] - arena["boss"][2]) ** 2)
                self.assertGreater(len(arena["floor"]), 100)
                self.assertLess(abs(near[1] - arena["boss"][1]), 4)


class LivingFailuresRepairTests(unittest.TestCase):
    @staticmethod
    def native(ident, *steps):
        return {"id": ident, "parameters": [], "instructions": [
            {"bank": s.bank, "id": s.ident, "layer": None,
             "arg_data": base64.b64encode(s.args).decode()} for s in steps]}

    def test_merged_switches_are_separated(self):
        counting, sending = 12804070, 12804069
        jump = lambda label, flag: step(1003, 101, "BBBxi", label, 1, 0, flag)
        mark = lambda flag, on=1: step(2003, 2, "iB3x", flag, on)
        pick = step(2003, 17, "iiB3x", 1, 2, 1)
        wave = self.native(12804033, jump(0, counting), pick, jump(1, sending), pick,
                           mark(sending), pick)
        rounds = self.native(12804042, mark(counting), step(4, 2, "biBxxf", 1, 5, 3, .6),
                             step(1000, 1, "BBbx", 1, 0, 1), mark(counting), step(1000, 4, "B3x", 1))
        begin = self.native(12804802, step(1003, 2, "BBBxi", 0, 1, 0, 1),
                            *[step(2004, 33, "ii", n, 9) for n in range(4)])
        repair_route("the-one-reborn/living-failures", [], [wave, rounds, begin])
        value = lambda event, index, at: struct.unpack_from("<i", base64.b64decode(
            event["instructions"][index]["arg_data"]), at)[0]
        low, called = value(wave, 0, 4), value(wave, 2, 4)
        self.assertEqual(len({low, called, counting, sending}), 4)
        self.assertEqual(value(wave, 4, 0), called)
        self.assertEqual((value(rounds, 0, 0), value(rounds, 3, 0)), (counting, low))
        self.assertEqual({value(begin, 1, 0), value(begin, 2, 0)}, {low, called})

    def test_micolash_keeps_his_name(self):
        event = self.native(13304802, step(2003, 11, "Bxxxihxxi", 1, 3300800, 0, 512000),
                            step(2003, 11, "Bxxxihxxi", 0, 3300800, 0, 512000))
        repair_route("amygdala/micolash", [], [event])
        shown = [struct.unpack("<Bxxxihxxi", base64.b64decode(one["arg_data"]))
                 for one in event["instructions"]]
        self.assertEqual(shown, [(1, 3300800, 0, 899000), (0, 3300800, 0, 512000)])

    def test_the_witch_checks_the_arena_she_is_in(self):
        inside = lambda area, block, region: (
            step(3, 8, "bBBB", 1, 1, area, block), step(3, 2, "bBxxii", 1, 1, 10000, region))
        event = self.native(12424225, *inside(33, 0, 3302802), *inside(24, 2, 2422812))
        repair_route("celestial-emissary/witch-of-hemwick", [], [event])
        data = [base64.b64decode(one["arg_data"]) for one in event["instructions"]]
        self.assertEqual(data[:2], data[2:])
        self.assertEqual((data[0][2:], struct.unpack_from("<i", data[1], 8)[0]), (b"\x18\x02", 2422812))

    def test_health_above_a_number_is_asked_the_way_the_game_does(self):
        event = self.native(13204317, *(step(4, 14, "b3xib3xi", 1, 982000, kind, value)
                                        for kind, value in ((2, 0), (0, 1), (3, 1))),
                            step(4, 2, "bxxxibxxxf", 1, 982000, 2, 0.0))
        repair_route("rom/celestial-emissary", [], [event])
        kinds = [base64.b64decode(one["arg_data"])[8] for one in event["instructions"]]
        self.assertEqual(kinds, [3, 0, 3, 2])

    def test_a_boss_that_wakes_when_hit_can_be_hit(self):
        def body(actor):
            return self.native(12424802, step(2004, 15, "iB3x", actor, 1),
                               step(3, 0, "bBBxi", 0, 1, 0, 12424800), step(2004, 15, "iB3x", actor, 1))
        for route, actor, first in (("ebrietas/micolash", 2420800, 0), ("ebrietas/micolash", 983300, 1),
                                    ("rom/micolash", 3200800, 1)):
            bar = self.native(12424803, step(2003, 11, "Bxxxihxxi", 1, actor, 0, 0))
            event = body(actor)
            repair_route(route, [], [event, bar])
            self.assertEqual([base64.b64decode(event["instructions"][index]["arg_data"])[4]
                              for index in (0, 2)], [first, 1])

    def test_a_boss_that_wakes_when_hit_can_be_seen(self):
        hide = lambda actor: step(2004, 5, "iB3x", actor, 0)
        entry = self.native(12421802, hide(2420800), hide(984001), step(3, 0, "bBBxi", 1, 0, 0, 12421800),
                            step(3, 23, "bxxxiii", 1, 2420800, 10000, 0), hide(2420800))
        later = self.native(12424500, hide(2420800))
        repair_route("ebrietas/celestial-emissary", [], [entry, later])
        shown = lambda event: [base64.b64decode(one["arg_data"])[4] for one in event["instructions"]
                               if (one["bank"], one["id"]) == (2004, 5)]
        self.assertEqual((shown(entry), shown(later)), ([1, 0, 0], [0]))

    def test_amygdala_drops_in_when_the_player_enters(self):
        entry = self.native(12421802, step(2004, 15, "iB3x", 2420800, 1),
                            step(3, 23, "bxxxiii", 1, 2420800, 10000, 0))
        repair_route("ebrietas/amygdala", [], [entry])
        keep, enter = entry["instructions"]
        self.assertEqual(base64.b64decode(keep["arg_data"])[4], 1)
        self.assertEqual((enter["bank"], enter["id"], base64.b64decode(enter["arg_data"])),
                         (3, 2, struct.pack("<bBxxii", 1, 1, 10000, 2422802)))

    def test_other_bosses_are_left_alone(self):
        events = [self.native(1, step(1000, 4, "B3x", 1))]
        self.assertEqual(repair_route("rom/gehrman", [], json.loads(json.dumps(events))), events)


if __name__ == "__main__":
    unittest.main()
