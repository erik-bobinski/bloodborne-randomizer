"""Shop, quest-gift and enemy-effect passes, on synthetic files only."""
from __future__ import annotations

import json
import os
import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from tools.bb_enhancements.effects import apply_effects, effect_values
from tools.bb_enhancements.formats import Bnd4, Dcx, param_rows
from tools.bb_enhancements.rules import FORMAT, Rules, dump_rules, load_rules

FOLDER = "N:\\SPRJ\\data\\INTERROOT_ps4\\sfx\\"


def binder(entries: list[tuple[int, str, bytes]]) -> bytes:
    head = bytearray(64)
    head[:4] = b"BND4"
    struct.pack_into("<iq8sq", head, 12, 0, 64, b"07D7R6\0\0", 36)
    head[48:52] = b"\x01\x74\0\0"
    shell = Bnd4(bytes(head))
    from tools.bb_enhancements.formats import Entry
    shell.entries = [Entry(64, ident, name, memoryview(data)) for ident, name, data in entries]
    return shell.pack()


def dcx(data: bytes) -> bytes:
    body = zlib.compress(data)
    return (b"DCX\0" + struct.pack(">5I", 0x10000, 0x18, 0x24, 0x44, 0x4C)
            + b"DCS\0" + struct.pack(">II", len(data), len(body))
            + b"DCP\0DFLT" + struct.pack(">6I", 0x20, 0x9000000, 0, 0, 0, 0x10100)
            + b"DCA\0" + struct.pack(">I", 8) + body)


def fxr(ident: int, *values: int, pointer: int | None = None) -> bytes:
    """An effect holding plain ``values``, and optionally one relocated pointer."""
    body = struct.pack(f"<{len(values) + 2}i", ident, 0, *values)
    body += bytes(-len(body) % 8)
    slots = []
    if pointer is not None:
        slots.append(48 + len(body))
        body += struct.pack("<q", pointer)
    head = b"FXR\0" + struct.pack("<HHii", 0, 2, 48, 0) + struct.pack(
        "<iiii", 48 + len(body), len(slots), 0, 1) + bytes(16)
    return head + body + struct.pack(f"<{len(slots)}q", *slots)


def param(rows: dict[int, bytes]) -> bytes:
    size, start = len(next(iter(rows.values()))), 64 + 24 * len(rows)
    head = bytearray(64)
    struct.pack_into("<IH", head, 0, start + size * len(rows), start & 0xFFFF)
    struct.pack_into("<H", head, 10, len(rows))
    table = b"".join(struct.pack("<Iiqq", ident, 0, start + size * index, 0)
                     for index, ident in enumerate(rows))
    return bytes(head) + table + b"".join(rows.values())


def row(size: int, **fields: int) -> bytes:
    data = bytearray(size)
    for offset, value in fields.items():
        if offset.startswith("b"):
            data[int(offset[1:])] = value
        else:
            struct.pack_into("<i", data, int(offset[1:]), value)
    return bytes(data)


