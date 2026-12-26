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

from tools.bb_enhancements import lanterns
from tools.bb_enhancements.effects import apply_effects, effect_values
from tools.bb_enhancements.formats import Bnd4, Dcx, param_rows
from tools.bb_enhancements.rules import FORMAT, Rules, dump_rules, is_enemy, load_rules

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
            rules = Rules(no_winter_lanterns=True, excluded_models=("c4010",), price_percent=50)
            path.write_text(dump_rules(rules), encoding="utf-8")
            self.assertEqual(rules, load_rules(path))
            for bad in ({"nope": 1}, {"price_mode": "free"}, {"winter_lantern_frenzy": 1}, {"price_percent": 0},
                        {"extra_pickups": True}, {"excluded_models": ["queen"]}):
                path.write_text(json.dumps({"format": FORMAT, "rules": bad}), encoding="utf-8")
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    load_rules(path)

    def test_things_that_cannot_fight_alone_are_not_enemies(self):
        for key in ("c3060:807000:1:0", "c8070:807000:1:0", "c3060:306000:306000:0",
                    "c2630:263500:0:0", "c2121:212751:1:0", "c2501:250172:250170:0",
                    "c5033:503300:503300:0"):
            self.assertFalse(is_enemy(key), key)
        self.assertTrue(is_enemy("c4010:401010:401010:0"))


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

    def run_pass(self):
        report = apply_effects(plan=self.plan, gameparam=self.gameparam, sfx=self.sfx,
                               characters=self.characters, stage=self.stage)
        path = self.stage / "dvdroot_ps4/sfx/frpg_sfxbnd_m24_01.ffxbnd.dcx"
        entries = Bnd4(Dcx.read(path.read_bytes()).data).entries
        return report, {entry.name for entry in entries}, [entry.id for entry in entries]

    def test_effects_bring_their_dependencies_and_nothing_else(self):
        report, names, ids = self.run_pass()
        self.assertEqual({"f000000700.fxr", "f000640111.fxr", "f000640112.fxr", "f000640200.fxr",
                          "f000640300.fxr", "s24092.tpf", "s24092_n.tpf"}, names)
        self.assertEqual(sorted(set(ids)), ids)
        self.assertEqual([{"map": "m24_01", "bank": "m24_01", "projectile_effects": 2,
                           "animation_effects": 1}], report["maps"])

    def test_only_animation_effects_respect_the_memory_limit(self):
        with patch("tools.bb_enhancements.effects.ANIMATION_LIMIT", 0):
            report, names, _ids = self.run_pass()
        self.assertEqual(1, report["animation_effects_left_out"])
        self.assertIn("f000640111.fxr", names)
        self.assertNotIn("f000640300.fxr", names)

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

        for enemies in (True, False):
            request = parse_request({"seed": "S", "randomize_enemies": enemies,
                                     "rules": {"no_winter_lanterns": True, "price_percent": 50}})
            self.assertEqual((True, enemies, enemies, 50), (
                request.shuffles_shops, request.delivers_effects, request.no_winter_lanterns,
                request.rules.price_percent))
        for bad in ({"surprise": 1}, {"seed": 5}, {"rules": {"price_percent": 0}}):
            with self.subTest(bad=bad), self.assertRaises(SetupError):
                parse_request(bad)

    def test_every_enemy_and_boss_has_a_name_and_a_picture(self):
        from tools.bb_standalone_app.bridge import ROOT, describe

        choices = describe()
        tags = json.loads((ROOT / "research/enemizer/enemy_tags.json").read_text(encoding="utf-8"))
        real = {key.split(":")[0] for key, tag in tags.items() if tag["target"] and is_enemy(key)}
        real |= {key.split(":")[0] for key in json.loads(
            (ROOT / "tools/bb_enhancements/spots.json").read_text(encoding="utf-8"))["newcomers"]}
        for rows, count in ((choices["enemies"], 74), (choices["bosses"], 30)):
            self.assertEqual(count, len({row["name"] for row in rows}))
            for row in rows:
                self.assertRegex(row["picture"]["model"], r"\Ac\d{4}\Z")
                self.assertIn(row["picture"]["parts"], range(1 << 32))
        self.assertLessEqual({row["id"] for row in choices["enemies"]}, real)
        self.assertEqual({"lady-maria", "laurence", "living-failures", "ludwig", "orphan-of-kos"},
                         {row["id"] for row in choices["bosses"] if row["group"] == "dlc"})
        self.assertEqual(set(choices["boss_presets"]["main"]),
                         {row["id"] for row in choices["bosses"] if row["group"] != "chalice"})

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


