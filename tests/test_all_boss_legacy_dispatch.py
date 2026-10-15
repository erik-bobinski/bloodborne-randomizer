"""Protect the released 576c96e dispatch registry during broad admission."""
import hashlib
import json
import unittest

from tools.bb_enemizer.encounter_recipes import (
    LEGACY_SPECIAL_ROUTES, _registered_reusable_recipes, reusable_recipes,
)
from tools.build_boss_encounters import good_boss_routes


class LegacyDispatchTests(unittest.TestCase):
    def test_existing_reusable_adapter_identities_are_unchanged(self):
        # Computed independently from detached origin/main 576c96e, before
        # all-arena changes: every (arena, donor, adapter) in its registry.
        baseline = _registered_reusable_recipes()
        encoded = json.dumps(sorted((a, d, r.adapter) for (a, d), r in baseline.items()),
                             separators=(',', ':')).encode()
        self.assertEqual(265, len(baseline))
        self.assertEqual('b7df647df46f354293a4572f3eb0704fed9a1730313b0af209c24afcfb1190ff',
                         hashlib.sha256(encoded).hexdigest())
        expanded = reusable_recipes()
        for key, original in baseline.items():
            self.assertEqual(original.adapter, expanded[key].adapter)

    def test_original_direct_adapters_are_not_shadowed_by_transport(self):
        self.assertEqual(34, len(LEGACY_SPECIAL_ROUTES))
        self.assertFalse(LEGACY_SPECIAL_ROUTES & set(reusable_recipes()))
        self.assertLessEqual(LEGACY_SPECIAL_ROUTES, good_boss_routes())
        self.assertEqual(660, len(good_boss_routes()))


if __name__ == '__main__':
    unittest.main()
