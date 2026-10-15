import copy
import unittest
from unittest.mock import patch

from tools.bb_enemizer import chalice_character_ffx as ffx
from tools.bb_enemizer.good_boss_pool import GOOD_ARENAS


class ChaliceCharacterFullBankTests(unittest.TestCase):
    def actor(self, arena, character):
        bank = ffx._proof()['destinations'][arena]['bank']
        return dict(source_map='m29_01_11_00', source_part=character+'_0000',
                    source_entity_id=2900800, source_archetype={'model_name': character},
                    destination_map=bank+'_00_00', destination_part='bank_test',
                    destination_entity_id=2400800)

    def test_all_seven_character_closures_preserve_roots_in_all_story_arenas(self):
        proof = ffx._proof()
        self.assertEqual(set(GOOD_ARENAS), set(proof['destinations']))
        self.assertEqual(7, len(proof['characters']))
        count = 0
        for arena in GOOD_ARENAS:
            for character, template in proof['characters'].items():
                with self.subTest(arena=arena, character=character):
                    self.assertTrue(ffx.supports_character(arena, character))
                    plan = ffx.character_ffx_plan(self.actor(arena, character), arena)
                    expected = {r['witness']['effect_id'] for rows in template['bank_roots'].values() for r in rows}
                    delivered = {r['witness']['effect_id'] for bank in plan['boss_character_ffx_bank_requirements'] for r in bank['roots']}
                    self.assertEqual(expected, delivered)
                    self.assertTrue(plan['boss_ffx_merges'])
                    for merge in plan['boss_ffx_merges']:
                        self.assertTrue(merge['required_effect_ids'])
                        self.assertTrue(set(merge.get('preserve_destination_effect_ids', [])).isdisjoint(
                            merge['required_effect_ids']))
                    self.assertEqual('not-validated', plan['chalice_character_effect_limits']['runtime_bank_precedence'])
                    count += 1
        self.assertEqual(154, count)

    def test_abhorrent_amelia_keeps_required_roots_in_whole_area_bank(self):
        plan = ffx.character_ffx_plan(self.actor('vicar-amelia', 'c5040'), 'vicar-amelia')
        merge = next(m for m in plan['boss_ffx_merges'] if 'm29c' in m['source_file'])
        self.assertEqual('frpg_sfxbnd_m24.ffxbnd.dcx', merge['destination_file'])
        self.assertEqual('preserve_destination_union_source_v1', merge['policy'])
        self.assertNotIn('preserve_destination_effect_ids', merge)
        self.assertIn(650410, merge['required_effect_ids'])
        self.assertIn(650497, merge['required_effect_ids'])
        self.assertTrue(plan['chalice_character_effect_limits']['area_bank_delivery'])
        self.assertIn('runtime-unobserved', plan['chalice_character_effect_limits']['subarea_shadowing'])

    def test_original_required_root_isolation_is_still_refused(self):
        proof = copy.deepcopy(ffx._proof())
        proof['destinations']['vicar-amelia'].pop('character_bank_overrides')
        with patch.object(ffx, '_proof', return_value=proof):
            with self.assertRaisesRegex(ValueError, 'omit a required character effect'):
                ffx.character_ffx_plan(self.actor('vicar-amelia', 'c5040'), 'vicar-amelia')


if __name__ == '__main__':
    unittest.main()
