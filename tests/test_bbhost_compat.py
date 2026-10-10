"""Composition gates: stock bbhost, changed inputs and online play fail closed."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tools import bbhost_compat


IDENTITY = "a" * 64
RECEIPT = "b" * 64


def fake_overlay(source_hashes=None):
    return SimpleNamespace(
        payload=[SimpleNamespace(path="dvdroot_ps4/map/MapStudio/m24_01_00_00.msb.dcx")],
        identity={"runtime": "bbhost", "options": {"bosses": {"enabled": True}},
                  "source_hashes": source_hashes or {}},
        identity_sha256=IDENTITY, receipt_sha256=RECEIPT)


class BBHostCompatibilityTests(unittest.TestCase):
    def test_preflight_requires_bbhost_identity_and_reports_collision(self):
        overlay = fake_overlay()
        with patch.object(bbhost_compat, "validate_overlay", return_value=overlay):
            report = bbhost_compat.preflight(Path("unused"))
            self.assertEqual(len(report["map_files"]), 1)
            self.assertEqual(report["overlay_identity_sha256"], IDENTITY)
            self.assertFalse(report["stock_bbhost_composition"])
            self.assertFalse(report["online_supported"])
            overlay.identity["runtime"] = "shadps4"
            with self.assertRaisesRegex(ValueError, "bbhost runtime"):
                bbhost_compat.preflight(Path("unused"))

    def test_probe_rejects_stock_or_wrong_capability(self):
        with tempfile.TemporaryDirectory() as root:
            exe = Path(root) / "bbhost.exe"
            exe.write_bytes(b"test")
            with patch.object(bbhost_compat.subprocess, "run", return_value=SimpleNamespace(
                    returncode=0, stdout="bbhost stock\n")):
                self.assertFalse(bbhost_compat.probe_binary(exe))
            with patch.object(bbhost_compat.subprocess, "run", return_value=SimpleNamespace(
                    returncode=0, stdout=bbhost_compat.CAPABILITY + "\n")):
                self.assertTrue(bbhost_compat.probe_binary(exe))

    def test_profile_reuses_saves_and_rejects_category_tamper(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            game = root / "game"
            (game / "dvdroot_ps4").mkdir(parents=True)
            source = game / "dvdroot_ps4" / "sample.bin"
            source.write_bytes(b"source")
            overlay = root / "overlay"
            overlay.mkdir()
            work = root / "work"
            work.mkdir()
            eboot = root / "eboot.elf"
            eboot.write_bytes(b"test eboot")
            exe = root / "bbhost.exe"
            exe.write_bytes(b"test host")
            identity = fake_overlay({"dvdroot_ps4/sample.bin": bbhost_compat._sha256_file(source)})
            with patch.object(bbhost_compat, "probe_binary", return_value=True), patch.object(
                    bbhost_compat, "validate_overlay", return_value=identity), patch.object(
                    bbhost_compat, "resolve_game_folder", return_value=SimpleNamespace(base=game, patch=None)), patch.object(
                    bbhost_compat, "EBOOT_SHA256", bbhost_compat._sha256_file(eboot)):
                first = bbhost_compat.prepare_offline_run(overlay, game, eboot, exe, work)
                data = Path(first["data_root"])
                data.mkdir()
                (data / "save-marker").write_text("saved", encoding="utf-8")
                second = bbhost_compat.prepare_offline_run(overlay, game, eboot, exe, work)
                self.assertEqual(first["config_path"], second["config_path"])
                self.assertEqual((Path(second["data_root"]) / "save-marker").read_text(), "saved")
                rebuilt = root / "overlay-new-path"
                rebuilt.mkdir()
                third = bbhost_compat.prepare_offline_run(rebuilt, game, eboot, exe, work)
                self.assertEqual(third["config_path"], first["config_path"])
                self.assertEqual(Path(third["overlay_root"]), overlay)
                self.assertEqual((Path(third["data_root"]) / "save-marker").read_text(), "saved")
                self.assertEqual(first["env"]["BBHOST_COMPOSE_SEED"], "bbap-" + IDENTITY[:32])
                config = Path(first["config_path"])
                first_content = config.read_text(encoding="utf-8")
                self.assertIn("items = false", config.read_text())
                self.assertIn('enemy_from = "same area"', config.read_text())
                source.write_bytes(b"changed source")
                with self.assertRaisesRegex(ValueError, "differs from standalone"):
                    bbhost_compat.offline_launch_spec(exe, config, overlay)
                source.write_bytes(b"source")
                config.write_text(config.read_text().replace("items = false", "items = true"))
                with self.assertRaisesRegex(ValueError, "profile.*match"):
                    bbhost_compat.prepare_offline_run(overlay, game, eboot, exe, work)
                self.assertEqual((data / "save-marker").read_text(), "saved")
                config.write_text(first_content, encoding="utf-8")
                receipt_path = config.parent / bbhost_compat.PROFILE_RECEIPT
                receipt_path.write_text(receipt_path.read_text().replace(RECEIPT, "c" * 64))
                with self.assertRaisesRegex(ValueError, "profile.*match"):
                    bbhost_compat.prepare_offline_run(overlay, game, eboot, exe, work)
                with patch.object(bbhost_compat, "probe_binary", return_value=False):
                    with self.assertRaisesRegex(ValueError, "lacks.*capability"):
                        bbhost_compat.prepare_offline_run(overlay, game, eboot, exe, work)

    def test_rejects_separate_update_and_mismatched_game_source(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            game = root / "game"
            (game / "dvdroot_ps4").mkdir(parents=True)
            bad = SimpleNamespace(base=game, patch=root / "game-UPDATE")
            with patch.object(bbhost_compat, "resolve_game_folder", return_value=bad), patch.object(
                    bbhost_compat, "EBOOT_SHA256", bbhost_compat._sha256_file(Path(__file__))):
                with self.assertRaisesRegex(ValueError, "merged 1.09"):
                    bbhost_compat.prepare_offline_run(game, game, Path(__file__), Path(__file__), root)
            with self.assertRaisesRegex(ValueError, "differs from standalone"):
                bbhost_compat._verify_game_sources(game, {"dvdroot_ps4/missing.bin": "0" * 64})

    def test_vendored_patch_has_fixed_options_and_offline_gate(self):
        source = Path(__file__).parents[1] / "packaging" / "bbhost-070c4d-offline-composition.patch"
        patch_text = source.read_text(encoding="utf-8")
        self.assertIn('+        g_items = g_shops = g_chalices = false;', patch_text)
        self.assertIn('+        g_enemy_anywhere = false;', patch_text)
        self.assertIn('+        g_enemy_even = true;', patch_text)
        self.assertIn('+        g_enemy_bosses = 0;', patch_text)
        self.assertIn('+        if (const char* seed = std::getenv("BBHOST_COMPOSE_SEED"))', patch_text)
        self.assertIn('CURLE_COULDNT_CONNECT : curl_easy_perform(c)', patch_text)


if __name__ == "__main__":
    unittest.main()
