"""Read-only native comparisons use the existing reference bundle, no new dump."""
from __future__ import annotations

import json
from tools.test_tiers import private_inputs
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tools.bb_inputs import DEFAULT_BUNDLE, read_blob

# The reference archives come from private research inputs, never the package.
BUNDLE = Path(os.environ.get("BB_INPUTS_BUNDLE", DEFAULT_BUNDLE))
from tools.bb_standalone.catalog import CATALOG_PATH


@private_inputs
@unittest.skipUnless(os.environ.get("BB_STANDALONE_INSPECTOR"), "requires compiled native inspector")
class NativeInspectionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.gameparam = self.root / "gameparam.parambnd.dcx"
        self.paramdef = self.root / "paramdef.paramdefbnd.dcx"
        self.gameparam.write_bytes(read_blob(BUNDLE, "parambnd/gameparam.parambnd.dcx"))
        self.paramdef.write_bytes(read_blob(BUNDLE, "parambnd/paramdef.paramdefbnd.dcx"))
        self.catalog = self.root / "catalog.json"
        self.catalog.write_bytes(CATALOG_PATH.read_bytes())

    def inspect(self, options=None):
        before = {p.name: p.read_bytes() for p in self.root.iterdir()}
        writer = os.environ["BB_STANDALONE_INSPECTOR"]
        command = (["dotnet", "--roll-forward", "Major", writer]
                   if writer.endswith(".dll") else [writer])
        result = subprocess.run(command + ["--inspect-standalone", str(self.catalog),
            str(self.gameparam), str(self.paramdef), json.dumps(options or {})],
            capture_output=True, text=True, encoding="utf-8", check=True)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.root.iterdir()})
        self.assertNotIn(str(self.root), result.stdout)
        return json.loads(result.stdout)

    def test_reference_archive_matches_without_granting_runtime_support(self):
        report = self.inspect()
        self.assertTrue(report["item_contract_matches"], report["failures"][:5])
        self.assertGreater(report["checked_targets"], 100)
        self.assertFalse(report["award_routes_validated"])
        self.assertFalse(report["runtime_validated"])

    def test_all_catalog_options_match_reference(self):
        report = self.inspect({"include_dlc": True, "alternate_hypogean_gaol_routes": True,
                               "one_time_enemy_checks": True})
        self.assertTrue(report["item_contract_matches"], report["failures"][:5])

    def test_changed_reward_reports_exact_field(self):
        catalog = json.loads(self.catalog.read_text(encoding="utf-8"))
        entry = next(e for e in catalog["entries"] if e.get("targets") and not e.get("when"))
        entry["targets"][0]["source"]["quantity"] += 1
        self.catalog.write_text(json.dumps(catalog), encoding="utf-8")
        report = self.inspect()
        self.assertFalse(report["item_contract_matches"])
        self.assertTrue(any(f.get("field") == "quantity" for f in report["failures"]))

    def test_malformed_archive_has_sanitized_failure(self):
        self.gameparam.write_bytes(b"invalid archive")
        report = self.inspect()
        self.assertFalse(report["item_contract_matches"])
        self.assertEqual("unreadable_contract_input", report["failures"][0]["code"])


if __name__ == "__main__":
    unittest.main()
