import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.test_tiers import private_inputs, preflight, select, flatten, select_environment


class TestTierTests(unittest.TestCase):
    def test_selection_preserves_every_test_in_exactly_one_tier(self):
        class Mixed(unittest.TestCase):
            def test_public(self):
                pass

            @private_inputs
            def test_private(self):
                pass

        @private_inputs
        class Private(unittest.TestCase):
            def test_another(self):
                pass

        suite = unittest.TestSuite((unittest.defaultTestLoader.loadTestsFromTestCase(Mixed),
                                    unittest.defaultTestLoader.loadTestsFromTestCase(Private)))
        public, public_excluded = select(suite, "public")
        private, private_excluded = select(suite, "private")
        public_ids = {t.id() for t in flatten(public)}
        private_ids = {t.id() for t in flatten(private)}
        self.assertEqual(len(public_ids), 1)
        self.assertEqual(len(private_ids), 2)
        self.assertEqual(public_ids | private_ids, {t.id() for t in flatten(suite)})
        self.assertEqual(set(public_excluded), private_ids)
        self.assertEqual(set(private_excluded), public_ids)
        self.assertFalse(public_ids & private_ids)

    def test_environment_partition_has_complete_disjoint_coverage(self):
        class Cases(unittest.TestCase):
            def test_shared(self): pass
            def test_ap(self): pass
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(Cases)
        ids = {test.id() for test in flatten(suite)}
        with tempfile.TemporaryDirectory() as directory:
            manifest = Path(directory) / "selection.txt"
            manifest.write_text(next(test_id for test_id in ids if test_id.endswith("test_ap")))
            shared, shared_excluded = select_environment(suite, "shared", manifest)
            ap, ap_excluded = select_environment(suite, "ap", manifest)
        shared_ids = {test.id() for test in flatten(shared)}
        ap_ids = {test.id() for test in flatten(ap)}
        self.assertFalse(shared_ids & ap_ids)
        self.assertEqual(shared_ids | ap_ids, ids)
        self.assertEqual(set(shared_excluded), ap_ids)
        self.assertEqual(set(ap_excluded), shared_ids)

    def test_environment_selection_rejects_stale_duplicate_and_unknown_metadata(self):
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestTierTests)
        with tempfile.TemporaryDirectory() as directory:
            manifest = Path(directory) / "selection.txt"
            for content, message in (("unknown.test", "did not name collected"),
                                     ("same\nsame", "duplicate"), ("# empty", "empty")):
                manifest.write_text(content)
                with self.assertRaisesRegex(ValueError, message):
                    select_environment(suite, "shared", manifest)
            with self.assertRaisesRegex(ValueError, "Unknown test environment"):
                select_environment(suite, "typo", manifest)

    def test_empty_selection_fails(self):
        with self.assertRaisesRegex(ValueError, "No tests"):
            select(unittest.TestSuite(), "private")

    def test_public_preflight_refuses_present_private_fixture(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "research").mkdir()
            (root / "research/private-inputs-manifest.json").write_text(json.dumps(
                {"files": [{"path": "research/private.db"}]}), encoding="utf-8")
            private = root / "research/private.db"
            private.write_bytes(b"private")
            with self.assertRaisesRegex(ValueError, "clean source export"):
                preflight(root, "public")
            private.unlink()
            preflight(root, "public")
            self.assertFalse(private.exists())

    def test_private_preflight_requires_complete_hash_verification(self):
        root = Path("fixture")
        with patch("tools.restore_private_inputs.restore", side_effect=ValueError("digest mismatch")) as verify:
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                preflight(root, "private")
            verify.assert_called_once_with(root, root, root / "research/private-inputs-manifest.json")


if __name__ == "__main__":
    unittest.main()
