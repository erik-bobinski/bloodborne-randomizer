import copy
import unittest

from tools.bb_enemizer.bullet_ffx import apply_bullet_effect_delivery
from tools.bb_enemizer.one_reborn_character_ffx import character_ffx_plan, apply_character_effect_delivery
from tests.test_one_reborn_character_ffx import actors


class OneRebornSubareaTests(unittest.TestCase):
    def plan(self):
        bindings = actors()
        npcs = {'c5070': 507000, 'c5071': 507100, 'c5072': 507200, 'c1050': 105810}
        for actor in bindings:
            actor['source_archetype']['npc_param_id'] = npcs[actor['source_archetype']['model_name']]
        plan = dict(boss_contract={'donor': 'the-one-reborn'},
                    primary_init_source_bindings=bindings, boss_actor_additions=[])
        plan.update(character_ffx_plan(bindings, 'cleric-beast'))
        # Reproduce the generic new-route retarget that originally hit 610502.
        for row in plan['boss_ffx_merges']:
            row.update(destination_file='frpg_sfxbnd_m24.ffxbnd.dcx',
                       destination_sha256='56103cdfe6b3f9298a32fc515be67c6117f555ae69cb87a8cbbb8bcba2abac99')
        errors = apply_bullet_effect_delivery(plan)
        self.assertIsInstance(errors, list)
        self.assertFalse(errors)
        self.assertEqual(27, len(plan['boss_bullet_ffx_requirements']))
        return plan

    def test_gascoigne_subarea_preserves_every_character_and_projectile_root(self):
        plan = self.plan()
        required = set(plan['boss_ffx_merges'][0]['required_effect_ids'])
        requirements = copy.deepcopy(plan['boss_character_ffx_requirements'])
        apply_character_effect_delivery(plan, 'father-gascoigne')
        merge, = plan['boss_ffx_merges']
        self.assertEqual('frpg_sfxbnd_m24_01.ffxbnd.dcx', merge['destination_file'])
        self.assertEqual(required, set(merge['required_effect_ids']))
        self.assertIn(610502, required)
        self.assertIn(610516, required)
        self.assertIn(650721, required)
        self.assertNotIn('preserve_destination_effect_ids', merge)
        self.assertEqual(requirements, plan['boss_character_ffx_requirements'])
        for key in ('boss_character_ffx_bank_requirements', 'boss_bullet_ffx_requirements'):
            self.assertTrue(plan[key])
            self.assertEqual({'frpg_sfxbnd_m24_01.ffxbnd.dcx'},
                             {r['destination_ffx_file'] for r in plan[key]})

    def test_repeat_projectile_finalization_retains_pinned_subarea(self):
        plan = self.plan()
        apply_character_effect_delivery(plan, 'father-gascoigne')
        before = copy.deepcopy(plan)
        errors = apply_bullet_effect_delivery(plan)
        self.assertIsInstance(errors, list)
        self.assertFalse(errors)
        self.assertEqual(before, plan)

    def test_unrelated_subarea_and_forged_pin_are_refused(self):
        plan = self.plan()
        apply_character_effect_delivery(plan, 'father-gascoigne')
        plan['primary_init_source_bindings'][0]['destination_map'] = 'm24_02_00_00'
        with self.assertRaisesRegex(ValueError, 'does not match actor map'):
            apply_bullet_effect_delivery(plan)
        plan = self.plan()
        apply_character_effect_delivery(plan, 'father-gascoigne')
        plan['one_reborn_effect_delivery']['destination_sha256'] = '0'*64
        with self.assertRaisesRegex(ValueError, 'provenance drift'):
            apply_bullet_effect_delivery(plan)


if __name__ == '__main__':
    unittest.main()
