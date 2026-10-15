import copy
from tools.test_tiers import private_inputs
import tempfile
import unittest
from pathlib import Path
from tools.bb_inputs import read_blob
from tools.bb_enemizer.boss_contracts import CLERIC_ARENA, AMYGDALA_ARENA, AMELIA_PACKAGE, plan_contract_swap
from tools.bb_enemizer.boss_orientation import apply_amelia_entry_rotation
from tools.bb_enemizer.inventory import load_slots
from tools.bb_enemizer.scaling import load_params
from tools.bb_enemizer.boss_pool import combine_native_plans


@private_inputs
class BossOrientationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        bundle = Path(__file__).resolve().parents[1]/'research/bb_inputs.db'
        cls.npcs, cls.effects = load_params(bundle)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'slots.tsv'
            path.write_bytes(read_blob(bundle,'mined/msb_enemies.tsv'))
            cls.slots = load_slots(path)

    def test_amelia_half_turn_follows_each_physical_binding_and_survives_composition(self):
        plans = []
        for arena in (CLERIC_ARENA,AMYGDALA_ARENA):
            plan = plan_contract_swap(arena,AMELIA_PACKAGE,self.slots,self.npcs,self.effects,'facing')
            plan['boss_actor_initializations'] = copy.deepcopy(plan['primary_init_source_bindings'])
            swaps = copy.deepcopy(plan['swaps'])
            self.assertEqual(arena.destination_count,apply_amelia_entry_rotation(plan))
            self.assertEqual(arena.destination_count,apply_amelia_entry_rotation(plan))
            self.assertEqual(swaps,plan['swaps'])
            for key in ('boss_actor_initializations','primary_init_source_bindings'):
                self.assertEqual(arena.destination_count, len(plan[key]))
                for row in plan[key]:
                    self.assertEqual(180, row['destination_yaw_offset_degrees'])
            plans.append(plan)
        combined = combine_native_plans('facing',plans)
        self.assertEqual(4,len(combined['boss_actor_initializations']))
        for row in combined['boss_actor_initializations']:
            self.assertEqual(180, row['destination_yaw_offset_degrees'])

    def test_native_amelia_and_other_bosses_keep_original_orientation(self):
        plan = plan_contract_swap(AMYGDALA_ARENA,AMELIA_PACKAGE,self.slots,self.npcs,self.effects,'facing')
        native = plan['primary_init_source_bindings'][0]
        native['destination_map'] = 'm24_00_00_00'
        native['destination_entity_id'] = 2400800
        before = copy.deepcopy(plan)
        self.assertEqual(0,apply_amelia_entry_rotation(plan))
        self.assertEqual(before,plan)
        native['source_archetype']['model_name'] = 'c5400'
        native['destination_map'] = 'm33_00_00_00'
        before = copy.deepcopy(plan)
        self.assertEqual(0,apply_amelia_entry_rotation(plan))
        self.assertEqual(before,plan)
