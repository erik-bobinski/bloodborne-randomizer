"""Every implemented donor must have an explicit nonnative receiving route."""
import unittest
from tools.test_tiers import private_inputs
import tempfile
from pathlib import Path
from tools import build_boss_encounters as builder
from tools.bb_enemizer.good_boss_pool import GOOD_ARENAS
from tools.bb_inputs import read_blob
from tools.bb_enemizer.inventory import load_slots
from tools.bb_enemizer.scaling import load_params


class AllBossMatrixTests(unittest.TestCase):
    def test_complete_matrix_has_no_identity_or_chalice_receiver_routes(self):
        expected = {(arena, donor) for arena in GOOD_ARENAS
                    for donor in builder.PACKAGES if arena != donor}
        self.assertEqual(22, len(GOOD_ARENAS))
        self.assertEqual(31, len(builder.PACKAGES))
        self.assertEqual(660, len(expected))
        self.assertEqual(expected, builder.good_boss_routes())
        self.assertEqual(682, len(expected) + len(GOOD_ARENAS))

    def test_new_adapters_declare_destination_owned_progression(self):
        recipes = {**builder.reusable_recipes(), **builder.chalice_recipes()}
        expanded = [recipe for recipe in recipes.values()
                    if recipe.adapter == 'all-boss-owner-admitted-v1']
        self.assertGreater(len(expanded), 0)
        for recipe in expanded:
            with self.subTest(pair=recipe.key):
                self.assertEqual('destination-arena', recipe.progression_owner)
                self.assertEqual('donor-source', recipe.combat_owner)
                self.assertNotEqual(*recipe.key)

    @private_inputs
    def test_transported_character_effect_delivery_binds_actual_receiver_actors(self):
        bundle = Path(builder.__file__).resolve().parents[1] / 'research/bb_inputs.db'
        with tempfile.TemporaryDirectory() as directory:
            inventory = Path(directory) / 'slots.tsv'
            inventory.write_bytes(read_blob(bundle, 'mined/msb_enemies.tsv'))
            slots = load_slots(inventory, fixed_maps_only=False)
        npcs, effects = load_params(bundle)
        recipes = {**builder.reusable_recipes(), **builder.chalice_recipes()}
        for pair in (('mergos-wet-nurse', 'orphan-of-kos'),
                     ('father-gascoigne', 'lady-maria'),
                     ('rom', 'lady-maria')):
            with self.subTest(pair=pair):
                recipe = recipes[pair]
                plan = recipe.native_plan(slots, npcs, effects, 'effect-binding-audit')
                actors = plan['primary_init_source_bindings'] + plan.get('boss_actor_additions', [])
                bindings = {(r['destination_map'], r['destination_part'], r['destination_entity_id'])
                            for r in actors}
                bank = 'frpg_sfxbnd_' + recipe.arena.event_file[:3] + '.ffxbnd.dcx'
                deliveries = plan.get('boss_character_ffx_bank_requirements', [])
                self.assertTrue(deliveries)
                for row in deliveries:
                    self.assertIn((row['destination_map'], row['destination_part'],
                                   row['destination_entity_id']), bindings)
                    self.assertEqual(bank, row['destination_ffx_file'])


if __name__ == '__main__':
    unittest.main()
