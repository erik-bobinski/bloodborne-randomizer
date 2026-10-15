import copy
import unittest

from tools.bb_enemizer.living_failures_effects import apply_living_failures_effect_delivery, EXCLUDED


class LivingFailuresEffectsTests(unittest.TestCase):
    def plan(self, destination='m28', pin='5bd699c3256482caa252964c553356e957ca0ec259480d090f0b0040bf3c0f6c'):
        return dict(boss_contract={'donor': 'living-failures'}, boss_ffx_merges=[dict(
            source_file='frpg_sfxbnd_m35.ffxbnd.dcx',
            source_sha256='fd656c4a23d3a45202e7d0a5aec1b4f3bea95f71d96af3d1b4b181bcf24b931e',
            destination_file='frpg_sfxbnd_'+destination+'.ffxbnd.dcx', destination_sha256=pin,
            required_effect_ids=[640320,640321,640322,640323,640324],
            policy='preserve_destination_union_source_v1')])

    def test_isolation_preserves_all_required_roots_and_is_repeatable(self):
        plan = self.plan()
        roots = list(plan['boss_ffx_merges'][0]['required_effect_ids'])
        apply_living_failures_effect_delivery(plan)
        merge, = plan['boss_ffx_merges']
        self.assertEqual(roots, merge['required_effect_ids'])
        self.assertEqual(EXCLUDED, merge['preserve_destination_effect_ids'])
        before = copy.deepcopy(plan)
        apply_living_failures_effect_delivery(plan)
        self.assertEqual(before, plan)

    def test_required_collision_root_and_provenance_drift_are_refused(self):
        plan = self.plan()
        plan['boss_ffx_merges'][0]['required_effect_ids'].append(626200)
        with self.assertRaisesRegex(ValueError, 'omit a required effect'):
            apply_living_failures_effect_delivery(plan)
        plan = self.plan(pin='0'*64)
        with self.assertRaisesRegex(ValueError, 'provenance drift'):
            apply_living_failures_effect_delivery(plan)

    def test_conflict_free_destination_keeps_whole_source_bank(self):
        plan = self.plan('m35', 'fd656c4a23d3a45202e7d0a5aec1b4f3bea95f71d96af3d1b4b181bcf24b931e')
        original = copy.deepcopy(plan['boss_ffx_merges'])
        apply_living_failures_effect_delivery(plan)
        self.assertEqual(original, plan['boss_ffx_merges'])
        self.assertFalse(plan['boss_contract']['living_failures_effect_limits']['literal_isolation_applied'])