class WinterLanternTests(unittest.TestCase):
    """The frenzy shot moves from the invisible helper to the Lantern itself."""

    def gameparam(self, lantern_shot=256695):
        tables = {
            "BehaviorParam.param": param({
                225600695: row(32, i0=25600, i4=695, b9=1, i12=lantern_shot),
                225610100: row(32, i0=25610, i4=100, b9=1, i12=256100)}),
            "Bullet.param": param({1160: row(160), 256100: row(160)}),
        }
        return dcx(binder([(index, "N:\\" + name, data)
                           for index, (name, data) in enumerate(tables.items())]))

    def shots(self, packed):
        data = Dcx.read(packed).data
        rows = param_rows(Bnd4(data), data, "BehaviorParam.param", 32)
        return tuple(struct.unpack_from("<i", data, rows[ident] + 12)[0]
                     for ident in (225600695, 225610100))

    def test_only_the_lantern_can_cause_frenzy(self):
        self.assertEqual((256100, 1160), self.shots(lanterns.patch_attacks(self.gameparam(), True)))
        self.assertEqual((256695, 1160), self.shots(lanterns.patch_attacks(self.gameparam(), False)))
        with self.assertRaises(ValueError):
            lanterns.patch_attacks(self.gameparam(lantern_shot=5), True)

    @staticmethod
    def animations(length=1.2):
        """An event file in which every animation has one event, in one group."""
        out = bytearray(0x60 + 16 * len(lanterns.LIVING))
        out[:4] = b"TAE "
        struct.pack_into("<iq", out, 0x54, len(lanterns.LIVING), 0x60)
        for index, animation in enumerate(lanterns.LIVING):
            times = len(out)
            out += struct.pack("<ff", 0, length) + bytes(8)
            data = len(out)
            out += struct.pack("<qq4i", 128, data + 16, 7, 0, 0, 0)
            events = len(out)
            out += struct.pack("<qqq", times, times + 4, data) + bytes(8)
            members = len(out)
            out += struct.pack("<i", events) + bytes(12) + struct.pack("<4i", 128, 0, 0, 0)
            groups = len(out)
            out += struct.pack("<4q", 1, members, members + 16, 0)
            record = len(out)
            out += struct.pack("<4q4i", events, groups, times, 0, 1, 1, 2, 0)
            struct.pack_into("<qq", out, 0x60 + 16 * index, animation, record)
        struct.pack_into("<i", out, 12, len(out))
        return bytes(out)

    def test_shots_are_added_beside_the_events_already_there(self):
        before = self.animations()
        after = lanterns.add_shots(before)
        self.assertEqual(len(after), struct.unpack_from("<i", after, 12)[0])
        count, table = struct.unpack_from("<iq", after, 0x54)
        for index in range(count):
            record = struct.unpack_from("<qq", after, table + 16 * index)[1]
            events, groups, _times, _file, event_count, group_count, time_count, _ = (
                struct.unpack_from("<4q4i", after, record))
            self.assertEqual((7, 2, 14), (event_count, group_count, time_count))
            found = []
            for number in range(event_count):
                start, end, data = struct.unpack_from("<qqq", after, events + 24 * number)
                self.assertLess(*(struct.unpack_from("<f", after, at)[0] for at in (start, end)))
                kind = struct.unpack_from("<q", after, data)[0]
                found.append((kind, round(struct.unpack_from("<f", after, start)[0], 3),
                              struct.unpack_from("<3i", after, data + 16)))
            self.assertEqual((128, 0.0, (7, 0, 0)), found[0])
            self.assertEqual([(2, time / 10, (100, 0, 695)) for time in range(0, 12, 2)], found[1:])
            grouped = []
            for number in range(group_count):
                size, members = struct.unpack_from("<qq", after, groups + 32 * number)
                grouped += struct.unpack_from(f"<{size}i", after, members)
            self.assertEqual([events + 24 * number for number in range(event_count)], grouped)

    def test_a_different_game_version_is_refused(self):
        with self.assertRaises(ValueError):
            lanterns.add_shots(b"TAE " + bytes(200))


