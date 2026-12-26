"""Headless tests for the standalone desktop app's decision logic.

Everything here runs without tkinter or a display.  The native build is faked
with the exporter's overlay fixture; export and verification are the real
hardened exporter.
"""
from __future__ import annotations

import ast
import dataclasses
import io
import json
import os
import shutil
import struct
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch
from pathlib import Path

from test_standalone_mod_export import make_overlay
from tools.bb_standalone_app import install, pipeline, settings, version
from tools.bb_standalone_app.install import SetupError
from tools.bb_standalone_app.pipeline import (
    BackgroundRun, RandomizerPipeline, RandomizerRequest, RunLog, build_config,
    clean_seed, explain_failure, preflight, roll_seed, subprocess_runner,
)
from tools.bb_standalone_app.settings import AppDirs, AppSettings
from tools.build_standalone_randomizer import (
    BossOptions, boss_event_requirements, chalice_requirements,
)
from tools.export_standalone_mod import ACTIVE_MODS_DIR_NAME, verify_export

ROOT = Path(__file__).resolve().parents[1]
APP_PACKAGE = ROOT / "tools" / "bb_standalone_app"
GAMEPARAM = "param/gameparam/gameparam.parambnd.dcx"
PARAMDEF = "paramdef/paramdef.paramdefbnd.dcx"


def write_sfo(path: Path, values: dict[str, str]) -> None:
    keys = bytearray()
    data = bytearray()
    entries: list[bytes] = []
    for key, value in values.items():
        key_offset = len(keys)
        keys.extend(key.encode("utf-8") + b"\0")
        encoded = value.encode("utf-8") + b"\0"
        data_offset = len(data)
        data.extend(encoded)
        entries.append(struct.pack("<HHIII", key_offset, 0x0204, len(encoded),
                                   len(encoded), data_offset))
    key_table = 20 + 16 * len(entries)
    data_table = key_table + len(keys)
    payload = struct.pack("<4s4I", b"\0PSF", 0x101, key_table, data_table, len(entries))
    payload += b"".join(entries) + bytes(keys) + bytes(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)


