"""BBPort export contracts, including its automatic-enable library layout."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from test_standalone_mod_export import make_overlay
from tools.bb_standalone_app import install, settings
from tools.bb_standalone_app.pipeline import RandomizerRequest
from tools.export_standalone_mod import export_directory, export_zip, verify_export


class BBPortTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.overlay = make_overlay(self.root, runtime="bbport")
        self.mods = self.root / "port" / "custom-library"
        self.mods.mkdir(parents=True)
        self.receipts = self.root / "receipts"
        self.receipts.mkdir()

    def test_export_payload_is_wrapped_for_loader_and_receipts_stay_outside(self):
        result = export_directory(self.overlay, mods_root=self.mods, receipt_root=self.receipts)
        document = verify_export(result.package_path, result.receipt_path, overlay_root=self.overlay)
        self.assertEqual("BBPort", document["installation"]["manager"])
        self.assertIn("automatically", document["installation"]["activation"])
        self.assertEqual({"dvdroot_ps4"}, {p.name for p in result.package_path.iterdir()})
        self.assertTrue((result.package_path / "dvdroot_ps4/param/gameparam/gameparam.parambnd.dcx").is_file())
        with self.assertRaisesRegex(ValueError, "refusing to overwrite"):
            export_directory(self.overlay, mods_root=self.mods, receipt_root=self.receipts)
        (result.package_path / "dvdroot_ps4/param/gameparam/gameparam.parambnd.dcx").write_bytes(b"drift")
        with self.assertRaisesRegex(ValueError, "drifted"):
            verify_export(result.package_path, result.receipt_path)

    def test_zip_keeps_bbport_identity_and_rejects_forged_manager(self):
        result = export_zip(self.overlay, zip_root=self.mods.parent, receipt_root=self.receipts)
        document = verify_export(result.package_path, result.receipt_path, overlay_root=self.overlay)
        self.assertEqual("bbport", document["runtime"])
        document["installation"]["manager"] = "BBLauncher"
        result.receipt_path.write_text(json.dumps(document), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "installation metadata"):
            verify_export(result.package_path, result.receipt_path)

    def test_bbport_and_bblauncher_folders_remain_separate_across_settings_reload(self):
        original = settings.AppSettings(runtime="bbport", mods_folder="launcher/Mods",
                                        bbport_mods_folder=str(self.mods))
        path = self.root / "settings.json"
        settings.save_settings(path, original)
        loaded = settings.load_settings(path)
        self.assertEqual(original, loaded)
        self.assertEqual(str(self.mods), RandomizerRequest.from_settings(loaded, seed="test").mods_folder)
        self.assertEqual(self.mods, install.resolve_bbport_mods_folder(self.mods))
        with self.assertRaisesRegex(install.SetupError, "not BBLauncher's Mods"):
            install.resolve_mods_folder(self.mods)

    def test_rejects_game_roots_active_library_and_receipts_inside_library(self):
        with self.assertRaisesRegex(ValueError, "receipts must stay outside"):
            export_directory(self.overlay, mods_root=self.mods, receipt_root=self.mods)
        (self.mods / "dvdroot_ps4").mkdir()
        with self.assertRaisesRegex(install.SetupError, "separate from the game"):
            install.resolve_bbport_mods_folder(self.mods)
        active = self.root / install.ACTIVE_MODS_DIR_NAME
        active.mkdir()
        with self.assertRaises(install.SetupError):
            install.resolve_bbport_mods_folder(active)
        with self.assertRaisesRegex(ValueError, "separate from the game"):
            export_directory(self.overlay, mods_root=self.mods, receipt_root=self.receipts)


if __name__ == "__main__":
    unittest.main()
