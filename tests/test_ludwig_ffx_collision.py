import copy
import unittest

from tools.bb_enemizer.boss_pool import combine_native_plans
from tools.bb_enemizer.ludwig_ffx_collision import (
    DESTINATION_SHA, POLICY, PRESERVED_EFFECTS, SOURCE_SHA,
    apply_ludwig_ffx_collision_policy,
)
from tools.build_boss_encounters import FfxCompatibilityError, ffx_policy_conflicts


def plan(model='c4510', npc=451000):
    return {'primary_init_source_bindings': [{'source_map': 'm34_00_00_00',
        'source_archetype': {'model_name': model, 'npc_param_id': npc}}],
        'boss_ffx_merges': [{'source_file': 'frpg_sfxbnd_m34.ffxbnd.dcx',
            'source_sha256': SOURCE_SHA, 'destination_file': 'frpg_sfxbnd_m23.ffxbnd.dcx',
            'destination_sha256': DESTINATION_SHA, 'required_effect_ids': [645114],
            'policy': 'preserve_destination_union_source_v1'}]}


class LudwigFfxCollisionTests(unittest.TestCase):
    def test_pinned_ludwig_policy_preserves_roots_and_survives_composition(self):
        ludwig = plan()
        apply_ludwig_ffx_collision_policy(ludwig)
        row = ludwig['boss_ffx_merges'][0]
        self.assertEqual(POLICY, row['policy'])
        self.assertEqual(PRESERVED_EFFECTS, row['preserve_destination_effect_ids'])
        self.assertEqual([645114], row['required_effect_ids'])
        combined = combine_native_plans('isolation', [dict(ludwig, swaps=[], boss_contract={},
            format='bb-enemizer-plan-v2', seed='isolation', dry_run=True,
            scaling={'enabled': False, 'mechanism': 'inferred_static_npc_clone_sp_effect',
                     'changes': [], 'skips': [], 'change_count': 0, 'skip_count': 0})])
        self.assertEqual([row], combined['boss_ffx_merges'])

    def test_unrelated_banks_unchanged_and_unsafe_proofs_rejected(self):
        other = plan()
        other['boss_ffx_merges'][0]['destination_file'] = 'frpg_sfxbnd_m24.ffxbnd.dcx'
        before = copy.deepcopy(other)
        apply_ludwig_ffx_collision_policy(other)
        self.assertEqual(before, other)
        for mutation in ('actor', 'source_hash', 'destination_hash', 'root'):
            with self.subTest(mutation=mutation):
                unsafe = plan()
                if mutation == 'actor':
                    unsafe['primary_init_source_bindings'][0]['source_archetype']['model_name'] = 'c2090'
                elif mutation == 'root':
                    unsafe['boss_ffx_merges'][0]['required_effect_ids'].append(620900)
                else:
                    unsafe['boss_ffx_merges'][0][mutation.replace('_hash', '_sha256')] = '0' * 64
                with self.assertRaises(ValueError):
                    apply_ludwig_ffx_collision_policy(unsafe)

    def test_routes_disagreeing_on_a_bank_policy_report_a_rerollable_conflict(self):
        ludwig = plan()
        apply_ludwig_ffx_collision_policy(ludwig)
        laurence = plan('c4500', 450000)
        routes = [('blood-starved-beast', 'ludwig'), ('darkbeast-paarl', 'laurence')]
        conflicts, combinations = ffx_policy_conflicts(routes, [ludwig, laurence])
        self.assertEqual(1, len(conflicts))
        self.assertEqual({frozenset(routes)}, combinations)
        self.assertIn('merge policy', str(FfxCompatibilityError(conflicts, combinations)))
        self.assertEqual(([], set()), ffx_policy_conflicts(routes[:1], [ludwig]))


if __name__ == '__main__':
    unittest.main()
