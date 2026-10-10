from tools.test_tiers import private_inputs
from pathlib import Path
import tempfile
import unittest

from tools.bb_inputs import read_blob
from tools.bb_enemizer.boss_canary import event_blocks
from tools.bb_enemizer.bullet_ffx import apply_bullet_effect_delivery
from tools.bb_enemizer.inventory import load_slots
from tools.bb_enemizer.scaling import load_params
from tools.bb_enemizer.stable_arena_adapter import _text
from tools.bb_enemizer.stable_donor_expansion import BUNDLE
from tools.bb_enemizer.well_behaved_donors import recipes, patch_donor


@private_inputs
class WellBehavedDonorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.recipes = list(recipes())
        with tempfile.TemporaryDirectory() as directory:
            inventory = Path(directory) / 'slots.tsv'
            inventory.write_bytes(read_blob(BUNDLE, 'mined/msb_enemies.tsv'))
            cls.slots = load_slots(inventory, fixed_maps_only=False)
        cls.npcs, cls.effects = load_params(BUNDLE)

    def test_local_terminals_and_native_helpers_keep_ownership(self):
        proxies = {'rom': [], 'the-one-reborn': [2800803], 'shadows-of-yharnam': [2700801,2700802],
                   'living-failures': [3500850], 'celestial-emissary': [2420811]}
        for r in self.recipes:
            with self.subTest(pair=r.key):
                before = event_blocks(_text(r.arena.event_file))
                after = event_blocks(r.patch(_text(r.arena.event_file), _text(r.donor.event_file)))
                self.assertEqual(before[r.arena.completion_event], after[r.arena.completion_event])
                for proxy in proxies.get(r.arena.key, []):
                    bridge = next(body for eid,body in after.items() if eid not in before and f'ForceCharacterDeath({proxy}, false);' in body)
                    self.assertLess(bridge.index(f'WaitFor(CharacterDead({r.arena.actor}));'), bridge.index(f'ForceCharacterDeath({proxy}, false);'))

    def test_physical_states_and_helper_scaling_follow_recipient(self):
        for r in self.recipes:
            with self.subTest(pair=r.key):
                plan = r.native_plan(self.slots, self.npcs, self.effects, 'well-behaved')
                states = {row['destination_map'] for row in plan['primary_init_source_bindings']}
                self.assertEqual(r.arena.destination_count, len(states))
                self.assertEqual({r.arena.actor},
                                 {row['destination_entity_id'] for row in plan['primary_init_source_bindings']})
                additions = plan.get('boss_actor_additions',[])
                if r.donor.key == 'martyr-logarius':
                    self.assertEqual(2 * len(states), len(additions))
                    self.assertEqual(states, {row['destination_map'] for row in additions})
                for row in plan.get('boss_actor_scaling_requirements',[]):
                    self.assertEqual(plan['swaps'][0]['logical_key'], row['parent_logical_key'])

    def test_complete_bullet_delivery_and_sword_event_witnesses(self):
        for r in self.recipes:
            with self.subTest(pair=r.key):
                plan = r.native_plan(self.slots, self.npcs, self.effects, 'well-behaved')
                deferred = apply_bullet_effect_delivery(plan)
                self.assertFalse(deferred, deferred)
                npc, effect_count = (508000, 7) if r.donor.key == 'darkbeast-paarl' else (232000, 15)
                primary_effects = [row for row in plan['boss_bullet_ffx_requirements']
                                   if row['source_npc_param_id'] == npc
                                   and row['destination_entity_id'] == r.arena.actor]
                self.assertEqual(r.arena.destination_count, len(primary_effects))
                self.assertEqual({effect_count},
                                 {len(row['required_effect_ids']) for row in primary_effects})
                for merge in plan.get('boss_ffx_merges',[]):
                    self.assertEqual('frpg_sfxbnd_'+r.arena.event_file[:3]+'.ffxbnd.dcx', merge['destination_file'])
                after = event_blocks(r.patch(_text(r.arena.event_file), _text(r.donor.event_file)))
                for witness in plan.get('boss_emevd_ffx_requirements',[]):
                    self.assertEqual(r.arena.event_file.removesuffix('.js'), witness['destination_event_file'])
                    self.assertIn(str(witness['effect_id']), after[witness['destination_event_id']])

    def test_conflicting_paarl_ports_and_unknown_donors_fail_closed(self):
        registered = {r.key for r in self.recipes}
        self.assertEqual(13, len(registered))
        for arena,donor in [('celestial-emissary','darkbeast-paarl'),('living-failures','darkbeast-paarl'),('rom','father-gascoigne')]:
            with self.assertRaises(ValueError):
                patch_donor(arena,donor,'','')
