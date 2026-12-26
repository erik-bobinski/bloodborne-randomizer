"""Drops for the Wandering Nightmares the enemy shuffle places, on small made-up files."""
from __future__ import annotations

import struct
import tempfile
import unittest
from pathlib import Path

from test_enhancements import binder, dcx, param, row
from tools.bb_enhancements import wanderers
from tools.bb_enhancements.arena_ground import MAP_ROOT
from tools.bb_enhancements.formats import Bnd4, Dcx, add_rows, param_rows

FOLDER = "N:\\SPRJ\\data\\INTERROOT_ps4\\param\\GameParam\\"


def game_map(parts: dict[str, int]) -> bytes:
    """A map file with nothing but enemies: name -> stats row."""
    out = bytearray(b"MSB " + struct.pack("<iq", 1, 16))
    section = len(out)
    size = 16 + 8 * (len(parts) + 1)
    name = section + size
    out += struct.pack("<iiq", 3, len(parts) + 1, name) + bytes(8 * (len(parts) + 1))
    out += "PARTS_PARAM_ST\0".encode("utf-16le")
    for index, (part, npc) in enumerate(parts.items()):
        out += bytes(-len(out) % 8)
        struct.pack_into("<q", out, section + 16 + 8 * index, len(out))
        label = (part + "\0").encode("utf-16le")
        label += bytes(-len(label) % 8)
        head = bytearray(0xD0)
        struct.pack_into("<q", head, 8, 0xD0)
        struct.pack_into("<q", head, wanderers.PART_TYPE_DATA, 0xD0 + len(label))
        out += head + label + struct.pack("<4i", 0, 0, 1, npc) + bytes(48)
    return dcx(bytes(out))


def swap(key: str, model: str, *parts: str) -> dict:
    return {"logical_key": key, "target": {"model_name": model}, "destination_keys": list(parts)}


class AddRowsTests(unittest.TestCase):
    def test_rows_go_in_by_id_and_the_old_ones_and_their_names_stay(self):
        names = "one\0".encode("utf-16le") + "two\0".encode("utf-16le")
        table = bytearray(param({5: b"a" * 8, 20: b"b" * 8}) + names)
        end = len(table) - len(names)
        for index in range(2):
            struct.pack_into("<q", table, 64 + 24 * index + 16, end + 8 * index)
        struct.pack_into("<q", table, 48, 64 + 48)
        grown = add_rows(bytes(table), 8, {30: b"d" * 8, 10: b"c" * 8})
        rows = [struct.unpack_from("<Iiqq", grown, 64 + 24 * index) for index in range(4)]
        self.assertEqual([(ident, grown[at:at + 8]) for ident, _pad, at, _name in rows],
                         [(5, b"a" * 8), (10, b"c" * 8), (20, b"b" * 8), (30, b"d" * 8)])
        self.assertEqual([grown[name:name + 8].decode("utf-16le") if name else None
                          for *_row, name in rows], ["one\0", None, "two\0", None])
        self.assertEqual(struct.unpack_from("<H", grown, 10)[0], 4)
        self.assertEqual(struct.unpack_from("<q", grown, 48)[0], rows[0][2])

    def test_an_id_already_in_use_is_refused(self):
        with self.assertRaises(ValueError):
            add_rows(param({5: bytes(8)}), 8, {5: bytes(8)})


class WanderingNightmareTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.gameparam = self.root / "gameparam.parambnd.dcx"
        template = bytearray(row(148, i4=3000, i32=-1, i36=4, i128=52400980, i132=-1, b139=3))
        struct.pack_into("<8H", template, 64, 0, 1000, 0, 0, 0, 0, 0, 0)
        self.gameparam.write_bytes(dcx(binder([
            (0, FOLDER + "ItemLotParam.param", param({
                wanderers.TEMPLATE_LOT: bytes(template), 11900010: row(148, i128=-1)})),
            (1, FOLDER + "NpcParam.param", param({
                119001: row(388, i0=7, i44=11900010), 500: row(388, i44=77)})),
        ])))
        (self.root / MAP_ROOT).mkdir(parents=True)
        for name, parts in {"m24_01_00_00": {"beast": 119001, "crow": 119001, "man": 500},
                            "m24_01_00_01": {"beast": 119001}}.items():
            (self.root / MAP_ROOT / f"{name}.msb.dcx").write_bytes(game_map(parts))
        self.plan = {"swaps": [
            swap("m24_01_00_00:beast", "c1190", "m24_01_00_00:beast", "m24_01_00_01:beast"),
            swap("m24_01_00_00:crow", "c1180", "m24_01_00_00:crow"),
            swap("m24_01_00_00:man", "c2630", "m24_01_00_00:man")]}

    def give(self, shuffled=True, seed="seed"):
        return wanderers.give_drops(self.root, self.gameparam, self.plan, seed, shuffled)

    def stats(self, name: str) -> list[int]:
        data = Dcx.read((self.root / MAP_ROOT / f"{name}.msb.dcx").read_bytes()).data
        from tools.bb_enhancements.arena_ground import PARTS, _entries
        return [struct.unpack_from("<i", data, entry + struct.unpack_from(
            "<q", data, entry + wanderers.PART_TYPE_DATA)[0] + 12)[0] for entry in _entries(data, PARTS)]

    def test_each_one_gets_its_own_one_time_drop(self):
        record = self.give()
        beast, crow, man = self.stats("m24_01_00_00")
        self.assertEqual(self.stats("m24_01_00_01"), [beast])   # the same spot at another time
        self.assertEqual(man, 500)
        self.assertNotEqual(beast, crow)
        data = Dcx.read(self.gameparam.read_bytes()).data
        npcs = param_rows(Bnd4(data), data, "NpcParam.param", 388)
        lots = param_rows(Bnd4(data), data, "ItemLotParam.param", 148)
        self.assertEqual(struct.unpack_from("<i", data, npcs[119001] + 44)[0], 11900010)
        flags = set()
        for npc, drop in zip((beast, crow), record):
            self.assertEqual(struct.unpack_from("<i", data, npcs[npc])[0], 7)   # otherwise the same
            lot = struct.unpack_from("<i", data, npcs[npc] + 44)[0]
            self.assertEqual(drop["item_lots"], [lot])
            self.assertEqual(struct.unpack_from("<2i", data, lots[lot]), (0, drop["item"]))
            self.assertEqual(data[lots[lot] + 139], drop["amount"])
            self.assertEqual(struct.unpack_from("<8H", data, lots[lot] + 64)[:2], (0, 1000))
            flags.add(struct.unpack_from("<i", data, lots[lot] + 128)[0])
        self.assertEqual(len(flags), 2)
        # The game hands out lots with adjacent ids together.
        first, second = (drop["item_lots"][0] for drop in record)
        self.assertGreater(second - first, 1)

    def test_without_item_shuffle_they_drop_what_the_original_ones_did(self):
        for seed in range(20):
            self.setUp()
            self.assertLessEqual({(drop["item"], drop["amount"]) for drop in self.give(False, str(seed))},
                                 set(wanderers.BLOOD_STONES))

    def test_nothing_changes_without_any(self):
        self.plan["swaps"] = self.plan["swaps"][2:]
        before = self.gameparam.read_bytes()
        self.assertEqual(len(self.give()), 0)
        self.assertEqual(self.gameparam.read_bytes(), before)

    def test_a_map_that_differs_from_the_plan_is_refused(self):
        self.plan["swaps"][0]["destination_keys"].append("m24_01_00_01:gone")
        with self.assertRaises(ValueError):
            self.give()

    def test_there_is_a_flag_for_every_enemy_spot(self):
        flags = [flag for first, last in wanderers.FREE_FLAGS for flag in range(first, last + 1)]
        self.assertEqual(len(flags), len(set(flags)))
        self.assertGreater(len(flags), 2646)


if __name__ == "__main__":
    unittest.main()