class RulesTests(unittest.TestCase):
    def test_round_trip_and_refusals(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "rules.json"
            rules = Rules(effects="projectiles", excluded_models=("c4010",), price_percent=50)
            path.write_text(dump_rules(rules), encoding="utf-8")
            self.assertEqual(rules, load_rules(path))
            for bad in ({"nope": 1}, {"effects": "some"}, {"price_percent": 0},
                        {"extra_pickups": True}, {"excluded_models": ["queen"]}):
                path.write_text(json.dumps({"format": FORMAT, "rules": bad}), encoding="utf-8")
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    load_rules(path)

    def test_actors_without_combat_ai_are_not_enemies(self):
        for key in ("c3060:807000:1:0", "c8070:807000:1:0", "c3060:306000:306000:0",
                    "c2630:263500:0:0", "c2121:212751:1:0"):
            self.assertFalse(Rules().allows_enemy(key), key)
            self.assertTrue(Rules(exclude_idle_enemies=False).allows_enemy(key), key)
        self.assertTrue(Rules().allows_enemy("c4010:401010:401010:0"))
        self.assertFalse(Rules(excluded_models=("c4010",)).allows_enemy("c4010:401010:401010:0"))


class FormatTests(unittest.TestCase):
    def test_binder_rebuild_is_stable(self):
        data = binder([(0, FOLDER + "effect\\f000000001.fxr", b"abc"),
                       (100000, FOLDER + "tex\\s00001.tpf", bytes(40))])
        self.assertEqual(data, Bnd4(data).pack())
        self.assertEqual(data, Dcx.read(dcx(data)).data)
        self.assertEqual(b"new", Dcx.read(Dcx.read(dcx(data)).pack(b"new")).data)

    def test_repeated_param_ids_are_left_out(self):
        table = param({7: bytes(32), 8: bytes(32), 9: bytes(32)})
        table = table[:64 + 24] + struct.pack("<I", 7) + table[64 + 28:]
        data = binder([(0, "N:\\Test.param", table)])
        self.assertEqual({9}, set(param_rows(Bnd4(data), data, "Test.param", 32)))

    def test_effect_values_skip_relocated_pointers(self):
        values = effect_values(fxr(5, 24092, pointer=33333))
        self.assertIn(24092, values)
        self.assertNotIn(33333, values)


class EffectTests(unittest.TestCase):
    """An enemy from m34 (bullet 10 -> 11) is placed in m24_01."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.stage = self.root / "stage"
        self.stage.mkdir()

        def effect(ident, *values):
            return (0, f"{FOLDER}effect\\f{ident:09d}.fxr", fxr(ident, *values))

        def bank(name, *entries):
            numbered = [(kind + index, path, data) for index, (kind, path, data)
                        in enumerate(entries)]
            path = self.root / f"frpg_sfxbnd_{name}.ffxbnd.dcx"
            path.write_bytes(dcx(binder(numbered)))
            return path
        paths = [
            bank("commoneffects", effect(500)),
            bank("m24", effect(600)),
            bank("m24_01", effect(700)),
            bank("m34", effect(640111, 640200, 24092, 500), effect(640112), effect(640200),
                 effect(640300), effect(640400),
                 (100000, f"{FOLDER}tex\\s24092.tpf", b"texture"),
                 (100000, f"{FOLDER}tex\\s24092_n.tpf", b"normal"),
                 (100000, f"{FOLDER}tex\\s11111.tpf", b"unrelated")),
        ]
        self.sfx = {path.name: path for path in paths}
        tables = {
            "NpcParam.param": param({401010: row(388, i0=40100), 2: row(388)}),
            "BehaviorParam.param": param({
                1: row(32, i0=40100, b9=1, i12=10), 2: row(32, i0=40100, b9=0, i12=99)}),
            "Bullet.param": param({
                10: row(160, i4=640111, i8=500, i104=11), 11: row(160, i4=640112, i104=10)}),
        }
        self.gameparam = dcx(binder([(index, "N:\\" + name, data)
                                     for index, (name, data) in enumerate(tables.items())]))
        animation = self.root / "c4010.anibnd.dcx"
        animation.write_bytes(dcx(binder([(0, "N:\\c4010.tae", struct.pack("<3i", 640300, 7, 1))])))
        self.characters = {animation.name: animation}
        self.plan = {"swaps": [{
            "destination_keys": ["m24_01_00_00:c2630_0009"],
            "target": {"model_name": "c4010", "npc_param_id": 401010}}]}

    def run_pass(self, **rules):
        report = apply_effects(plan=self.plan, gameparam=self.gameparam, sfx=self.sfx,
                               characters=self.characters, stage=self.stage, rules=Rules(**rules))
        path = self.stage / "dvdroot_ps4/sfx/frpg_sfxbnd_m24_01.ffxbnd.dcx"
        entries = Bnd4(Dcx.read(path.read_bytes()).data).entries
        return report, {entry.name for entry in entries}, [entry.id for entry in entries]

    def test_projectiles_bring_their_dependencies_and_nothing_else(self):
        report, names, ids = self.run_pass(effects="projectiles")
        self.assertEqual({"f000000700.fxr", "f000640111.fxr", "f000640112.fxr", "f000640200.fxr",
                          "s24092.tpf", "s24092_n.tpf"}, names)
        self.assertEqual(sorted(set(ids)), ids)
        self.assertEqual([{"map": "m24_01", "bank": "m24_01", "projectile_effects": 2,
                           "animation_effects": 0}], report["maps"])

    def test_animation_effects_respect_the_budget_but_projectiles_do_not(self):
        self.assertIn("f000640300.fxr", self.run_pass()[1])
        report, names, _ids = self.run_pass(effect_budget_mb=0)
        self.assertIn("f000640111.fxr", names)

    def test_a_bank_already_written_by_the_boss_builder_is_extended(self):
        target = self.stage / "dvdroot_ps4/sfx/frpg_sfxbnd_m24_01.ffxbnd.dcx"
        target.parent.mkdir(parents=True)
        target.write_bytes(dcx(binder([(0, f"{FOLDER}effect\\f000000999.fxr", fxr(999))])))
        names = self.run_pass()[1]
        self.assertLessEqual({"f000000999.fxr", "f000640111.fxr"}, names)


class BridgeTests(unittest.TestCase):
    def test_requests_are_validated_and_carry_their_rules(self):
        from tools.bb_standalone_app.bridge import parse_request
        from tools.bb_standalone_app.install import SetupError

        request = parse_request({"seed": "S", "randomize_enemies": True, "no_winter_lanterns": True,
                                 "rules": {"effects": "off", "price_percent": 50}})
        self.assertEqual((True, False, False, 50), (
            request.shuffles_shops, request.delivers_effects, request.no_winter_lanterns,
            request.rules.price_percent))
        for bad in ({"surprise": 1}, {"seed": 5}, {"rules": {"price_percent": 0}}):
            with self.subTest(bad=bad), self.assertRaises(SetupError):
                parse_request(bad)

    def test_only_old_writer_scratch_folders_are_pruned(self):
        from tools.bb_standalone_app.pipeline import prune_stale_staging
        from tools.bb_standalone_app.settings import AppDirs

        with tempfile.TemporaryDirectory() as folder:
            dirs = AppDirs(Path(folder))
            dirs.create()
            old = dirs.overlays / (".bb-scaled-" + "a" * 32)
            fresh = dirs.overlays / (".bb-scaled-" + "b" * 32)
            build = dirs.overlays / "20260101-000000-SEED-0123abcd"
            for path in (old, fresh, build):
                path.mkdir()
            for path in (old, build):
                os.utime(path, (1, 1))
            self.assertEqual([old], prune_stale_staging(dirs, lambda _line: None))
            self.assertTrue(fresh.is_dir() and build.is_dir())


class GaolRouteTests(unittest.TestCase):
    """Darkbeast Paarl is always in the seed; the kidnapping only while its Snatcher is kept."""

    HASHES = {"dvdroot_ps4/param/gameparam/gameparam.parambnd.dcx": "0" * 64,
              "dvdroot_ps4/paramdef/paramdef.paramdefbnd.dcx": "0" * 64}

    def plan(self, seed, **options):
        from tools.bb_standalone import StandaloneOptions, generate_plan

        return generate_plan(seed, self.HASHES, StandaloneOptions(
            include_dlc=True, alternate_hypogean_gaol_routes=True, **options))

    def test_the_kidnapping_route_follows_the_snatcher(self):
        for kept, routes in ((True, {"Cathedral Ward", "Yahar'gul"}), (False, {"Yahar'gul"})):
            plan = self.plan("GAOL", snatcher_abduction=kept)
            with self.subTest(kept=kept):
                self.assertIn("boss_darkbeast_paarl",
                              {row["location_key"] for row in plan["placements"]})
                self.assertEqual(routes, {row["from"] for row in plan["tracker_logic"]["entrances"]
                                          if row["to"] == "Hypogean Gaol"})

    def test_every_cord_is_placed_once_and_every_spot_is_collectable(self):
        for index in range(12):
            plan = self.plan(f"CORDS-{index}", snatcher_abduction=index % 2 == 0)
            cords = sorted(row["reward"]["item_id"] for row in plan["placements"]
                           if "umbilical_cord" in row["item_key"])
            self.assertEqual([4320, 4321, 4322, 4323], cords)
            self.assertEqual(len(plan["placements"]), plan["verification"]["reachable_placements"])

    def test_releasing_the_snatcher_changes_only_its_own_record(self):
        from tools.build_standalone_randomizer import RELEASE_ROOT, _release_snatcher

        source = RELEASE_ROOT / "release_contracts.json"
        before = json.loads(source.read_text(encoding="utf-8"))["releases"]
        with tempfile.TemporaryDirectory() as folder:
            after = json.loads(_release_snatcher(source, Path(folder)).read_text(
                encoding="utf-8"))["releases"]
        self.assertEqual({"m24_00_00_00:c2020_0000"}, set(after) - set(before))
        self.assertEqual(before, {key: after[key] for key in before})


@unittest.skipUnless(os.environ.get("BB_TEST_GAME_ROOT"), "needs BB_TEST_GAME_ROOT, a 1.09 dvdroot_ps4")
class RealShopTests(unittest.TestCase):
    """Invariants of the shop pass, on the tester's own game files."""

    def test_chalice_shops_are_stocked_without_touching_the_rest_of_the_seed(self):
        from tools.bb_enhancements.shops import shuffle_shops

        root = Path(os.environ["BB_TEST_GAME_ROOT"])
        source = (root / "param/gameparam/gameparam.parambnd.dcx").read_bytes()
        text = (root / "msg/engus/item.msgbnd.dcx").read_bytes()
        plan = {"options": {"include_dlc": True}, "placements": [],
                "tracker_logic": {"items": {}, "locations": {}}}
        data = Dcx.read(source).data
        shop = param_rows(Bnd4(data), data, "ShopLineupParam.param", 32)

        def stock(**rules):
            packed, _record = shuffle_shops(
                gameparam=source, original_gameparam=source, item_text=text, plan=plan,
                seed="S", rules=Rules(shuffle_quest_gifts=False, return_armor=False, **rules))
            changed = Dcx.read(packed).data
            return {row: changed[offset:offset + 32] for row, offset in shop.items()}
        original = {row: data[offset:offset + 32] for row, offset in shop.items()}
        on, off = stock(), stock(shuffle_chalice_shops=False)
        chalice = {row for row in shop if 500000 <= row < 700000}
        changed = {row for row in shop if on[row] != off[row]}
        self.assertTrue(changed and changed <= chalice)
        for row in chalice:
            self.assertEqual(original[row], off[row])
            unlock = struct.unpack_from("<i", original[row], 16)[0]
            item = struct.unpack_from("<i", original[row], 0)[0]
            if unlock != -1 or item in (900, 1000):
                self.assertEqual(original[row], on[row])


class LibraryTests(unittest.TestCase):
    FIRST, SECOND = "Bloodborne-Standalone-MY-SEED-" + "a" * 12, "Bloodborne-Standalone-OTHER-" + "b" * 12

    def setUp(self):
        from tools.bb_standalone_app.library import Library

        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.mods = Path(temp.name).resolve() / "mods"
        for name in (self.FIRST, self.SECOND, "Shops - MY-SEED", "Someone's mod", "Skins"):
            part = "parts/skin.dcx" if name == "Skins" else "param/gameparam/gameparam.parambnd.dcx"
            path = self.mods / name / "dvdroot_ps4" / part
            path.parent.mkdir(parents=True)
            path.write_text(name, encoding="utf-8")
        self.library = Library(self.mods)
        self.open = patch("tools.bb_standalone_app.library.bbport_is_open", return_value=False)
        self.is_open = self.open.start()
        self.addCleanup(self.open.stop)

    def names(self):
        return {path.name for path in self.mods.iterdir()}

    def test_switching_seeds_and_returning_to_the_original_game(self):
        others = {"Someone's mod", "Skins"}
        self.assertEqual([self.SECOND], self.library.use(self.FIRST))
        self.assertEqual({self.FIRST, "Shops - MY-SEED"} | others, self.names())
        self.assertEqual([self.FIRST], self.library.use(self.SECOND))
        self.assertEqual({self.SECOND} | others, self.names())
        self.library.use(None)
        self.assertEqual(others, self.names())
        self.assertEqual([False, False], [row["active"] for row in self.library.describe()["seeds"]])
        self.library.use(self.FIRST)
        self.assertEqual({self.FIRST, "Shops - MY-SEED"} | others, self.names())

    def test_conflicting_mods_are_named_unless_bbport_has_them_off(self):
        self.library.use(self.FIRST)
        self.assertEqual(["Someone's mod"], self.library.describe()["conflicts"])
        self.mods.with_name("mods.json").write_text(
            json.dumps({"disabled": ["Someone's mod", self.FIRST]}), encoding="utf-8")
        described = self.library.describe()
        active = next(row for row in described["seeds"] if row["active"])
        self.assertEqual((self.FIRST, True, []), (
            active["name"], active["off_in_bbport"], described["conflicts"]))

    def test_nothing_moves_while_bbport_is_open_or_a_move_fails(self):
        from tools.bb_standalone_app.install import SetupError

        before = self.names()
        self.is_open.return_value = True
        for action in (lambda: self.library.use(None), lambda: self.library.remove(self.FIRST)):
            with self.assertRaises(SetupError):
                action()
        self.is_open.return_value = False
        rename = Path.rename

        def failing(path, target):
            if path.name == "Shops - MY-SEED" and Path(target).parent != self.mods:
                raise PermissionError("in use")
            return rename(path, target)
        with patch.object(Path, "rename", failing), self.assertRaises(SetupError):
            self.library.use(None)
        self.assertEqual(before, self.names())

    def test_removing_a_seed_leaves_everything_else(self):
        self.library.use(self.SECOND)
        self.library.remove(self.FIRST)
        self.assertEqual({self.SECOND, "Someone's mod", "Skins"}, self.names())
        self.assertFalse(self.library.off.exists())


if __name__ == "__main__":
    unittest.main()