class EnemyPoolTests(unittest.TestCase):
    def swaps(self, models, *, copies=4, areas=("m24_01_00_00",), **options):
        from tools.bb_enemizer.inventory import (
            EnemyTag, apply_archetype_tag, classify_slot, load_slots)
        from tools.bb_enemizer.planner import EnemizerConfig, plan_swaps

        head = ("map_path\tmap_name\tpart_name\tpart_entity_id\tmodel_name\tnpc_param_id\t"
                "think_param_id\ttalk_id\tchara_init_id\tcollision_name\tx\ty\tz\tdummy")
        rows = [f"{area}.msb\t{area}\t{model}_{index:04d}\t-1\t{model}\t{model[1:]}00\t"
                f"{model[1:]}00\t0\t0\th000001\t{index}\t0\t0\tfalse"
                for area in areas for model in models for index in range(copies)]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "enemies.tsv"
            path.write_text("\n".join([head, *rows]) + "\n", encoding="utf-8")
            slots = load_slots(path)
        tags = {slot.archetype.key: EnemyTag(target=True) for slot in slots}
        policies = {slot.key: apply_archetype_tag(classify_slot(slot, {}, {}), tags[slot.archetype.key])
                    for slot in slots}
        return plan_swaps(slots, policies, tags, EnemizerConfig(
            seed="S", rng_version="slot-v2", **options), {})[0]

    def test_a_left_out_enemy_is_never_placed_but_still_replaced(self):
        swaps = self.swaps(("c1000", "c1100", "c2630"), excluded_models=frozenset({"c1100"}))
        self.assertEqual({"c1000", "c2630"}, {swap.target.model_name for swap in swaps})
        self.assertEqual(4, sum(swap.source.model_name == "c1100" for swap in swaps))

    def test_an_area_uses_a_limited_cast_of_its_own(self):
        models = [f"c{number}" for number in range(1000, 1060)]
        areas = ("m22_00_00_00", "m24_01_00_00", "m27_00_00_00", "m28_00_00_00")
        casts = {}
        for swap in self.swaps(models, areas=areas, kinds_per_area=20):
            casts.setdefault(swap.logical_key[:12], set()).add(swap.target.model_name)
        self.assertEqual(len(models) * 4 * len(areas),
                         len(self.swaps(models, areas=areas, kinds_per_area=20)))
        self.assertEqual({20}, {len(cast) for cast in casts.values()})
        self.assertEqual(len(areas), len({frozenset(cast) for cast in casts.values()}))
        unlimited = {swap.target.model_name for swap in self.swaps(models)}
        self.assertGreater(len(unlimited), 50)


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
        text = next(root.glob("msg/eng*/item.msgbnd.dcx")).read_bytes()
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

    def test_souls_prices_follow_the_slot_and_never_pay_for_resale(self):
        from tools.bb_enhancements import shops

        root = Path(os.environ["BB_TEST_GAME_ROOT"])
        source = (root / "param/gameparam/gameparam.parambnd.dcx").read_bytes()
        text = next(root.glob("msg/eng*/item.msgbnd.dcx")).read_bytes()
        plan = {"options": {"include_dlc": True}, "placements": [],
                "tracker_logic": {"items": {}, "locations": {}}}
        stock = {}
        for mode in ("souls", "item"):
            packed, record = shops.shuffle_shops(
                gameparam=source, original_gameparam=source, item_text=text, plan=plan, seed="S",
                rules=Rules(shuffle_quest_gifts=False, return_armor=False, price_mode=mode))
            stock[mode] = [(row["shop_row"], row["item"]) for row in record["placements"]]
            data = Dcx.read(packed).data
            rows = {name: param_rows(Bnd4(data), data, name, size) for name, size in (
                ("ShopLineupParam.param", 32), ("EquipParamWeapon.param", 316),
                ("EquipParamGoods.param", 108))}
            by_stage = {stage: [] for stage in range(3)}
            for row, _item in stock[mode]:
                offset = rows["ShopLineupParam.param"][row]
                ident, cost, _m, _f, gate, left, _t, kind = struct.unpack_from("<iiiiihBB", data, offset)
                if row < 102000 and left == -1 and kind == 0:
                    by_stage[shops._stage(gate)].append(cost)
                if left == -1 and kind in (0, 3) and ident not in shops.BLOOD_STONES:
                    name, at = (("EquipParamWeapon.param", 28) if kind == 0
                                else ("EquipParamGoods.param", 16))
                    pays = struct.unpack_from("<i", data, rows[name][ident] + at)[0]
                    self.assertLessEqual(pays, cost * (4000 if 200000 <= row < 201000 else 1))
            if mode == "souls":
                self.assertLessEqual(max(by_stage[shops.EARLY]), 10000)
        self.assertEqual(stock["souls"], stock["item"])     # prices never change what is sold

    def starts(self, seed, dlc, usable_only):
        from tools.bb_enhancements import starters

        root = Path(os.environ["BB_TEST_GAME_ROOT"])
        source = (root / "param/gameparam/gameparam.parambnd.dcx").read_bytes()
        text = next(root.glob("msg/eng*/item.msgbnd.dcx")).read_bytes()
        pack = Dcx.pack
        with patch.object(Dcx, "pack", lambda archive, data: pack(archive, data, 1)):    # faster
            packed, offers, _record = starters.offer_weapons(source, text, seed, dlc, usable_only)
            dressed, _record = starters.dress_origins(packed, text, seed, dlc)
        return Dcx.read(source).data, Dcx.read(dressed).data, offers

    def test_every_origin_is_offered_weapons_it_can_use(self):
        from tools.bb_enhancements import starters

        beyond = 0
        for seed in range(4):
            dlc, usable_only = seed % 2 == 0, seed < 2
            old, new, offers = self.starts(str(seed), dlc, usable_only)
            weapons = param_rows(Bnd4(new), new, "EquipParamWeapon.param", 316)
            before = param_rows(Bnd4(old), old, "EquipParamWeapon.param", 316)
            self.assertEqual({row: new[at:at + 316] for row, at in weapons.items()},
                             {row: old[at:at + 316] for row, at in before.items()})
            shop = param_rows(Bnd4(new), new, "ShopLineupParam.param", 32)
            origins = param_rows(Bnd4(new), new, "CharaInitParam.param", 300)
            for number, mine in enumerate(offers.seen):
                self.assertEqual((len(set(mine)), sum(row < 2010 for row in mine)), (5, 3))
                self.assertLessEqual(set(mine), {*range(2000, 2020)})
                has = new[origins[2000 + number] + 197:origins[2000 + number] + 201]
                for row in mine:
                    weapon, _price, _m, sold, gate = struct.unpack_from("<5i", new, shop[row])
                    self.assertEqual((weapon, gate), (offers.rows[row], starters.MENU_FLAGS + row - 2000))
                    # Taking any of them sends the messengers away, as in the original game.
                    self.assertIn(sold, range(72101000, 72101003) if row < 2010 else (72101010, 72101011))
                    self.assertTrue(dlc or weapon < 23_000_000)
                    needs = new[weapons[weapon] + 237:weapons[weapon] + 241]
                    fits = tuple(needs) == tuple(map(min, needs, has))
                    self.assertTrue(fits or not usable_only)
                    beyond += not fits
        self.assertGreater(beyond, 0)

    def test_every_origin_wakes_up_in_its_own_clothes(self):
        from tools.bb_enhancements import starters

        for seed in range(2):
            old, new, _offers = self.starts(str(seed), seed % 2 == 0, True)
            armor = param_rows(Bnd4(new), new, "EquipParamProtector.param", 268)
            origins = param_rows(Bnd4(new), new, "CharaInitParam.param", 300)
            everyone = []
            for number in range(9):
                clothes = struct.unpack_from("<4i", new, origins[2000 + number] + 32)
                self.assertEqual([piece // 1000 % 10 for piece in clothes], [0, 1, 2, 3])
                self.assertLessEqual(set(clothes), set(armor))
                self.assertTrue(seed % 2 == 0 or max(clothes) < 330_000)
                for row in (3000 + number, *((3500, 3501) if number == 0 else ())):     # as shown
                    self.assertEqual(clothes, struct.unpack_from("<4i", new, origins[row] + 32))
                everyone += clothes
            self.assertEqual(len(set(everyone)), 36)        # no two origins share a piece
            menu = Bnd4(new).offsets["CharMakeMenuTopParam.param"]
            self.assertEqual(new[menu[0]:sum(menu)], old[menu[0]:sum(menu)])    # its pages stay as they are


class LibraryTests(unittest.TestCase):
    # the second as versions before 0.1.8 named it
    FIRST, SECOND = "Bloodborne-Randomizer-MY-SEED-" + "a" * 12, "Bloodborne-Standalone-OTHER-" + "b" * 12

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
        with (patch.object(Path, "rename", failing), patch("time.sleep") as waited,
              self.assertRaises(SetupError)):
            self.library.use(None)
        self.assertEqual(before, self.names())
        self.assertGreater(waited.call_count, 2)

    def test_a_file_that_is_only_briefly_in_use_stops_nothing(self):
        rename, tries = Path.rename, []

        def busy_at_first(path, target):
            tries.append(path)
            if len(tries) < 3:
                raise PermissionError("in use")
            return rename(path, target)
        with patch.object(Path, "rename", busy_at_first), patch("time.sleep"):
            self.library.use(None)
        self.assertEqual({"Someone's mod", "Skins"}, self.names())

    def test_the_patch_file_is_only_there_while_a_seed_is_on(self):
        from xml.etree import ElementTree

        from tools.bb_standalone_app.library import PATCH_FILE

        patches = self.mods.with_name("patches")
        self.library.use(self.FIRST)
        self.assertFalse(patches.exists())      # not a BBPort folder that takes patches
        patches.mkdir()
        (patches / "Bloodborne.xml").write_text("BBPort's own", encoding="utf-8")
        ours = patches / PATCH_FILE
        self.library.use(self.SECOND)
        meta, = ElementTree.parse(ours).getroot().iter("Metadata")
        self.assertEqual(("true", "01.09"), (meta.get("isEnabled"), meta.get("AppVer")))
        room, = (line.get("Value") for line in meta.iter("Line") if line.get("Address") == "0x04b36e78")
        self.assertEqual(112 << 20, int.from_bytes(bytes.fromhex(room), "little"))
        self.library.use(None)
        self.assertFalse(ours.exists())
        self.library.use(self.FIRST)
        self.library.remove(self.SECOND)
        self.assertTrue(ours.exists())
        self.library.remove(self.FIRST)
        self.assertEqual(["Bloodborne.xml"], [path.name for path in patches.iterdir()])

    def test_opening_the_app_renews_the_patch_file_of_an_older_version(self):
        import contextlib
        import io

        from tools.bb_standalone_app import bridge
        from tools.bb_standalone_app.library import PATCH, PATCH_FILE

        ours = self.mods.with_name("patches") / PATCH_FILE
        ours.parent.mkdir()
        ours.write_text("an older version's", encoding="utf-8")
        request = self.mods.with_name("request.json")
        request.write_text(json.dumps({"mods_folder": str(self.mods)}), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()) as said:
            self.assertEqual(0, bridge.main(["seeds", str(request)], self.mods))
        self.assertEqual({"MY-SEED", "OTHER"}, {row["seed"] for row in json.loads(said.getvalue())["seeds"]})
        self.assertEqual(PATCH, ours.read_text(encoding="utf-8"))

    def test_removing_a_seed_leaves_everything_else(self):
        self.library.use(self.SECOND)
        self.library.remove(self.FIRST)
        self.assertEqual({self.SECOND, "Someone's mod", "Skins"}, self.names())
        self.assertFalse(self.library.off.exists())


if __name__ == "__main__":
    unittest.main()