def write(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def make_game(root: Path, *, split: bool = True, enemies: bool = True,
              patch_suffix: str = "-UPDATE", base_version: str | None = None) -> Path:
    """A shadPS4-style install: base 1.00 + 1.09 update sibling, or merged 1.09."""
    base = root / "CUSA03173"
    write_sfo(base / "sce_sys/param.sfo", {
        "TITLE_ID": "CUSA03173",
        "APP_VER": base_version or ("01.00" if split else "01.09"),
    })
    dvd = base / "dvdroot_ps4"
    write(dvd / GAMEPARAM, b"base gameparam")
    write(dvd / PARAMDEF, b"base paramdef")
    write(dvd / "msg/engus/item.msgbnd.dcx", b"base item names")
    write(dvd / "event/m21_00_00_00.emevd.dcx", b"base event 21")
    if enemies:
        write(dvd / "map/MapStudio/m21_00_00_00.msb.dcx", b"base map 21")
        write(dvd / "map/MapStudio/m22_00_00_00.msb.dcx", b"base map 22")
        write(dvd / "map/MapStudio/readme.txt", b"not a map")
        write(dvd / "script/m21_00_00_00.luabnd.dcx", b"base ai 21")
        write(dvd / "event/m24_01_00_00.emevd.dcx", b"base event")
    if split:
        patch = root / f"CUSA03173{patch_suffix}"
        write_sfo(patch / "sce_sys/param.sfo", {"TITLE_ID": "CUSA03173", "APP_VER": "01.09"})
        write(patch / "dvdroot_ps4" / GAMEPARAM, b"patched gameparam")
        if enemies:
            write(patch / "dvdroot_ps4/map/MapStudio/m21_00_00_00.msb.dcx", b"patched map 21")
    return base


def add_boss_files(base: Path) -> None:
    """Original event, effect, animation and Chalice files; the update wins."""
    dvd = base / "dvdroot_ps4"
    for relative in boss_event_requirements("good", no_winter_lanterns=True):
        if not (dvd / "event" / relative).exists():
            write(dvd / "event" / relative, b"base " + relative.encode())
    for relative in chalice_requirements()[1]:
        write(dvd / "map/MapStudio" / relative, b"chalice " + relative.encode())
    write(dvd / "event/notes.emevd.dcx", b"not a map event")
    write(dvd / "sfx/frpg_sfxbnd_m24.ffxbnd.dcx", b"base sfx 24")
    write(dvd / "sfx/frpg_sfxbnd_m29a.ffxbnd.dcx", b"base sfx 29a")
    write(dvd / "sfx/other.ffxbnd.dcx", b"not an area bank")
    write(dvd / "chr/c2570.anibnd.dcx", b"base animations 2570")
    write(dvd / "chr/c2570.chrbnd.dcx", b"not animations")
    patch = base.with_name("CUSA03173-UPDATE") / "dvdroot_ps4"
    write(patch / "event/m21_00_00_00.emevd.dcx", b"patched event 21")
    write(patch / "sfx/frpg_sfxbnd_m24.ffxbnd.dcx", b"patched sfx 24")


def snapshot(root: Path) -> dict[str, bytes]:
    return {path.relative_to(root).as_posix(): path.read_bytes()
            for path in sorted(root.rglob("*")) if path.is_file()}


class TempCase(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.root = Path(self._temp.name).resolve()

    def tearDown(self):
        self._temp.cleanup()


class GameFolderTests(TempCase):
    def test_split_install_layers_update_over_base_from_any_selected_folder(self):
        base = make_game(self.root / "games")
        patch = base.with_name("CUSA03173-UPDATE")
        for selected in (base, base / "dvdroot_ps4", base.parent, patch):
            with self.subTest(selected=selected.name):
                folders = install.resolve_game_folder(selected)
                self.assertEqual(base, folders.base)
                self.assertEqual(patch, folders.patch)
                self.assertEqual((patch / "dvdroot_ps4", base / "dvdroot_ps4"),
                                 folders.layers())
        folders = install.resolve_game_folder(base)
        inputs = install.check_game_inputs(folders, randomize_enemies=True,
                                           expanded_coverage=True)
        self.assertEqual(b"patched gameparam", inputs.gameparam.read_bytes())
        self.assertEqual(b"base paramdef", inputs.paramdef.read_bytes())
        self.assertEqual({"m21_00_00_00.msb.dcx": b"patched map 21",
                          "m22_00_00_00.msb.dcx": b"base map 22"},
                         {path.name: path.read_bytes() for path in inputs.maps.values()})
        self.assertEqual(["m21_00_00_00.luabnd.dcx"],
                         [path.name for path in inputs.scripts.values()])
        self.assertEqual(b"base event", inputs.wakeup_event.read_bytes())

    def test_lookup_matches_the_launcher_game_install_rules(self):
        from bb_launcher.core import GameInstall

        base = make_game(self.root / "games", patch_suffix="-patch")
        reference = GameInstall.from_root(base.parent)
        folders = install.resolve_game_folder(base / "dvdroot_ps4")
        self.assertEqual([root for _layer, root in reference.content_backends()],
                         [layer.parent for layer in folders.layers()])
        for relative in (GAMEPARAM, PARAMDEF, "map/MapStudio/m22_00_00_00.msb.dcx"):
            self.assertEqual(reference.resolve_file(f"dvdroot_ps4/{relative}",
                                                    include_mods=False)[1],
                             folders.find_file(relative))

    def test_merged_install_and_custom_folder_name(self):
        base = make_game(self.root / "merged", split=False)
        renamed = base.rename(base.with_name("Bloodborne GOTY"))
        folders = install.resolve_game_folder(renamed)
        self.assertEqual(renamed, folders.base)
        self.assertIsNone(folders.patch)
        self.assertEqual("game folder Bloodborne GOTY", folders.version_source)

    def test_plain_language_refusals(self):
        cases = {
            "not a game": (lambda: (self.root / "empty").mkdir() or self.root / "empty",
                           "does not look like a Bloodborne installation"),
            "missing": (lambda: self.root / "nowhere", "does not exist"),
            "unpatched": (lambda: make_game(self.root / "old", split=False,
                                            base_version="01.00"), "1.09 update"),
            "region": (lambda: self._foreign(), "expected CUSA03173"),
            "two updates": (lambda: self._two_updates(), "more than one update folder"),
        }
        for label, (factory, expected) in cases.items():
            with self.subTest(label), self.assertRaisesRegex(SetupError, expected):
                install.resolve_game_folder(factory())
        with self.assertRaisesRegex(SetupError, "Choose your Bloodborne game folder"):
            install.resolve_game_folder("  ")

    def _foreign(self) -> Path:
        base = make_game(self.root / "jp", split=False)
        write_sfo(base / "sce_sys/param.sfo", {"TITLE_ID": "CUSA00207", "APP_VER": "01.09"})
        return base

    def _two_updates(self) -> Path:
        base = make_game(self.root / "twice")
        write_sfo(base.with_name("CUSA03173-patch") / "sce_sys/param.sfo",
                  {"TITLE_ID": "CUSA03173", "APP_VER": "01.09"})
        return base

    def test_boss_inputs_layer_update_over_base_with_launcher_name_rules(self):
        base = make_game(self.root / "games")
        add_boss_files(base)
        folders = install.resolve_game_folder(base)
        inputs = install.check_game_inputs(folders, randomize_enemies=True,
                                           expanded_coverage=False, shuffle_bosses=True,
                                           boss_pool="good", no_winter_lanterns=True)
        for relative in boss_event_requirements("good", no_winter_lanterns=True):
            self.assertIn(relative, inputs.events)
        self.assertNotIn("notes.emevd.dcx", inputs.events)
        self.assertEqual(b"patched event 21", inputs.events["m21_00_00_00.emevd.dcx"].read_bytes())
        self.assertEqual({"frpg_sfxbnd_m24.ffxbnd.dcx": b"patched sfx 24",
                          "frpg_sfxbnd_m29a.ffxbnd.dcx": b"base sfx 29a"},
                         {name: path.read_bytes() for name, path in inputs.sfx.items()})
        self.assertEqual(["c2570.anibnd.dcx"], sorted(inputs.characters))
        self.assertEqual(sorted(chalice_requirements()[1]), sorted(inputs.chalice_maps))
        reviewed = install.check_game_inputs(folders, randomize_enemies=True,
                                             expanded_coverage=False, shuffle_bosses=True)
        self.assertGreater(len(reviewed.events), 15)
        self.assertEqual(0, len(reviewed.chalice_maps))
        # Native patch fingerprints cover shared area scripts even when the
        # chosen pool has no chalice placements.
        self.assertIn("m29.emevd.dcx", reviewed.events)
        (base / "dvdroot_ps4/chr/c2570.anibnd.dcx").unlink()
        (base / "dvdroot_ps4/map/MapStudio" / chalice_requirements()[1][0]).unlink()
        with self.assertRaises(SetupError) as raised:
            install.check_game_inputs(folders, randomize_enemies=True, expanded_coverage=False,
                                      shuffle_bosses=True, boss_pool="good")
        message = str(raised.exception)
        self.assertIn("dvdroot_ps4/chr/c*.anibnd.dcx", message)
        self.assertIn("dvdroot_ps4/map/MapStudio/" + chalice_requirements()[1][0], message)
        self.assertIn("Boss shuffle also reads", message)

    def test_chalice_alternate_map_is_staged_under_its_real_name(self):
        base = make_game(self.root / "regional")
        add_boss_files(base)
        canonical = [f"m29_01_13_00/m29_01_13_{variant}.msb.dcx"
                     for variant in ("08", "09")]
        for relative in canonical:
            (base / "dvdroot_ps4/map/MapStudio" / relative).unlink()
        alternate = "m29_01_20_00/m29_01_20_42.msb.dcx"
        write(base / "dvdroot_ps4/map/MapStudio" / alternate, b"base alternate")
        folders = install.resolve_game_folder(base)
        write(folders.patch / "dvdroot_ps4/map/MapStudio" / alternate, b"patched alternate")
        inputs = install.check_game_inputs(
            folders, randomize_enemies=True, expanded_coverage=False,
            shuffle_bosses=True, boss_pool="custom", boss_selection=("undead-giant", "beast-possessed-soul"))
        self.assertIn(alternate, inputs.chalice_maps)
        self.assertTrue(set(canonical).isdisjoint(inputs.chalice_maps))
        self.assertEqual(8, len(inputs.chalice_maps))
        sources = pipeline.stage_sources(
            RandomizerRequest(str(base), "", "regional", randomize_bosses=True),
            inputs, self.root / "regional-stage", lambda _line: None)
        self.assertEqual(b"patched alternate", (sources["maps"] / alternate).read_bytes())
        self.assertTrue(set(canonical).isdisjoint(
            path.relative_to(sources["maps"]).as_posix() for path in sources["maps"].rglob("*.msb.dcx")))

    def test_supplied_inputs_are_neither_resolved_nor_required(self):
        base = make_game(self.root / "items-only", split=False, enemies=False)
        folders = install.resolve_game_folder(base)
        inputs = install.check_game_inputs(
            folders, randomize_enemies=True, expanded_coverage=True, shuffle_bosses=True,
            boss_pool="good", supplied=("maps", "scripts", "events", "sfx", "characters"))
        self.assertEqual((b"base gameparam", 0, 0, 0, 0, 0), (
            inputs.gameparam.read_bytes(), len(inputs.maps), len(inputs.scripts),
            len(inputs.events), len(inputs.sfx), len(inputs.chalice_maps)))
        self.assertIsNone(inputs.wakeup_event)
        with self.assertRaisesRegex(SetupError, "m24_01_00_00.emevd.dcx"):
            install.check_game_inputs(folders, randomize_enemies=True, expanded_coverage=True,
                                      supplied=("maps", "scripts"))
        with self.assertRaisesRegex(ValueError, "unknown supplied"):
            install.check_game_inputs(folders, randomize_enemies=False,
                                      expanded_coverage=False, supplied=("gameparam",))

    def test_missing_inputs_are_listed_for_the_selected_options(self):
        base = make_game(self.root / "items-only", split=False, enemies=False)
        folders = install.resolve_game_folder(base)
        inputs = install.check_game_inputs(folders, randomize_enemies=False,
                                           expanded_coverage=False)
        self.assertEqual((b"base gameparam", 0, 0, None),
                         (inputs.gameparam.read_bytes(), len(inputs.maps),
                          len(inputs.scripts), inputs.wakeup_event))
        with self.assertRaises(SetupError) as raised:
            install.check_game_inputs(folders, randomize_enemies=True,
                                      expanded_coverage=True)
        message = str(raised.exception)
        for expected in ("map/MapStudio", "script/", "m24_01_00_00.emevd.dcx"):
            self.assertIn(expected, message)
        (base / "dvdroot_ps4" / PARAMDEF).unlink()
        with self.assertRaisesRegex(SetupError, "paramdef"):
            install.check_game_inputs(folders, randomize_enemies=False,
                                      expanded_coverage=False)


class ModsFolderTests(TempCase):
    def test_accepts_mods_or_bblauncher_folder_and_refuses_active_or_missing(self):
        mods = self.root / "BBLauncher" / "Mods"
        mods.mkdir(parents=True)
        self.assertEqual(mods, install.resolve_mods_folder(mods))
        self.assertEqual(mods, install.resolve_mods_folder(mods.parent))
        active = mods.with_name(ACTIVE_MODS_DIR_NAME)
        active.mkdir()
        for selected, expected in (
            (active, "not 'Mods-Active"),
            (self.root / "Elsewhere", "not BBLauncher's Mods folder"),
            (self.root / "Other" / "Mods", "does not exist"),
            ("", "Choose BBLauncher's Mods folder"),
        ):
            with self.subTest(selected=str(selected)), \
                    self.assertRaisesRegex(SetupError, expected):
                install.resolve_mods_folder(selected)


class SettingsTests(TempCase):
    def test_platform_data_directories(self):
        self.assertEqual(
            Path("C:/Users/h/AppData/Local/BloodborneRandomizer"),
            settings.default_app_dirs({"LOCALAPPDATA": "C:/Users/h/AppData/Local"},
                                      "win32").root)
        self.assertEqual(Path("/home/h/.local/share/BloodborneRandomizer"),
                         settings.default_app_dirs({"HOME": "/home/h"}, "linux").root)
        self.assertEqual(Path("/Users/h/Library/Application Support/BloodborneRandomizer"),
                         settings.default_app_dirs({"HOME": "/Users/h"}, "darwin").root)
        self.assertEqual(Path("/tmp/x"), settings.default_app_dirs(
            {"BB_RANDOMIZER_DATA_DIR": "/tmp/x", "LOCALAPPDATA": "C:/"}, "win32").root)

    def test_round_trip_and_tolerant_loading(self):
        path = self.root / "settings.json"
        chosen = AppSettings(game_folder="D:/Games/CUSA03173", mods_folder="D:/BBLauncher/Mods",
                             include_dlc=True, goal="refuse_gehrman", randomize_enemies=True,
                             boss_pool="custom", no_winter_lanterns=True,
                             boss_selection=("ludwig", "rom"))
        settings.save_settings(path, chosen)
        self.assertEqual(chosen, settings.load_settings(path))
        self.assertEqual([path], list(self.root.iterdir()))
        path.write_text(json.dumps({"format": settings.SETTINGS_FORMAT, "settings": {
            "game_folder": 7, "include_dlc": "yes", "goal": "kill_everyone",
            "boss_pool": "everything", "randomize_enemies": True, "shuffle_bosses": False,
            "preserve_locomotion": True, "reduced_item_pool": True}}), encoding="utf-8")
        self.assertEqual(AppSettings(randomize_enemies=True, enemy_rng_version="legacy-v1"),
                         settings.load_settings(path))
        path.write_text(json.dumps({"format": settings.LEGACY_SETTINGS_FORMAT, "settings": {
            "randomize_enemies": True, "boss_pool": "good"}}), encoding="utf-8")
        # A saved "Only the good bosses" pool becomes the custom pool's Good preset.
        from tools.bb_enemizer.boss_selection import PRESETS
        self.assertEqual(AppSettings(randomize_enemies=True, randomize_bosses=True,
                                     boss_pool="custom", enemy_rng_version="legacy-v1",
                                     boss_selection=tuple(sorted(PRESETS["good"]))),
                         settings.load_settings(path))
        path.write_text("{not json", encoding="utf-8")
        self.assertEqual(AppSettings(), settings.load_settings(path))
        self.assertEqual(AppSettings(), settings.load_settings(self.root / "absent.json"))

    def test_defaults_match_the_cli(self):
        defaults = AppSettings()
        self.assertEqual("moon_presence", defaults.goal)
        self.assertTrue(defaults.randomize_items)
        self.assertFalse(defaults.include_dlc or defaults.randomize_enemies
                         or defaults.randomize_bosses or defaults.no_winter_lanterns)
        self.assertEqual("reviewed", defaults.boss_pool)

    def test_options_that_only_weaken_a_seed_are_not_settings(self):
        names = {field.name for field in dataclasses.fields(AppSettings)}
        names |= {field.name for field in dataclasses.fields(RandomizerRequest)}
        for removed in ("reduced_item_pool", "normalize_enemy_scaling",
                        "expanded_coverage", "preserve_locomotion",
                        "separate_enemy_seed", "enemy_seed"):
            self.assertNotIn(removed, names)


class VersionTests(TempCase):
    def test_development_default_and_stamped_version(self):
        self.assertEqual(version.DEV_VERSION, version.product_version(self.root))
        (self.root / version.VERSION_FILE_NAME).write_text(
            json.dumps({"product_version": " 1.2.0-beta.1 "}), encoding="utf-8")
        self.assertEqual("1.2.0-beta.1", version.product_version(self.root))


class AppFixture(TempCase):
    def setUp(self):
        super().setUp()
        self.base = make_game(self.root / "games")
        self.mods = self.root / "BBLauncher" / "Mods"
        self.mods.mkdir(parents=True)
        self.package = self.root / "package"
        write(self.package / "tools" / pipeline.ITEM_WRITER_NAME, b"item writer")
        write(self.package / "tools" / pipeline.ENEMY_WRITER_NAME, b"enemy writer")
        self.dirs = AppDirs(self.root / "appdata")

    def request(self, **changes) -> RandomizerRequest:
        values = {"game_folder": str(self.base), "mods_folder": str(self.mods),
                  "seed": "  Moon-1  "}
        values.update(changes)
        return RandomizerRequest(**values)

    def prepared(self, request: RandomizerRequest):
        return preflight(request, package_root=self.package, dirs=self.dirs)


class OptionMappingTests(AppFixture):
    def test_item_only_mapping_leaves_enemy_inputs_unset(self):
        request = self.request(include_dlc=True, goal="submit_to_gehrman")
        prepared = self.prepared(request)
        config = build_config(request, prepared, output=self.root / "out")
        self.assertEqual("Moon-1", config.seed)
        self.assertEqual(self.base.with_name("CUSA03173-UPDATE") / "dvdroot_ps4" / GAMEPARAM,
                         config.gameparam)
        self.assertEqual(self.base / "dvdroot_ps4" / PARAMDEF, config.paramdef)
        self.assertTrue(config.item_options.include_dlc)
        self.assertTrue(config.item_options.full_item_pool)
        self.assertEqual("submit_to_gehrman", config.item_options.goal)
        self.assertFalse(config.enemy_options.enabled)
        self.assertIsNone(config.enemy_options.seed)
        self.assertFalse(config.enemy_options.preserve_locomotion)
        for field in (config.maps, config.scripts, config.enemy_writer, config.wakeup_event):
            self.assertIsNone(field)

    def test_enemy_mapping_uses_staged_sources_and_bundled_writer(self):
        add_boss_files(self.base)
        request = self.request(randomize_enemies=True)
        prepared = self.prepared(request)
        config = build_config(request, prepared, output=self.root / "out",
                              maps=self.root / "m", scripts=self.root / "s",
                              events=self.root / "e", sfx=self.root / "x",
                              characters=self.root / "c")
        enemy = config.enemy_options
        self.assertEqual((True, None, True, False, True, True),
                         (enemy.enabled, enemy.seed, enemy.allow_tier_mixing,
                          enemy.preserve_locomotion, enemy.normalize_scaling,
                          enemy.expanded_coverage))
        self.assertEqual((self.root / "m", self.root / "s"), (config.maps, config.scripts))
        self.assertEqual(self.package / "tools" / pipeline.ENEMY_WRITER_NAME,
                         config.enemy_writer)
        self.assertEqual(BossOptions(), config.boss_options)
        self.assertIsNotNone(config.wakeup_event)

    def test_boss_mapping_stages_boss_sources_and_drops_the_wakeup_event(self):
        add_boss_files(self.base)
        request = self.request(randomize_enemies=True, randomize_bosses=True, boss_pool="good",
                               no_winter_lanterns=True)
        prepared = self.prepared(request)
        config = build_config(request, prepared, output=self.root / "out",
                              maps=self.root / "m", scripts=self.root / "s",
                              events=self.root / "e", sfx=self.root / "x",
                              characters=self.root / "c")
        # The former good pool is now the Good preset of a custom selection.
        from tools.bb_enemizer.boss_selection import normalize_selection
        self.assertEqual(BossOptions(True, "custom", True, normalize_selection(["preset:good"])),
                         config.boss_options)
        self.assertEqual((self.root / "e", self.root / "x", self.root / "c"),
                         (config.events, config.sfx, config.characters))
        self.assertIsNone(config.wakeup_event)
        self.assertTrue(config.enemy_options.expanded_coverage)
        items = build_config(self.request(), prepared, output=self.root / "out",
                             events=self.root / "e")
        self.assertEqual(BossOptions(), items.boss_options)
        self.assertIsNone(items.events)
        self.assertIn("  Boss pool: Choose bosses (experimental)", request.summary())
        self.assertTrue(any(line.startswith("  Bosses (22): Abhorrent Beast")
                            for line in request.summary()))

    def test_request_from_settings_keeps_categories_independent(self):
        items = RandomizerRequest.from_settings(
            AppSettings(boss_pool="good", no_winter_lanterns=True), seed="a")
        self.assertEqual((False, False), (items.shuffle_bosses, items.no_winter_lanterns))
        self.assertNotIn("shuffle_bosses", {field.name for field in dataclasses.fields(AppSettings)})
        chosen = RandomizerRequest.from_settings(
            AppSettings(randomize_bosses=True, boss_pool="good"),
            seed="a")
        self.assertEqual((True, "good", False),
                         (chosen.shuffle_bosses, chosen.boss_pool, chosen.no_winter_lanterns))

    def test_boss_only_preflight_and_mapping(self):
        add_boss_files(self.base)
        request = self.request(randomize_items=False, randomize_bosses=True)
        prepared = self.prepared(request)
        config = build_config(request, prepared, output=self.root / "out",
                              maps=self.root / "m", scripts=self.root / "s",
                              events=self.root / "e", sfx=self.root / "x",
                              characters=self.root / "c")
        self.assertFalse(config.randomize_items)
        self.assertIsNone(config.item_writer)
        self.assertFalse(config.enemy_options.enabled)
        self.assertTrue(config.boss_options.enabled)
        self.assertEqual(self.package / "tools" / pipeline.ENEMY_WRITER_NAME,
                         config.enemy_writer)
        self.assertEqual((self.root / "m", self.root / "s"), (config.maps, config.scripts))

    def test_no_category_is_rejected(self):
        with self.assertRaisesRegex(SetupError, "Choose at least one category"):
            self.prepared(self.request(randomize_items=False))

    def test_runtime_identity_and_offline_preflight(self):
        merged = make_game(self.root / "merged", split=False)
        eboot = write(self.root / "decrypted.elf", b"fixture elf")
        host = write(self.root / "bbhost.exe", b"fixture host")
        request = self.request(runtime="bbhost", bbhost_executable=str(host),
                               bbhost_game_root=str(merged), bbhost_eboot=str(eboot),
                               mods_folder="")
        with patch("tools.bbhost_compat.EBOOT_SHA256", pipeline._file_sha256(eboot)), \
             patch("tools.bbhost_compat.probe_binary", return_value=True):
            prepared = self.prepared(request)
        self.assertIsNone(prepared.mods)
        config = build_config(request, prepared, output=self.root / "out")
        self.assertEqual("bbhost", config.runtime)
        self.assertIn("Runtime: bbhost", request.summary())

    def test_preflight_refusals(self):
        add_boss_files(self.base)
        (self.package / "tools" / pipeline.ENEMY_WRITER_NAME).unlink()
        inside = self.base / "BBLauncher" / "Mods"
        inside.mkdir(parents=True)
        cases = (
            (self.request(seed=" "), "Seed is empty"),
            (self.request(seed="x" * 65), "longer than 64"),
            (self.request(goal="other"), "Unknown goal"),
            (self.request(no_winter_lanterns=True), "only together with Randomize enemies"),
            (self.request(runtime="bbhost", randomize_enemies=True),
             "bbhost owns ordinary enemy randomization"),
            (self.request(randomize_enemies=True, boss_pool="all"),
             "Unknown boss pool"),
            (self.request(randomize_enemies=True), "missing " + pipeline.ENEMY_WRITER_NAME),
            (self.request(mods_folder=str(inside)), "must be separate"),
        )
        for request, expected in cases:
            with self.subTest(expected), self.assertRaisesRegex(SetupError, expected):
                self.prepared(request)
        with self.assertRaisesRegex(SetupError, "BBLauncher's folder"):
            preflight(self.request(), package_root=self.package,
                      dirs=AppDirs(self.mods.parent / "data"))

    def test_seed_helpers(self):
        rolled = roll_seed()
        self.assertRegex(rolled, r"^[A-Z2-9]{5}-[A-Z2-9]{5}$")
        self.assertNotEqual(rolled, roll_seed())
        self.assertEqual("a b", clean_seed("  a b "))
        with self.assertRaisesRegex(SetupError, "control"):
            clean_seed("a\tb")


class FakeProcess:
    def __init__(self, output: str, returncode: int = 0, stderr: str = ""):
        self.stdout = io.StringIO(output)
        self._output = output
        self._stderr = stderr
        self.returncode = returncode

    def communicate(self):
        return self._output, self._stderr

    def wait(self):
        return self.returncode


class RunnerTests(unittest.TestCase):
    def test_streams_output_without_console_windows_and_honours_check(self):
        lines: list[str] = []
        calls: list[tuple[list[str], dict]] = []

        def popen(command, **options):
            calls.append((command, options))
            if options["stderr"] is subprocess.PIPE:
                return FakeProcess('{"format": "receipt"}', stderr="warn\n")
            return FakeProcess("planning\nplanned 3 swaps\n", returncode=calls[-1][0] == ["bad"])

        run = subprocess_runner(lines.append, popen=popen, windows=True)
        streamed = run(["planner.exe", "--seed", "x"], cwd="c", check=True, text=True,
                       stdout="ignored", stderr="ignored")
        self.assertIsNone(streamed.stdout)
        captured = run(["writer.exe", "--standalone-items"], check=True, capture_output=True)
        self.assertEqual('{"format": "receipt"}', captured.stdout)
        with self.assertRaises(subprocess.CalledProcessError):
            run(["bad"], check=True)
        self.assertEqual(pipeline.CREATE_NO_WINDOW, calls[0][1]["creationflags"])
        self.assertIs(subprocess.DEVNULL, calls[0][1]["stdin"])
        self.assertIs(subprocess.STDOUT, calls[0][1]["stderr"])
        self.assertIn("  planned 3 swaps", lines)
        self.assertIn("  warn", lines)
        self.assertEqual("> planner.exe --seed", lines[0])
        unix = subprocess_runner(lines.append, popen=popen, windows=False)
        unix(["planner.exe"])
        self.assertNotIn("creationflags", calls[-1][1])

    def test_failed_step_keeps_its_output_tail_for_the_dialog(self):
        trace = ("planning\nTraceback (most recent call last):\n  File \"x.py\", line 1\n"
                 "ValueError: no reviewed native recipe for event 12704802 (f5129)\n")
        run = subprocess_runner([].append, popen=lambda c, **o: FakeProcess(trace, returncode=1),
                                windows=False)
        with self.assertRaises(subprocess.CalledProcessError) as raised:
            run(["python.exe", "-m", "tools.standalone_boss_builder"], check=True)
        self.assertIn("ValueError: no reviewed", raised.exception.stdout)
        message = explain_failure(raised.exception)
        self.assertIn("A randomizer step (python.exe) failed with exit code 1", message)
        self.assertIn(
            "\n\nValueError: no reviewed native recipe for event 12704802 (f5129)\n", message)


class PipelineTests(AppFixture):
    def fake_build(self, config, *, runner):
        self.builds.append(config)
        if self.fail_build:
            raise subprocess.CalledProcessError(3, ["C:/pkg/tools/BBStandaloneEnemyWriter.exe"])
        if config.maps is not None:
            self.staged = sorted(path.name for path in config.maps.iterdir())
        if config.events is not None:
            self.boss_staged = {
                name: sorted(path.relative_to(root).as_posix()
                             for path in root.rglob("*") if path.is_file())
                for name, root in (("maps", config.maps), ("events", config.events),
                                   ("sfx", config.sfx), ("chr", config.characters))}
        fixture = make_overlay(config.output.parent, seed=config.seed,
                               enemies=config.enemy_options.enabled, runtime=config.runtime)
        fixture.rename(config.output)
        return {}

    def setUp(self):
        super().setUp()
        self.builds = []
        self.fail_build = False
        self.staged = None
        self.boss_staged = None
        self.pipeline = RandomizerPipeline(package_root=self.package, dirs=self.dirs,
                                           build=self.fake_build)
        # Boss builds need these additional originals.
        add_boss_files(self.base)
        self.lines: list[str] = []
        self.game_before = snapshot(self.root / "games")
        # Pre-existing entries witness that each listing below is real.
        (self.mods / "Players-Other-Mod").mkdir()
        for directory in (self.dirs.inputs, self.dirs.overlays):
            write(directory / "keep.txt", b"pre-existing")

    def names(self, directory: Path) -> list[str]:
        return sorted(path.name for path in directory.iterdir())

    def run_pipeline(self, **changes):
        return self.pipeline.run(self.request(**changes), self.lines.append)

    def assert_game_untouched(self):
        self.assertEqual(self.game_before, snapshot(self.root / "games"))

    def test_builds_exports_inactive_and_verifies_with_receipt_outside_bblauncher(self):
        result = self.run_pipeline(randomize_enemies=True)
        self.assertEqual(self.mods, result.package_path.parent)
        self.assertTrue(result.package_name.startswith("Bloodborne-Standalone-Moon-1-"))
        self.assertEqual(self.dirs.receipts, result.receipt_path.parent)
        self.assertEqual(self.dirs.overlays, result.overlay_path.parent)
        self.assertFalse(result.reused_existing)
        verify_export(result.package_path, result.receipt_path,
                      overlay_root=result.overlay_path)
        self.assertEqual(["m21_00_00_00.msb.dcx", "m22_00_00_00.msb.dcx"], self.staged)
        self.assertEqual(["keep.txt"], self.names(self.dirs.inputs))
        self.assertEqual(sorted(["Players-Other-Mod", result.package_name]),
                         self.names(self.mods))
        self.assertFalse(self.mods.with_name(ACTIVE_MODS_DIR_NAME).exists())
        self.assert_game_untouched()
        message = result.activation_message()
        self.assertIn(result.package_name, message)
        self.assertIn("Mod Manager", message)
        self.assertIn("close Bloodborne", message)
        self.assertTrue(any("Update folder:" in line and "CUSA03173-UPDATE" in line
                            for line in self.lines))

    def test_bbport_exports_and_reuses_in_custom_library_without_changing_profiles(self):
        merged = make_game(self.root / "merged", split=False)
        library = self.root / "BBPort" / "custom-library"
        library.mkdir(parents=True)
        profile = write(library.parent / "mods.json", b'{"disabled":["old-seed"],"order":["old-seed"]}')
        before = profile.read_bytes()
        result = self.run_pipeline(runtime="bbport", game_folder=str(merged),
                                   mods_folder=str(library), randomize_enemies=True)
        self.assertEqual("bbport", result.runtime)
        self.assertEqual(library, result.package_path.parent)
        self.assertEqual("bbport", self.builds[-1].runtime)
        receipt = verify_export(result.package_path, result.receipt_path,
                                overlay_root=result.overlay_path)
        self.assertEqual("BBPort", receipt["installation"]["manager"])
        self.assertIn("automatically", result.activation_message())
        self.assertEqual(before, profile.read_bytes())
        second = self.run_pipeline(runtime="bbport", game_folder=str(merged),
                                   mods_folder=str(library), randomize_enemies=True)
        self.assertTrue(second.reused_existing)
        self.assertEqual("bbport", second.runtime)
        self.assertEqual(result.package_path, second.package_path)
        self.assert_game_untouched()

    def test_bbport_refuses_split_updates_and_writing_inside_game(self):
        with self.assertRaisesRegex(SetupError, "merged Bloodborne"):
            self.prepared(self.request(runtime="bbport"))
        merged = make_game(self.root / "merged", split=False)
        library = merged / "mods"
        library.mkdir()
        with self.assertRaisesRegex(SetupError, "game folder must be separate"):
            self.prepared(self.request(runtime="bbport", game_folder=str(merged),
                                       mods_folder=str(library)))

    def test_bbport_reads_merged_base_and_ignores_unused_update_siblings(self):
        write_sfo(self.base / "sce_sys/param.sfo", {"TITLE_ID": "CUSA03173", "APP_VER": "01.09"})
        prepared = self.prepared(self.request(runtime="bbport"))
        self.assertIsNone(prepared.folders.patch)
        self.assertEqual(b"base gameparam", prepared.inputs.gameparam.read_bytes())

    def test_bbhost_prepares_isolated_run_without_exporting_to_mods(self):
        merged = make_game(self.root / "merged", split=False)
        eboot = write(self.root / "decrypted.elf", b"fixture elf")
        host = write(self.root / "bbhost.exe", b"fixture host")
        config = write(self.root / "profile" / "bbhost-offline.toml", b"fixture config")
        spec = {
            "argv": [str(host), "--config", str(config)],
            "env": {"SECRET": "must not be saved"},
            "cwd": str(config.parent), "config_path": str(config),
            "mode": "offline-composed", "online_supported": False,
            "provenance": {"config_sha256": pipeline._file_sha256(config)},
        }
        with patch("tools.bbhost_compat.EBOOT_SHA256", pipeline._file_sha256(eboot)), \
             patch("tools.bbhost_compat.probe_binary", return_value=True), \
             patch("tools.bbhost_compat.prepare_offline_run", return_value=spec):
            result = self.run_pipeline(runtime="bbhost", randomize_items=False,
                                       randomize_bosses=True,
                                       bbhost_executable=str(host),
                                       bbhost_game_root=str(merged),
                                       bbhost_eboot=str(eboot), mods_folder="")
        self.assertEqual("bbhost", result.runtime)
        self.assertEqual(result.overlay_path, result.package_path)
        self.assertEqual(["Players-Other-Mod"], self.names(self.mods))
        receipt = json.loads(result.receipt_path.read_text(encoding="utf-8"))
        self.assertEqual("bbhost", receipt["runtime"])
        self.assertEqual("offline-composed", receipt["mode"])
        self.assertNotIn("env", receipt)
        self.assertNotIn("SECRET", result.receipt_path.read_text(encoding="utf-8"))
        reused = dict(spec, overlay_root=str(result.overlay_path))
        with patch("tools.bbhost_compat.EBOOT_SHA256", pipeline._file_sha256(eboot)), \
             patch("tools.bbhost_compat.probe_binary", return_value=True), \
             patch("tools.bbhost_compat.prepare_offline_run", return_value=reused):
            second = self.run_pipeline(runtime="bbhost", randomize_items=False,
                                       randomize_bosses=True,
                                       bbhost_executable=str(host),
                                       bbhost_game_root=str(merged),
                                       bbhost_eboot=str(eboot), mods_folder="")
        self.assertEqual(result.overlay_path, second.overlay_path)
        self.assertEqual({"keep.txt", result.overlay_path.name},
                         set(self.names(self.dirs.overlays)))

    def test_boss_shuffle_stages_layered_events_effects_animations_and_chalice_maps(self):
        add_boss_files(self.base)
        self.game_before = snapshot(self.root / "games")
        result = self.run_pipeline(randomize_enemies=True, randomize_bosses=True,
                                   boss_pool="good")
        staged = self.boss_staged
        self.assertIn("m21_00_00_00.emevd.dcx", staged["events"])
        for relative in chalice_requirements()[0]:
            self.assertIn(relative, staged["events"])
        for relative in chalice_requirements()[1]:
            self.assertIn(relative, staged["maps"])
        self.assertEqual(["frpg_sfxbnd_m24.ffxbnd.dcx", "frpg_sfxbnd_m29a.ffxbnd.dcx"],
                         staged["sfx"])
        self.assertEqual(["c2570.anibnd.dcx"], staged["chr"])
        self.assertEqual("custom", self.builds[-1].boss_options.pool)
        self.assertEqual(22, len(self.builds[-1].boss_options.bosses))
        self.assertEqual(["keep.txt"], self.names(self.dirs.inputs))
        self.assertTrue(any("for boss shuffle" in line for line in self.lines))
        verify_export(result.package_path, result.receipt_path, overlay_root=result.overlay_path)
        self.assert_game_untouched()

    def test_identical_rerun_reuses_verified_package_but_foreign_package_is_refused(self):
        first = self.run_pipeline()
        second = self.run_pipeline()
        self.assertTrue(second.reused_existing)
        self.assertEqual(first.package_path, second.package_path)
        self.assertIn("already exported", second.activation_message())
        shutil.rmtree(first.package_path)
        third = self.run_pipeline()
        self.assertFalse(third.reused_existing)
        verify_export(third.package_path, third.receipt_path, overlay_root=third.overlay_path)
        self.assertEqual(1, len(list(self.dirs.receipts.glob("*.superseded-*.json"))))
        first.receipt_path.unlink()
        overlays = set(self.dirs.overlays.iterdir())
        with self.assertRaises(ValueError) as raised:
            self.run_pipeline()
        self.assertIn("Delete or rename it", explain_failure(raised.exception))
        self.assertEqual(overlays, set(self.dirs.overlays.iterdir()))
        self.assert_game_untouched()

    def age(self, *paths: Path) -> None:
        old = time.time() - pipeline.BUILD_GRACE_SECONDS - 60
        for path in paths:
            os.utime(path, (old, old))

    def build_names(self) -> list[str]:
        return sorted(path.name for path in self.dirs.overlays.iterdir() if path.is_dir())

    def test_rerun_removes_the_older_identical_build_once_past_the_grace_period(self):
        first = self.run_pipeline()
        second = self.run_pipeline()
        self.assertTrue(second.reused_existing)
        # Too recent: another window could still be exporting it.
        self.assertEqual(sorted([first.overlay_path.name, second.overlay_path.name]),
                         self.build_names())
        self.age(first.overlay_path, second.overlay_path)
        third = self.run_pipeline()
        self.assertEqual([third.overlay_path.name], self.build_names())
        self.assertTrue(any("Removed an old build" in line for line in self.lines))
        verify_export(third.package_path, third.receipt_path, overlay_root=third.overlay_path)
        self.assertEqual(sorted(["keep.txt", third.overlay_path.name]),
                         self.names(self.dirs.overlays))

    def test_only_builds_of_removed_packages_with_superseded_receipts_are_removed(self):
        active = self.mods.with_name(ACTIVE_MODS_DIR_NAME)
        active.mkdir()
        runs = {seed: self.run_pipeline(seed=seed)
                for seed in ("Removed", "Deleted", "Active", "Recent")}

        def supersede(result):
            result.receipt_path.rename(result.receipt_path.with_name(
                f"{result.package_name}.superseded-20260101-000000-abcdef.json"))

        for seed in ("Removed", "Deleted", "Recent"):
            shutil.rmtree(runs[seed].package_path)
        for seed in ("Removed", "Active", "Recent"):
            supersede(runs[seed])
        runs["Active"].package_path.rename(active / runs["Active"].package_name)
        foreign = write(self.dirs.overlays / "20200101-000000-notmine" / "file.txt", b"x").parent
        self.age(foreign, *(runs[seed].overlay_path for seed in ("Removed", "Deleted", "Active")))
        latest = self.run_pipeline(seed="Latest")
        self.assertEqual(sorted(path.name for path in (
            foreign, latest.overlay_path, runs["Deleted"].overlay_path,
            runs["Active"].overlay_path, runs["Recent"].overlay_path)), self.build_names())
        self.assertFalse(runs["Removed"].overlay_path.exists())
        self.assert_game_untouched()

    def test_active_package_refusal_is_explained(self):
        first = self.run_pipeline()
        active = self.mods.with_name(ACTIVE_MODS_DIR_NAME)
        active.mkdir()
        first.package_path.rename(active / first.package_name)
        with self.assertRaises(ValueError) as raised:
            self.run_pipeline()
        self.assertIn("already active in BBLauncher", explain_failure(raised.exception))
        self.assertEqual([first.package_name], [p.name for p in active.iterdir()])

    def test_build_failure_leaves_no_overlay_or_staging(self):
        self.fail_build = True
        with self.assertRaises(subprocess.CalledProcessError) as raised:
            self.run_pipeline(randomize_enemies=True)
        self.assertIn("BBStandaloneEnemyWriter.exe", explain_failure(raised.exception))
        self.assertIn("exit code 3", explain_failure(raised.exception))
        self.assertEqual(["keep.txt"], self.names(self.dirs.overlays))
        self.assertEqual(["keep.txt"], self.names(self.dirs.inputs))
        self.assertEqual(["Players-Other-Mod"], self.names(self.mods))

    def test_stop_during_build_removes_everything_the_run_wrote(self):
        token = pipeline.CancelToken(kill=lambda _process: None)
        build = self.fake_build

        def stopping_build(config, *, runner):
            build(config, runner=runner)
            token.cancel()  # the player presses Stop as the build finishes

        self.pipeline._build = stopping_build
        with self.assertRaises(pipeline.RunCancelled):
            self.pipeline.run(self.request(randomize_enemies=True), self.lines.append, token)
        self.assertEqual(["keep.txt"], self.names(self.dirs.overlays))
        self.assertEqual(["keep.txt"], self.names(self.dirs.inputs))
        self.assertEqual(["Players-Other-Mod"], self.names(self.mods))
        self.assert_game_untouched()

    def test_stop_removes_helper_scratch_unless_another_window_is_building(self):
        def killed_build(config, *, runner):
            write(config.output.parent / (".bb-scaled-" + "a" * 32) / "param.bin", b"partial")
            raise pipeline.RunCancelled

        self.pipeline._build = killed_build
        older = write(self.dirs.overlays / (".bb-scaled-" + "b" * 32) / "param.bin", b"theirs").parent
        with self.assertRaises(pipeline.RunCancelled):
            self.run_pipeline(randomize_enemies=True)
        self.assertEqual([older.name, "keep.txt"], self.names(self.dirs.overlays))
        write(self.dirs.inputs / ("run-" + "c" * 32) / "map.msb.dcx", b"another window")
        with self.assertRaises(pipeline.RunCancelled):
            self.run_pipeline(randomize_enemies=True)
        self.assertEqual(3, len(self.names(self.dirs.overlays)))

    def test_app_keeps_only_the_lists_of_a_seed_exported_to_bbport(self):
        import contextlib
        import io
        from unittest import mock

        from tools.bb_standalone_app import bridge

        merged = make_game(self.root / "merged", split=False)
        library = self.root / "BBPort" / "mods"
        library.mkdir(parents=True)
        request = self.request(runtime="bbport", game_folder=str(merged), mods_folder=str(library))
        output = io.StringIO()
        with mock.patch.object(bridge, "RandomizerPipeline", return_value=self.pipeline), \
                mock.patch.object(bridge, "require_closed"), \
                mock.patch.object(bridge.threading, "Thread"), \
                contextlib.redirect_stdout(output):
            self.assertEqual(0, bridge.run(request, self.package, self.dirs))
        done = json.loads(output.getvalue().splitlines()[-1])
        self.assertEqual("done", done["event"])
        self.assertTrue((Path(done["path"]) / "dvdroot_ps4").is_dir())
        build, = (path for path in self.dirs.overlays.iterdir() if path.is_dir())
        self.assertFalse((build / "dvdroot_ps4").exists())
        self.assertTrue((build / "standalone-build-receipt.json").is_file())

    def test_background_run_reports_a_stop_without_writing(self):
        worker = BackgroundRun(self.pipeline, self.request(),
                               RunLog(self.dirs.logs / "stopped.log"))
        worker.cancel()
        worker.start().join(30)
        kind, message = worker.drain()[-1]
        self.assertEqual("cancelled", kind)
        self.assertIn("Nothing was added to BBLauncher", message)
        self.assertEqual(["Players-Other-Mod"], self.names(self.mods))
        self.assertEqual(["keep.txt"], self.names(self.dirs.overlays))

    def test_leftover_staging_is_removed_only_when_old_and_the_apps_own(self):
        old = self.dirs.inputs / ("run-" + "a" * 32)
        fresh = self.dirs.inputs / ("run-" + "b" * 32)
        foreign = self.dirs.inputs / "run-not-ours"
        for directory in (old, fresh, foreign):
            write(directory / "map.msb.dcx", b"staged")
        stale = time.time() - pipeline.BUILD_GRACE_SECONDS - 60
        for directory in (old, foreign):
            os.utime(directory, (stale, stale))
        self.run_pipeline()
        self.assertEqual(sorted(["keep.txt", fresh.name, foreign.name]),
                         self.names(self.dirs.inputs))
        self.assertTrue(any(old.name in line for line in self.lines))

    def test_background_run_reports_log_and_outcome(self):
        run_log = RunLog(self.dirs.logs / "run.log")
        worker = BackgroundRun(self.pipeline, self.request(), run_log).start()
        worker.join(30)
        events = worker.drain()
        self.assertEqual("done", events[-1][0])
        self.assertTrue(any(kind == "log" and "Verified:" in value for kind, value in events))
        self.assertIn("Log file:", run_log.path.read_text(encoding="utf-8"))
        self.assertEqual(run_log.text(), run_log.path.read_text(encoding="utf-8"))

        failing = BackgroundRun(self.pipeline, self.request(seed=""),
                                RunLog(self.dirs.logs / "failed.log")).start()
        failing.join(30)
        kind, message = failing.drain()[-1]
        self.assertEqual(("failed", "Seed is empty. Type one or press Roll."), (kind, message))


class FolderDescriptionTests(AppFixture):
    def test_game_folder_is_checked_for_the_chosen_options(self):
        chosen = AppSettings(game_folder=str(self.base))
        self.assertIn("update folder CUSA03173-UPDATE", pipeline.describe_game_folder(chosen))
        bosses = AppSettings(game_folder=str(self.base), randomize_bosses=True)
        with self.assertRaisesRegex(SetupError, r"^Bloodborne 1\.09 found, but \d+ game "
                                    r"files the chosen options read are missing "
                                    r"\(for example dvdroot_ps4/"):
            pipeline.describe_game_folder(bosses)
        add_boss_files(self.base)
        self.assertIn("Every game file", pipeline.describe_game_folder(bosses))
        with self.assertRaisesRegex(SetupError, "does not look like a Bloodborne"):
            pipeline.describe_game_folder(AppSettings(game_folder=str(self.root)))

    def test_mods_folder_is_resolved_from_bblauncher(self):
        mods, message = pipeline.describe_mods_folder(str(self.mods.parent))
        self.assertEqual(self.mods, mods)
        self.assertIn("inactive", message)


class CancelAndFailureTests(unittest.TestCase):
    def test_a_failed_step_reports_the_helpers_own_reason(self):
        def popen(command, **options):
            return FakeProcess("planning\nTraceback (most recent call last):\n  File x\n"
                               "ValueError: no reviewed native recipe for event 1\n"
                               "exiting\n", returncode=1)

        run = subprocess_runner([].append, popen=popen, windows=False)
        with self.assertRaises(subprocess.CalledProcessError) as raised:
            run(["python.exe", "-m", "builder"], check=True)
        message = explain_failure(raised.exception)
        self.assertIn("(python.exe) failed with exit code 1", message)
        self.assertIn("\n\nValueError: no reviewed native recipe for event 1\n", message)
        self.assertIsNone(pipeline.last_error_line(""))
        self.assertEqual("done", pipeline.last_error_line("start\ndone\n"))

    def test_stop_kills_the_running_helper_and_refuses_the_next(self):
        killed: list[object] = []
        token = pipeline.CancelToken(kill=killed.append)
        process = FakeProcess("working\n")

        def popen(command, **options):
            token.cancel()  # Stop pressed while the helper starts
            return process

        run = subprocess_runner([].append, popen=popen, windows=False, cancel=token)
        with self.assertRaises(pipeline.RunCancelled):
            run(["writer.exe"])
        self.assertEqual([process], killed)
        with self.assertRaises(pipeline.RunCancelled):
            run(["next.exe"])
        self.assertEqual("Randomizing was stopped. Nothing was added to BBLauncher.",
                         explain_failure(pipeline.RunCancelled()))


class ExplainFailureTests(unittest.TestCase):
    def test_messages_keep_details_and_name_the_next_step(self):
        self.assertIn("not 'Mods-Active", explain_failure(ValueError(
            "export output root cannot be inside BBLauncher's active Mods directory")))
        self.assertIn("game files changed", explain_failure(ValueError(
            "original input changed during standalone build: x")))
        self.assertEqual("Randomization failed: boom", explain_failure(ValueError("boom")))
        self.assertTrue(explain_failure(OSError("disk full")).startswith("A file operation"))

    def test_helper_failures_name_the_last_error_line_they_printed(self):
        dotnet = subprocess.CalledProcessError(
            3, ["writer.exe"], "reading\nUnhandled exception. System.IO.IOException: disk full\n   at X()\n")
        self.assertIn(
            "\n\nUnhandled exception. System.IO.IOException: disk full\n", explain_failure(dotnet))
        quiet = subprocess.CalledProcessError(3, ["writer.exe"], "nothing useful\n")
        self.assertNotIn("Details", explain_failure(quiet))


class BoundaryTests(unittest.TestCase):
    def imports(self, path: Path) -> set[str]:
        names: set[str] = set()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                names.add(node.module)
        return names

    def test_no_archipelago_runtime_and_tkinter_only_in_the_view(self):
        for path in sorted(APP_PACKAGE.glob("*.py")):
            names = self.imports(path)
            with self.subTest(path.name):
                self.assertFalse({name for name in names
                                  if name.split(".")[0] in {"bb_launcher", "BaseClasses",
                                                            "CommonClient", "MultiServer",
                                                            "NetUtils"}})
                if path.name != "gui.py":
                    self.assertFalse({name for name in names if name.startswith("tkinter")})
        self.assertIn("tkinter", self.imports(APP_PACKAGE / "gui.py"))

    def test_shared_theme_is_standard_library_only(self):
        # The standalone package excludes bb_launcher; the theme both apps use
        # must not pull it (or anything else outside the standard library) in.
        names = self.imports(ROOT / "tools" / "bb_tk_theme.py")
        self.assertLessEqual({name.split(".")[0] for name in names},
                             {"__future__", "typing", "sys", "ctypes"})
        self.assertIn("from tools import bb_tk_theme as theme",
                      (APP_PACKAGE / "gui.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
