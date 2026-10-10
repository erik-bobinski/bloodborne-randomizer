from tools.test_tiers import private_inputs
from pathlib import Path
import tempfile
import unittest

from tools.bb_inputs import read_blob
from tools.bb_enemizer.boss_canary import event_blocks
from tools.bb_enemizer.hemwick_donors import recipes, DONORS
from tools.bb_enemizer.inventory import load_slots
from tools.bb_enemizer.scaling import load_params
from tools.bb_enemizer.stable_donor_expansion import BUNDLE
from tools.bb_enemizer.bullet_ffx import apply_bullet_effect_delivery


@private_inputs
class HemwickDonorsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.recipes = list(recipes())
        cls.destination = read_blob(BUNDLE, 'event/m22_00_00_00.emevd.dcx.js').decode('utf-8-sig')
        with tempfile.TemporaryDirectory() as directory:
            inventory = Path(directory) / 'slots.tsv'
            inventory.write_bytes(read_blob(BUNDLE, 'mined/msb_enemies.tsv'))
            cls.slots = load_slots(inventory, fixed_maps_only=False)
        cls.npcs, cls.effects = load_params(BUNDLE)

    def source(self, r):
        return read_blob(BUNDLE, 'event/' + r.donor.event_file).decode('utf-8-sig')

    def test_terminal_and_fog_stay_local_and_second_witch_waits_for_primary_death(self):
        before = event_blocks(self.destination)
        for r in self.recipes:
            with self.subTest(donor=r.donor.key):
                after = event_blocks(r.patch(self.destination, self.source(r)))
                for eid in (12201800, 12201801, 12201803, 12201804, 12204805):
                    self.assertEqual(before[eid], after[eid])
                bridge = next(body for eid, body in after.items() if eid not in before and 'ForceCharacterDeath(2200801, false)' in body)
                self.assertLess(bridge.index('ChangeCharacterEnableState(2200801, Disabled)'), bridge.index('WaitFor(CharacterDead(2200800))'))
                self.assertLess(bridge.index('WaitFor(CharacterDead(2200800))'), bridge.index('ForceCharacterDeath(2200801, false)'))
                self.assertIn('DisplayBossHealthBar(Enabled, 2200800, 0, '+ ('508000' if r.donor.key == 'darkbeast-paarl' else '232000'), after[12204802])

    def test_native_bindings_and_fx_follow_hemwick(self):
        for r in self.recipes:
            with self.subTest(donor=r.donor.key):
                plan = r.native_plan(self.slots, self.npcs, self.effects, 'hemwick-test')
                self.assertEqual('witch-of-hemwick', plan['boss_contract']['arena'])
                self.assertEqual(1, len(plan['primary_init_source_bindings']))
                self.assertEqual('m22_00_00_00', plan['primary_init_source_bindings'][0]['destination_map'])
                self.assertEqual(2200800, plan['primary_init_source_bindings'][0]['destination_entity_id'])
                deferred = apply_bullet_effect_delivery(plan)
                self.assertFalse(deferred, deferred)
                npc, effect_count = (508000, 7) if r.donor.key == 'darkbeast-paarl' else (232000, 15)
                primary_effects = [row for row in plan['boss_bullet_ffx_requirements']
                                   if row['source_npc_param_id'] == npc
                                   and row['destination_entity_id'] == r.arena.actor]
                self.assertEqual(1, len(primary_effects))
                self.assertEqual(effect_count, len(primary_effects[0]['required_effect_ids']))
                for helper in plan.get('boss_actor_scaling_requirements', []):
                    self.assertEqual(plan['swaps'][0]['logical_key'], helper['parent_logical_key'])
                for merge in plan.get('boss_ffx_merges', []):
                    self.assertEqual('frpg_sfxbnd_m22.ffxbnd.dcx', merge['destination_file'])
                for witness in plan.get('boss_emevd_ffx_requirements', []):
                    self.assertEqual('m22_00_00_00.emevd.dcx', witness['destination_event_file'])
                    after = event_blocks(r.patch(self.destination, self.source(r)))
                    self.assertIn(witness['destination_event_id'], after)
                    self.assertIn(str(witness['effect_id']), after[witness['destination_event_id']])

    def test_source_drift_fails_closed(self):
        for r in self.recipes:
            with self.subTest(donor=r.donor.key):
                with self.assertRaises(ValueError):
                    r.patch(self.destination, self.source(r).replace('function() {', 'function() {\n    // source drift'))

    def test_registry_and_existing_routes_preserved(self):
        from tools.build_boss_encounters import good_boss_routes
        self.assertTrue({('witch-of-hemwick', key) for key in DONORS} <= good_boss_routes())
        self.assertIn(('witch-of-hemwick', 'father-gascoigne'), good_boss_routes())
        from tools.bb_enemizer.encounter_recipes import reusable_recipes
        maria_key = ('witch-of-hemwick', 'lady-maria')
        self.assertIn(maria_key, good_boss_routes())
        self.assertEqual('late-donor-pinned-combat-v1', reusable_recipes()[maria_key].adapter)
