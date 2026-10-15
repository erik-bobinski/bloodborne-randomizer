import tempfile
from tools.test_tiers import private_inputs
import unittest
from pathlib import Path

from tools.bb_inputs import DEFAULT_BUNDLE, read_blob
from tools.bb_enemizer.inventory import load_slots
from tools.bb_enemizer.scaling import load_params
from tools.bb_enemizer.chalice_recipes import chalice_recipes
from tools.bb_enemizer.encounter_recipes import reusable_recipes


@private_inputs
class AllBossEffectRetargetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as directory:
            inventory = Path(directory) / 'slots.tsv'
            inventory.write_bytes(read_blob(DEFAULT_BUNDLE, 'mined/msb_enemies.tsv'))
            cls.slots = load_slots(inventory, fixed_maps_only=False)
        cls.npcs, cls.effects = load_params(DEFAULT_BUNDLE)
        cls.recipes = {**reusable_recipes(), **chalice_recipes()}

    def plan(self, pair):
        return self.recipes[pair].native_plan(self.slots, self.npcs, self.effects, 'effect-retarget')

    def test_chalice_delivery_matches_every_receiving_actor(self):
        for pair in [('living-failures', 'bloodletting-beast'),
                     ('vicar-amelia', 'abhorrent-beast')]:
            with self.subTest(pair=pair):
                plan = self.plan(pair)
                actors = {(a['source_map'], a['source_part'], a['source_entity_id'],
                           a['destination_map'], a['destination_part'], a['destination_entity_id'])
                          for a in plan['primary_init_source_bindings']}
                rows = plan['boss_character_ffx_bank_requirements']
                self.assertTrue(rows)
                for row in rows:
                    self.assertIn(tuple(row[key] for key in ('source_map', 'source_part', 'source_entity_id',
                        'destination_map', 'destination_part', 'destination_entity_id')), actors)
                required = {r['witness']['effect_id'] for row in rows for r in row['roots']}
                delivered = {effect for merge in plan['boss_ffx_merges'] for effect in merge['required_effect_ids']}
                self.assertLessEqual(required, delivered)

    def test_laurence_projectile_witness_follows_gascoigne_receiver(self):
        plan = self.plan(('father-gascoigne', 'laurence'))
        self.assertTrue(plan['boss_ffx_merges'])
        for row in plan['boss_ffx_merges']:
            self.assertTrue(row['destination_file'].startswith('frpg_sfxbnd_m24'))
        actors = {(a['destination_map'], a['destination_part'], a['destination_entity_id'])
                  for a in plan['primary_init_source_bindings']}
        for row in plan.get('boss_bullet_ffx_requirements', []):
            self.assertIn(tuple(row[k] for k in ('destination_map', 'destination_part', 'destination_entity_id')), actors)
        self.assertEqual(len(actors), len(plan['boss_bullet_ffx_requirements']))

    def test_celestial_tae_roster_contains_only_materialized_source_states(self):
        plan = self.plan(('ludwig', 'celestial-emissary'))
        actors = [*plan['primary_init_source_bindings'], *plan['boss_actor_additions']]
        identities = {(a['source_map'], a['source_part'], a['source_entity_id']) for a in actors}
        requirements = plan['boss_character_ffx_requirements']
        self.assertTrue(requirements)
        for row in requirements:
            self.assertIn((row['source_map'], row['source_part'], row['source_entity_id']), identities)
        models = {row['source_character'] for row in requirements}
        declared = {(r['source_map'], r['source_part'], r['source_entity_id']) for r in requirements}
        self.assertLessEqual({(a['source_map'], a['source_part'], a['source_entity_id'])
                             for a in actors if a['source_archetype']['model_name'] in models}, declared)


if __name__ == '__main__':
    unittest.main()
