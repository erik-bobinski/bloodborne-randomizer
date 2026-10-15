from tools.test_tiers import private_inputs
import tempfile
import unittest
from pathlib import Path

from tools.bb_inputs import read_blob
from tools.bb_enemizer.boss_canary import event_blocks
from tools.bb_enemizer.dream_donor_expansion import DONORS, recipes, patch_donor
from tools.bb_enemizer.encounter_recipes import _baseline_reusable_recipes, reusable_recipes
from tools.bb_enemizer.good_boss_pool import GOOD_ARENAS
from tools.bb_enemizer.inventory import load_slots
from tools.bb_enemizer.scaling import load_params
from tools.bb_enemizer.stable_arena_adapter import _text
from tools.build_boss_encounters import good_boss_routes

BUNDLE = Path(__file__).resolve().parents[1] / 'research/bb_inputs.db'


@private_inputs
class DreamDonorExpansionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.recipes = tuple(recipes())
        with tempfile.TemporaryDirectory() as directory:
            inventory = Path(directory) / 'slots.tsv'
            inventory.write_bytes(read_blob(BUNDLE, 'mined/msb_enemies.tsv'))
            cls.slots = load_slots(inventory, fixed_maps_only=False)
        cls.npcs, cls.effects = load_params(BUNDLE)

    def test_both_donors_cover_every_nonidentity_story_slot(self):
        routes = good_boss_routes()
        self.assertEqual(26, len(self.recipes))
        self.assertEqual(660, len(routes))
        for donor in DONORS:
            self.assertEqual(set(GOOD_ARENAS) - {donor}, {a for a, d in routes if d == donor})

    def test_existing_adapters_and_native_dream_slots_are_retained(self):
        original = _baseline_reusable_recipes()
        current = reusable_recipes()
        retained = [key for key in original if key[1] in DONORS]
        self.assertEqual(12, len(retained))
        for key in retained:
            self.assertEqual(original[key].adapter, current[key].adapter)
            self.assertIs(original[key]._patch.__code__, current[key]._patch.__code__)
        from tools.bb_enemizer.gehrman_arena_contract import GEHRMAN_ARENA_CONTRACT as gehrman
        from tools.bb_enemizer.moon_arena_contract import MOON_ARENA_CONTRACT as moon
        self.assertEqual(gehrman.event_file, moon.event_file)
        self.assertNotEqual(gehrman.actor, moon.actor)
        self.assertNotEqual(gehrman.completion_event, moon.completion_event)

    def test_receiving_completion_and_donor_health_labels_are_preserved(self):
        for recipe in self.recipes:
            with self.subTest(pair=recipe.key):
                before = _text(recipe.arena.event_file)
                after = event_blocks(recipe.patch(before, _text(recipe.donor.event_file)))
                self.assertEqual(event_blocks(before)[recipe.arena.completion_event],
                                 after[recipe.arena.completion_event])
                label = 804000 if recipe.donor.key == 'gehrman' else 540000
                self.assertIn(f'DisplayBossHealthBar(Enabled, {recipe.arena.actor}, 0, {label})',
                              after[recipe.arena.health_bar_event])

    def test_native_states_effects_and_gehrman_phase_owner_are_materialized(self):
        for recipe in self.recipes:
            with self.subTest(pair=recipe.key):
                plan = recipe.native_plan(self.slots, self.npcs, self.effects, 'dream-admission')
                bindings = plan['primary_init_source_bindings']
                self.assertEqual(recipe.arena.destination_count, len(bindings))
                self.assertEqual({recipe.arena.actor}, {b['destination_entity_id'] for b in bindings})
                self.assertGreater(len(plan['boss_ffx_merges']), 0)
                if recipe.donor.key == 'gehrman':
                    owners = plan['boss_actor_additions']
                    self.assertEqual(recipe.arena.destination_count, len(owners))
                    self.assertEqual({'c9010'}, {row['source_archetype']['model_name'] for row in owners})
                    text = recipe.patch(_text(recipe.arena.event_file), _text(recipe.donor.event_file))
                    self.assertIn(f'HPRatio({recipe.arena.actor}) < 0.5', text)

    def test_unreviewed_receivers_and_source_drift_fail_closed(self):
        for donor in DONORS:
            with self.assertRaisesRegex(ValueError, 'receiving arena'):
                patch_donor('micolash', donor, '', '')
        recipe = self.recipes[0]
        with self.assertRaises(ValueError):
            recipe.patch(_text(recipe.arena.event_file), _text(recipe.donor.event_file).replace(
                '$Event(12104807,', '$Event(12104809,'))
