from tools.test_tiers import private_inputs
import hashlib
import tempfile
import unittest
from pathlib import Path

from tools.bb_inputs import read_blob
from tools.bb_enemizer.boss_canary import event_blocks
from tools.bb_enemizer.good_boss_pool import GOOD_ARENAS
from tools.bb_enemizer.inventory import load_slots
from tools.bb_enemizer.late_donor_expansion import DESTINATIONS, recipes, patch_donor
from tools.bb_enemizer.late_donor_character_ffx import proof, PROOF_FILE, PROOF_SHA256
from tools.bb_enemizer.scaling import load_params
from tools.bb_enemizer.stable_arena_adapter import _text
from tools.build_boss_encounters import good_boss_routes

BUNDLE = Path(__file__).resolve().parents[1] / 'research/bb_inputs.db'


@private_inputs
class LateDonorExpansionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.recipes = tuple(recipes())
        with tempfile.TemporaryDirectory() as directory:
            inventory = Path(directory) / 'slots.tsv'
            inventory.write_bytes(read_blob(BUNDLE, 'mined/msb_enemies.tsv'))
            slots = load_slots(inventory, fixed_maps_only=False)
        npcs, effects = load_params(BUNDLE)
        cls.plans = {r.key: r.native_plan(slots, npcs, effects, 'late-admission') for r in cls.recipes}
        cls.patches = {r.key: r.patch(_text(r.arena.event_file), _text(r.donor.event_file)) for r in cls.recipes}

    def test_all_other_story_slots_are_eligible_without_identity_overrides(self):
        routes = good_boss_routes()
        self.assertEqual(27, len(self.recipes))
        self.assertEqual(368, len(routes))
        self.assertEqual(14, len(DESTINATIONS['orphan-of-kos']))
        self.assertEqual(13, len(DESTINATIONS['lady-maria']))
        for donor in DESTINATIONS:
            self.assertEqual(set(GOOD_ARENAS) - {donor}, {a for a, d in routes if d == donor})

    def test_receiving_completion_and_donor_health_labels_are_preserved(self):
        for recipe in self.recipes:
            with self.subTest(pair=recipe.key):
                before = event_blocks(_text(recipe.arena.event_file))
                after = event_blocks(self.patches[recipe.key])
                self.assertEqual(before[recipe.arena.completion_event], after[recipe.arena.completion_event])
                label = 453000 if recipe.donor.key == 'orphan-of-kos' else 452000
                self.assertIn(f', 0, {label})', after[recipe.arena.health_bar_event])

    def test_orphan_phase_and_support_follow_every_physical_state(self):
        for recipe in self.recipes[:14]:
            with self.subTest(pair=recipe.key):
                plan = self.plans[recipe.key]
                bindings = plan['primary_init_source_bindings']
                helpers = plan['boss_actor_additions']
                self.assertEqual(recipe.arena.destination_count, len(bindings))
                self.assertEqual(2 * recipe.arena.destination_count, len(helpers))
                self.assertEqual({'c4541', 'c4543'}, {r['source_archetype']['model_name'] for r in helpers})
                anchors = {r['destination_map']: r['destination_part'] for r in bindings}
                for helper in helpers:
                    self.assertEqual(anchors[helper['destination_map']], helper['destination_anchor_part'])
                self.assertIn(f'CreateReferredDamagePair({recipe.arena.actor}, 983000)', self.patches[recipe.key])
                self.assertIn('WaitFor(CharacterBackreadStatus(983000))', self.patches[recipe.key])
                self.assertIn(f'HPRatio({recipe.arena.actor}) < 0.5', self.patches[recipe.key])
                self.assertIn(f'WarpCharacterAndCopyFloor(983000, TargetEntityType.Character, {recipe.arena.actor}, 203, {recipe.arena.actor})',
                              self.patches[recipe.key])

    def test_character_roots_and_projectile_effects_have_complete_actor_bindings(self):
        for recipe in self.recipes:
            with self.subTest(pair=recipe.key):
                plan = self.plans[recipe.key]
                states = recipe.arena.destination_count
                orphan = recipe.donor.key == 'orphan-of-kos'
                self.assertEqual(3 if orphan else 1, len(plan['boss_character_ffx_requirements']))
                self.assertEqual((2 if orphan else 1) * states, len(plan['boss_character_ffx_bank_requirements']))
                self.assertEqual((3 if orphan else 1) * states, len(plan['boss_bullet_ffx_requirements']))
                self.assertEqual({recipe.arena.actor}, {b['destination_entity_id'] for b in plan['primary_init_source_bindings']})
                for delivery in plan['boss_character_ffx_bank_requirements']:
                    expected = proof()['characters'][delivery['source_character']]['bank_roots']
                    self.assertEqual(expected, delivery['roots'])

    def test_isolation_preserves_all_required_character_and_projectile_roots(self):
        isolated = []
        for plan in self.plans.values():
            for merge in plan['boss_ffx_merges']:
                if 'preserve_destination_effect_ids' in merge:
                    isolated.append(merge)
                    self.assertEqual(0, len(set(merge['required_effect_ids']) & set(merge['preserve_destination_effect_ids'])))
        self.assertEqual(5, len(isolated))

    def test_pinned_effect_proof_and_unreviewed_or_changed_sources_fail_closed(self):
        self.assertEqual(PROOF_SHA256, hashlib.sha256(PROOF_FILE.read_bytes()).hexdigest())
        self.assertEqual(46, len(proof()['characters']['c4520']['bank_roots']))
        self.assertEqual(4, len(proof()['characters']['c4541']['shared_global_roots']))
        with self.assertRaisesRegex(ValueError, 'receiving arena'):
            patch_donor('cleric-beast', 'lady-maria', '', '')
        recipe = self.recipes[0]
        with self.assertRaises(ValueError):
            recipe.patch(_text(recipe.arena.event_file), _text(recipe.donor.event_file).replace(
                '$Event(13604820,', '$Event(13604821,'))
