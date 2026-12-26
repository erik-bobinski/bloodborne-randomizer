"""``BloodborneRandomizer inspect``: read-only, shareable, and never a build unlock."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
ENTRY_PATH = ROOT / "packaging" / "standalone_entry.py"
ENTRY_SPEC = importlib.util.spec_from_file_location("standalone_entry_inspect", ENTRY_PATH)
if ENTRY_SPEC is None or ENTRY_SPEC.loader is None:
    raise RuntimeError(f"cannot load standalone entry: {ENTRY_PATH}")
standalone_entry = importlib.util.module_from_spec(ENTRY_SPEC)
ENTRY_SPEC.loader.exec_module(standalone_entry)


def make_sfo_game(root: Path, serial: str = "CUSA03173", version: str = "01.09") -> Path:
    """A merged install whose identity comes from a real PARAM.SFO layout."""
    keys = b"TITLE_ID\0APP_VER\0"
    values = [serial.encode() + b"\0", version.encode() + b"\0"]
    key_table = 52
    data_table = key_table + len(keys)
    payload = struct.pack("<4s4I", b"\0PSF", 0x101, key_table, data_table, 2)
    payload += struct.pack("<HHIII", 0, 0x204, len(values[0]), len(values[0]), 0)
    payload += struct.pack("<HHIII", 9, 0x204, len(values[1]), len(values[1]), len(values[0]))
    sfo = root / "sce_sys" / "param.sfo"
    sfo.parent.mkdir(parents=True, exist_ok=True)
    sfo.write_bytes(payload + keys + b"".join(values))
    for relative in ("param/gameparam/gameparam.parambnd.dcx",
                     "paramdef/paramdef.paramdefbnd.dcx",
                     "map/MapStudio/m24_01_00_00.msb.dcx",
                     "event/m21_00_00_00.emevd.dcx", "event/m24_01_00_00.emevd.dcx",
                     "msg/engus/item.msgbnd.dcx"):
        path = root / "dvdroot_ps4" / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"synthetic source")
    return root / "dvdroot_ps4"


def snapshot(root: Path) -> dict[str, bytes]:
    return {str(path): path.read_bytes() for path in root.rglob("*") if path.is_file()}


class InspectCommandTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name).resolve()
        self.package = self.root / "package"

    def inspect(self, game: Path, *options: str) -> tuple[dict, str]:
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            result = standalone_entry.main(["inspect", "--game-root", str(game), *options],
                                           package_root=self.package)
        self.assertEqual(0, result)
        return json.loads(printed.getvalue()), printed.getvalue()

    def test_cusa00900_is_read_only_sanitized_and_profiled_untested(self):
        game = make_sfo_game(self.root / "private-user-directory" / "CUSA00900", "CUSA00900")
        before = snapshot(self.root)
        report, text = self.inspect(game, "--no-dlc-gear")
        self.assertEqual(before, snapshot(self.root))
        self.assertNotIn("private-user-directory", text)
        self.assertNotIn(str(self.root), text)
        self.assertEqual("CUSA00900", report["observed_identity"]["serial"])
        self.assertEqual("01.09", report["observed_identity"]["effective_app_version"])
        comparison = report["profile_comparison"]
        self.assertEqual("bb-standalone-CUSA00900-01.09-r1", comparison["profile_revision"])
        self.assertFalse(comparison["gameplay_tested"])
        self.assertNotIn("CUSA00900 01.09 has no validated standalone profile", report["failures"])
        # No bundled writer in this fake package: the native comparison says so.
        self.assertEqual("unavailable", report["native_item_contract"]["status"])

    def test_cusa03173_reports_the_shipped_profile(self):
        game = make_sfo_game(self.root / "CUSA03173")
        report, _text = self.inspect(game)
        comparison = report["profile_comparison"]
        self.assertEqual("bb-standalone-CUSA03173-01.09-r2", comparison["profile_revision"])
        self.assertEqual(["dlc", "enemies", "expanded_coverage", "items"],
                         comparison["supported_capabilities"])
        self.assertEqual(0, len(report["failures"]), report["failures"])
        self.assertEqual("base", report["sources"][
            "dvdroot_ps4/param/gameparam/gameparam.parambnd.dcx"]["layer"])

    def build(self, game: Path, *options: str):
        tools = self.package / "tools"
        tools.mkdir(parents=True, exist_ok=True)
        from tools.bb_standalone_app.pipeline import ITEM_WRITER_NAME, ENEMY_WRITER_NAME
        for name in (ITEM_WRITER_NAME, ENEMY_WRITER_NAME):
            (tools / name).write_bytes(b"writer")
        output = self.root / "out" / "overlay"
        with patch("tools.export_standalone_mod.validate_overlay"), \
                patch("tools.build_standalone_randomizer.build",
                      return_value={"files": [{}]}) as build, \
                contextlib.redirect_stdout(io.StringIO()):
            standalone_entry.main(["build", "--game-root", str(game.parent), "--seed", "s",
                                   "--output", str(output), *options], package_root=self.package)
        return build, output

    def test_cusa00900_good_boss_pool_checks_required_files_before_building(self):
        game = make_sfo_game(self.root / "CUSA00900", "CUSA00900")
        from tools.bb_standalone_app.install import MissingGameFiles

        with self.assertRaises(MissingGameFiles) as error:
            self.build(game, "--no-randomize-items", "--randomize-bosses", "--boss-pool", "good")
        self.assertTrue(error.exception.missing)
        self.assertTrue(any("map/MapStudio" in name for name in error.exception.missing))
        self.assertFalse((self.root / "out").exists())

    def test_reviewed_boss_pool_is_allowed_for_both_releases(self):
        from tools.bb_standalone_app.install import GameFolders
        from tools.bb_standalone_app.pipeline import SetupError, require_boss_pool_support

        for serial in ("CUSA03173", "CUSA00900"):
            folders = GameFolders(base=self.root, patch=None, version_source="test", serial=serial)
            require_boss_pool_support(folders, True, "reviewed")
        for serial in ("CUSA03173", "CUSA00900"):
            require_boss_pool_support(GameFolders(self.root, None, "test", serial), True, "good")
            require_boss_pool_support(GameFolders(self.root, None, "test", serial), True,
                                      "custom", ("abhorrent-beast", "ludwig"))
        with self.assertRaisesRegex(SetupError, "unsupported release CUSA99999"):
            require_boss_pool_support(GameFolders(self.root, None, "test", "CUSA99999"), True,
                                      "custom", ("abhorrent-beast", "ludwig"))
        require_boss_pool_support(GameFolders(self.root, None, "test", "CUSA00900"), True,
                                  "custom", ("ludwig", "rom"))

    def test_cusa00900_item_build_reaches_the_builder(self):
        game = make_sfo_game(self.root / "CUSA00900", "CUSA00900")
        build, output = self.build(game)
        build.assert_called_once()
        config = build.call_args.args[0]
        self.assertEqual(output, config.output)
        self.assertEqual(game / "param/gameparam/gameparam.parambnd.dcx", config.gameparam)

    def test_help_lists_inspect(self):
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            self.assertEqual(0, standalone_entry.main(["--help"], package_root=self.package))
        self.assertIn("inspect", printed.getvalue())


if __name__ == "__main__":
    unittest.main()
