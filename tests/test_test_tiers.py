import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.test_tiers import private_inputs, preflight, select, flatten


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
