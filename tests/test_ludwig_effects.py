import unittest
from tools.test_tiers import private_inputs
from pathlib import Path

from tools.bb_enemizer.ludwig_effects import apply_ludwig_effect_delivery
from tools.bb_enemizer.scaling import load_params


class LudwigEffectsTests(unittest.TestCase):
    def test_all_eight_destinations_deliver_both_phase_projectiles(self):
        maps = ['m24_01_00_00', 'm23_00_00_00', 'm23_00_00_00',
                'm24_00_00_00', 'm33_00_00_00', 'm24_02_00_00',
                'm27_00_00_00', 'm36_00_00_00']
        for dest in maps:
            with self.subTest(destination=dest):
                actors = [dict(source_map='m34_00_00_00', source_part=f'c4510_{i}',
                    source_entity_id=3400800+i, destination_map=dest,
                    destination_part=f'ludwig_{i}', destination_entity_id=980000+i,
                    source_archetype=dict(model_name='c4510', npc_param_id=451000+i))
                    for i in range(2)]
                plan = dict(primary_init_source_bindings=actors)
                apply_ludwig_effect_delivery(plan)
                self.assertEqual(2, len(plan['boss_bullet_ffx_requirements']))
                row = plan['boss_ffx_merges'][0]
                self.assertTrue({645114, 645151, 645152} <= set(row['required_effect_ids']))
                self.assertEqual('frpg_sfxbnd_m34.ffxbnd.dcx', row['source_file'])
                if dest.startswith('m23'):
                    self.assertEqual('ludwig_m34_m23_preserve_bsb_literal_isolation_v1', row['policy'])

    @private_inputs
    def test_hidden_body_masks_match_native_holy_blade(self):
        npcs, _ = load_params(Path(__file__).resolve().parents[1] / 'research/bb_inputs.db')
        masks = {i for i in range(32) if int(npcs[451001][f'modelDispMask{i}'])}
        self.assertEqual({1, 11}, masks)

    def test_special_arena_plans_declare_the_transition_effect_event(self):
        for arena, dest, event in [('shadows-of-yharnam', 'm27_00_00_00', 12704964),
                                   ('orphan-of-kos', 'm36_00_00_00', 13604962)]:
            actors = [dict(source_map='m34_00_00_00', source_part=f'c4510_{i}',
                source_entity_id=3400800+i, destination_map=dest,
                destination_part=f'ludwig_{i}', destination_entity_id=980000+i,
                source_archetype=dict(model_name='c4510', npc_param_id=451000+i))
                for i in range(2)]
            plan = dict(primary_init_source_bindings=actors, boss_contract={'arena': arena})
            apply_ludwig_effect_delivery(plan)
            row, = plan['boss_emevd_ffx_requirements']
            self.assertEqual(event, row['destination_event_id'])
            self.assertEqual(16, row['occurrence_count'])
            self.assertEqual(645114, row['effect_id'])


if __name__ == '__main__':
    unittest.main()
