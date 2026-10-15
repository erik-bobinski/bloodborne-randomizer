import math
from tools.test_tiers import private_inputs
import unittest
from copy import deepcopy
from tools.bb_enemizer import chalice_scaling as c
from tools.bb_enemizer.scaling import load_params,plan_scaling
from tools.bb_enemizer.gascoigne_arena_contract import BUNDLE
from tools.bb_enemizer.boss_contracts import ARENAS
from tools.bb_enemizer.model import Archetype,Swap
from tests import test_group_donors as fixtures


@private_inputs
class ChaliceScalingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.npcs,cls.effects=load_params(BUNDLE)
        fixtures.GroupDonorTests.setUpClass()

    def test_all_nine_by_twenty_two_match_native_encounter_hp(self):
        ids=set()
        for source in c.SOURCE_NPCS:
            raw_hp=c.native_base_hp(source,self.npcs[source])*c.persistent_rates(self.npcs[source],self.effects)[0]
            for destination in c.DESTINATION_NPCS:
                with self.subTest(source=source,destination=destination):
                    ratios,effect,owners,attack,defense=c.normalization(source,destination,self.npcs,self.effects)
                    expected=sum(c.native_base_hp(n,self.npcs[n])*c.persistent_rates(self.npcs[n],self.effects)[0] for n in owners)
                    self.assertAlmostEqual(expected,raw_hp*ratios[0],delta=raw_hp*.00000051)
                    self.assertEqual((3, 4, 4), (len(ratios), len(attack), len(defense)))
                    for value in (*ratios, *attack, *defense):
                        self.assertTrue(math.isfinite(value))
                        self.assertGreater(value, 0)
                    self.assertNotIn(effect,ids)
                    ids.add(effect)
        self.assertEqual(198,len(ids))
        self.assertEqual((c.EFFECT_FIRST,c.EFFECT_LAST),(min(ids),max(ids)))

    def test_source_depth_tier_absence_no_longer_skips(self):
        for arena in ARENAS:
            destinations=[s for s in fixtures.GroupDonorTests.slots if s.entity_id==arena.actor and s.archetype==arena.archetype]
            target=destinations[0]
            for npc in c.SOURCE_NPCS:
                with self.subTest(arena=arena.key,source=npc):
                    donor=Archetype('c0000',npc,0,0)
                    swap=Swap(target.logical_key,[s.key for s in destinations],{s.key:s.archetype for s in destinations},target.archetype,donor)
                    changes,skips=plan_scaling([swap],destinations,self.npcs,self.effects,boss_tiers=True)
                    self.assertFalse(skips)
                    self.assertEqual(1,len(changes))
                    self.assertEqual(0,changes[0].source_level)
                    self.assertEqual(arena.archetype.npc_param_id,changes[0].chalice_reference_npc_param_id)

    def test_late_arena_health_is_not_clamped_to_four_times(self):
        self.assertGreater(c.normalization(10305006,450000,self.npcs,self.effects)[0][0],16)

    def test_living_failures_uses_total_proxy_and_multibars_aggregate(self):
        self.assertEqual((251000,), c.health_owners(250080))
        for donor in c.SOURCE_NPCS:
            celestial = c.normalization(donor,250080,self.npcs,self.effects)
            ebrietas = c.normalization(donor,251000,self.npcs,self.effects)
            self.assertEqual(celestial[0], ebrietas[0])
            self.assertEqual(celestial[2:], ebrietas[2:])
            self.assertNotEqual(celestial[1], ebrietas[1])
        self.assertAlmostEqual(12493.8,1250*c.normalization(10750090,250080,self.npcs,self.effects)[0][0],places=4)
        self.assertEqual((403050,),c.health_owners(403000))
        self.assertEqual((212700,212710,212720),c.health_owners(212700))
        self.assertEqual((210020,210020),c.health_owners(210020))
        self.assertAlmostEqual(20646.9,1250*c.normalization(10305006,403000,self.npcs,self.effects)[0][0],places=4)

    def test_elder_intrinsic_floor_boost_is_divided_out(self):
        ratios,_,_,attack,defense=c.normalization(210305016,500241,self.npcs,self.effects)
        self.assertAlmostEqual(3015.9,1350*1.075*ratios[0],delta=.001)
        self.assertAlmostEqual(1.037/1.1,attack[0],places=6)
        self.assertAlmostEqual(1.025/1.015,defense[0],places=6)

    def test_micolash_chara_health_and_elemental_rates(self):
        ratios,_,_,attack,defense=c.normalization(10305006,6380,self.npcs,self.effects)
        self.assertEqual(5250,1250*ratios[0])
        self.assertEqual((1,1.5,1.5,1.5),attack)
        self.assertEqual((1,1,1,1),defense)

    def test_source_or_effect_drift_fails_closed(self):
        changed=deepcopy(self.npcs)
        changed[10305006]['GameClearSpEffectID']='7406'
        with self.assertRaises(ValueError):
            c.normalization(10305006,500241,changed,self.effects)
        effects=deepcopy(self.effects)
        effects[7310]['effectEndurance']='10'
        with self.assertRaises(ValueError):
            c.normalization(210305016,500241,self.npcs,effects)

    def test_ordinary_pool_does_not_inherit_boss_reference_policy(self):
        arena=ARENAS[0]
        target=next(s for s in fixtures.GroupDonorTests.slots if s.entity_id==arena.actor and s.archetype==arena.archetype)
        swap=Swap(target.logical_key,[target.key],{target.key:target.archetype},target.archetype,Archetype('c3050',10305006,305000,0))
        changes,skips=plan_scaling([swap],[target],self.npcs,self.effects)
        self.assertFalse(changes)
        self.assertEqual('unknown source or destination tier',skips[0]['reason'])
