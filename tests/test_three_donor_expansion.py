from tools.test_tiers import private_inputs
import tempfile
import unittest
from pathlib import Path
from tools.bb_inputs import read_blob
from tools.bb_enemizer.inventory import load_slots
from tools.bb_enemizer.scaling import load_params
from tools.bb_enemizer.boss_canary import event_blocks
from tools.bb_enemizer.stable_arena_adapter import _text
from tools.bb_enemizer.good_boss_pool import GOOD_ARENAS
from tools.build_boss_encounters import good_boss_routes, reusable_recipes, chalice_recipes

BUNDLE=Path(__file__).resolve().parents[1]/'research/bb_inputs.db'
DONORS=('father-gascoigne','mergos-wet-nurse','beast-possessed-soul')

@private_inputs
class ThreeDonorExpansionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.recipes=reusable_recipes();cls.recipes.update(chalice_recipes())
        with tempfile.TemporaryDirectory() as directory:
            inventory=Path(directory)/'slots.tsv'
            inventory.write_bytes(read_blob(BUNDLE,'mined/msb_enemies.tsv'))
            cls.slots=load_slots(inventory,fixed_maps_only=False)
        cls.npcs,cls.effects=load_params(BUNDLE)

    def test_all_three_are_eligible_at_every_nonidentity_story_receiver(self):
        routes=good_boss_routes()
        for donor in DONORS:
            self.assertEqual(set(GOOD_ARENAS)-{donor},{a for a,d in routes if d==donor})
        self.assertEqual(368,len(routes))

    def test_new_adapters_preserve_receiving_completion_and_physical_states(self):
        from tools.bb_enemizer.gascoigne_expansion import recipes as gascoigne
        from tools.bb_enemizer.wet_nurse_expansion import recipes as nurse
        from tools.bb_enemizer.beast_soul_expansion import recipes as soul
        for r in (*gascoigne(),*nurse(),*soul(set())):
            with self.subTest(pair=r.key):
                before=_text(r.arena.event_file)
                after=r.patch(before,_text(r.donor.event_file))
                self.assertEqual(event_blocks(before)[r.arena.completion_event],event_blocks(after)[r.arena.completion_event])
                plan=r.native_plan(self.slots,self.npcs,self.effects,'admitted')
                bindings=plan['primary_init_source_bindings']
                self.assertEqual(r.arena.destination_count,len(bindings))
                self.assertEqual({r.arena.actor},{b['destination_entity_id'] for b in bindings})

    def test_wet_nurse_additions_include_proxy_apparition_and_native_teleports(self):
        r=self.recipes['father-gascoigne','mergos-wet-nurse']
        plan=r.native_plan(self.slots,self.npcs,self.effects,'nurse')
        states={b['destination_map'] for b in plan['primary_init_source_bindings']}
        self.assertEqual(3,len(states))
        self.assertEqual(6*len(states),len(plan['boss_region_additions']))
        self.assertEqual(len(states),len(plan['boss_object_additions']))
        self.assertEqual(2*len(states),len(plan['boss_actor_additions']))
        self.assertEqual(states,{b['destination_map'] for b in plan['boss_actor_additions']})

    def test_beast_soul_effect_delivery_has_required_character_witnesses(self):
        r=self.recipes['witch-of-hemwick','beast-possessed-soul']
        plan=r.native_plan(self.slots,self.npcs,self.effects,'soul')
        self.assertTrue(plan['boss_character_ffx_requirements'])
        self.assertTrue(plan['boss_character_ffx_bank_requirements'])
        self.assertTrue(plan['boss_ffx_merges'])
        self.assertEqual({'c7500'},{b['source_character'] for b in plan['boss_character_ffx_bank_requirements']})

    def test_beast_soul_has_native_reference_scaling_at_late_game_receiver(self):
        r=self.recipes['celestial-emissary','beast-possessed-soul']
        plan=r.native_plan(self.slots,self.npcs,self.effects,'late-game')
        self.assertTrue(plan['scaling']['enabled'])
        self.assertEqual(1,len(plan['scaling']['changes']))
        change=plan['scaling']['changes'][0]
        self.assertEqual(10750090,change['source_npc_param_id'])
        self.assertEqual(250080,change['chalice_reference_npc_param_id'])
        self.assertGreater(change['hp_multiplier'],4)
