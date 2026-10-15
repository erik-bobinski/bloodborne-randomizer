"""Prevent partial donor dispatch coverage and stale packaged placement plans."""
import json
import re
import unittest
from functools import lru_cache
from pathlib import Path

from tools.test_tiers import private_inputs
from tools.bb_enemizer.boss_activation import ACTIVATION_POLICIES
from tools.bb_enemizer.boss_canary import event_blocks

ROOT = Path(__file__).resolve().parents[1]


class PackagedBossFixTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plans = json.loads((ROOT / 'tools/bb_enemizer/native_plan_templates.json').read_text())['plans']

    def test_living_failures_bridge_spawn_points_all_use_arena_anchor(self):
        plan = self.plans['cleric-beast/living-failures']
        points = [r for r in plan['boss_region_additions'] if r['destination_region'].startswith('ap_lf_spawn_')]
        self.assertEqual(12, len(points))
        for row in points:
            self.assertEqual('destination-anchor', row['placement_policy'])
        outside_routes = outside_spawn_points = 0
        for key, plan in self.plans.items():
            if key.endswith('/living-failures') and key != 'cleric-beast/living-failures':
                outside_routes += 1
                spawns = [r for r in plan.get('boss_region_additions', [])
                          if r['destination_region'].startswith('ap_lf_spawn_')]
                outside_spawn_points += len(spawns)
                if spawns:
                    self.assertEqual(4 * len(plan['primary_init_source_bindings']), len(spawns))
                for row in spawns:
                    self.assertNotIn('placement_policy', row)
        self.assertEqual(20, outside_routes)
        self.assertGreater(outside_spawn_points, 0)

    def test_all_transplanted_amelia_initializations_have_half_turn(self):
        plans = [p for key, p in self.plans.items() if key.endswith('/vicar-amelia')]
        self.assertEqual(21, len(plans))
        for plan in plans:
            for field in ('primary_init_source_bindings', 'boss_actor_initializations'):
                self.assertGreater(len(plan[field]), 0)
                for row in plan[field]:
                    self.assertEqual(180, row['destination_yaw_offset_degrees'])
        for key, plan in self.plans.items():
            if not key.endswith('/vicar-amelia'):
                for row in plan.get('boss_actor_initializations', []):
                    self.assertNotIn('destination_yaw_offset_degrees', row)

    def test_all_laurence_routes_normalize_native_effect_instead_of_hp_floor(self):
        plans = [p for key, p in self.plans.items() if key.endswith('/laurence')]
        self.assertEqual(21, len(plans))
        for plan in plans:
            change = plan['scaling']['changes'][0]
            self.assertEqual(7484, change['source_native_effect_id'])
            self.assertIn(change['minted_sp_effect_id'], range(60169, 60207))
        micolash = self.plans['micolash/laurence']['scaling']['changes'][0]
        self.assertEqual(7611, micolash['destination_native_effect_id'])
        self.assertEqual(60206, micolash['minted_sp_effect_id'])
        attack = micolash['native_attack_multipliers']
        self.assertEqual(4, len(attack))
        self.assertAlmostEqual(attack[0] * 1.5, attack[1], places=5)
        change = self.plans['cleric-beast/laurence']['scaling']['changes'][0]
        self.assertAlmostEqual(1.117 / 7.868, change['hp_multiplier'], places=6)

    def test_all_nine_chalice_families_scale_at_all_twenty_two_arenas(self):
        from tools.bb_enemizer.chalice_scaling import SOURCE_NPCS
        counts = {npc: 0 for npc in SOURCE_NPCS}
        for key, plan in self.plans.items():
            target = plan['swaps'][0]['target']['npc_param_id']
            if target not in counts:
                continue
            with self.subTest(route=key):
                self.assertFalse(plan['scaling']['skips'])
                change = plan['scaling']['changes'][0]
                self.assertIn(change['minted_sp_effect_id'], range(60300, 60498))
                self.assertTrue(change['chalice_health_owner_npc_param_ids'])
                counts[target] += 1
        self.assertEqual({npc: 22 for npc in SOURCE_NPCS}, counts)


@private_inputs
class BossStartupDispatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tools.bb_inputs import read_prefix
        from tools.build_boss_encounters import reusable_recipes, chalice_recipes, good_boss_routes
        cls.texts = {Path(name).name: blob.decode('utf-8-sig')
                     for name, blob in read_prefix(ROOT / 'research/bb_inputs.db', 'event/').items()}
        cls.recipes = {**reusable_recipes(), **chalice_recipes()}
        cls.routes = sorted(good_boss_routes())

    @classmethod
    @lru_cache(maxsize=None)
    def output(cls, arena_key, donor_key):
        from tools.build_boss_encounters import ARENAS, PACKAGES, patch_pair_events
        return event_blocks(patch_pair_events(ARENAS[arena_key], PACKAGES[donor_key],
                            cls.texts, cls.recipes, {}, materialized=True))

    def test_every_paarl_receiver_latches_inside_crossing_before_combat(self):
        routes = [r for r in self.routes if r[0] == 'darkbeast-paarl']
        self.assertEqual(30, len(routes))
        for route in routes:
            with self.subTest(route=route):
                blocks = self.output(*route)
                self.assertNotIn('EntityInRadiusOfEntity(2300810, 10000, 16)', blocks[12301702])
                self.assertIn('RotateCharacter(2300810, 10000, -1, false);', blocks[12304730])
                latch = blocks[12304981]
                self.assertLess(latch.index('InArea(10000, 2302811)'), latch.index('EventFlag(12304700)'))
                self.assertNotIn('2302812', latch)
                lines = blocks[12304702].splitlines()
                for index, line in enumerate(lines):
                    if 'SetCharacterAIState(2300810, Enabled)' in line or 'DisplayBossHealthBar(Enabled,' in line:
                        self.assertEqual('WaitFor(EventFlag(12304981) && PlayerInMap(23, 0));', lines[index-1].strip())

    def test_every_paarl_donor_loads_health_phase_limbs_and_wake(self):
        routes = [r for r in self.routes if r[1] == 'darkbeast-paarl']
        self.assertEqual(21, len(routes))
        for route in routes:
            with self.subTest(route=route):
                policy = ACTIVATION_POLICIES[route[0]]
                blocks = self.output(*route)
                health = blocks[policy.health_event]
                wait = f'WaitFor(CharacterBackreadStatus({policy.actor}));'
                self.assertIn(wait, health)
                self.assertIn(f'SetCharacterDefaultBackreadState({policy.actor}, Enabled);', health)
                guarded = {'phase': 0, 'limb': 0, 'wake': 0}
                original = event_blocks(self.texts[policy.event_file])
                for eid, body in blocks.items():
                    if original.get(eid) == body: continue
                    lines = body.splitlines()
                    for index, line in enumerate(lines):
                        kind = ('phase' if f'RequestCharacterAICommand({policy.actor}, 2, 1)' in line else
                                'limb' if f'CreateNPCPart({policy.actor},' in line else
                                'wake' if re.search(rf'ForceAnimationPlayback\({policy.actor}, 700[01],', line) else None)
                        if kind is None or kind == 'limb' and guarded[kind]: continue
                        self.assertEqual(wait, lines[index-1].strip())
                        guarded[kind] += 1
                self.assertEqual({'phase', 'limb', 'wake'}, set(guarded))
                for kind, count in guarded.items():
                    self.assertGreater(count, 0, kind)

    def test_logarius_releases_loaded_post_cutscene_pose_at_every_destination(self):
        routes = [r for r in self.routes if r[1] == 'martyr-logarius']
        self.assertEqual(21, len(routes))
        for route in routes:
            with self.subTest(route=route):
                p = ACTIVATION_POLICIES[route[0]]
                health = self.output(*route)[p.health_event]
                self.assertLess(health.index(f'WaitFor(CharacterBackreadStatus({p.actor}));'),
                                health.index(f'ForceAnimationPlayback({p.actor}, 0, false, false, false);'))
                self.assertLess(health.index(f'ForceAnimationPlayback({p.actor}, 0, false, false, false);'),
                                health.index(f'SetCharacterAIState({p.actor}, Enabled);'))

    def test_gascoigne_health_pair_waits_for_both_bodies_before_coop_scaling(self):
        routes = [r for r in self.routes if r[1] == 'father-gascoigne']
        self.assertEqual(21, len(routes))
        for route in routes:
            with self.subTest(route=route):
                p = ACTIVATION_POLICIES[route[0]]
                health = self.output(*route)[p.health_event]
                phase = int(re.search(rf'CreateReferredDamagePair\({p.actor}, (\d+)\)', health)[1])
                wait = f'WaitFor(CharacterBackreadStatus({p.actor}) && CharacterBackreadStatus({phase}));'
                self.assertLess(health.index(wait), health.index('GotoIf(L1, NumberOfCoopClients() == 0);'))
                self.assertIn(f'SetCharacterDefaultBackreadState({phase}, Enabled);', health)

    def test_wet_nurse_shared_health_proxy_is_loaded_on_every_route(self):
        routes = [r for r in self.routes if r[1] == 'mergos-wet-nurse']
        self.assertEqual(21, len(routes))
        for route in routes:
            with self.subTest(route=route):
                p = ACTIVATION_POLICIES[route[0]]
                health = self.output(*route)[p.health_event]
                proxy = int(re.search(rf'CreateReferredDamagePair\({p.actor}, (\d+)\)', health)[1])
                wait = f'WaitFor(CharacterBackreadStatus({proxy}));'
                self.assertLess(health.index(wait), health.index('GotoIf(L1, NumberOfCoopClients() == 0);'))

    def test_receiver_resume_and_visibility_fixes_cover_every_dispatch_path(self):
        for arena, eid, witness in (
            ('micolash', 12601852, 'SetEventFlag(12604850, ON);'),
            ('celestial-emissary', 12424702, 'SetCharacterDefaultBackreadState(2420810, Enabled);'),
            ('rom', 13201802, 'SetEventFlag(13204800, ON);'),
        ):
            routes = [r for r in self.routes if r[0] == arena]
            self.assertEqual(30, len(routes))
            for route in routes:
                with self.subTest(route=route):
                    body = self.output(*route)[eid]
                    self.assertIn(witness, body)
                    if arena == 'rom':
                        self.assertNotIn('HasDamageType(3200800, -1, DamageType.Unspecified)', body)

    def test_shared_corrections_can_run_at_recipe_and_dispatch_levels(self):
        from tools.bb_enemizer.hemwick_donors import finish_variety_entry
        from tools.build_boss_encounters import ARENAS, PACKAGES, _adapter_events
        for route in (('mergos-wet-nurse', 'darkbeast-paarl'),
                      ('witch-of-hemwick', 'darkbeast-paarl'),
                      ('rom', 'celestial-emissary'),
                      ('micolash', 'blood-starved-beast'),
                      ('celestial-emissary', 'amygdala')):
            with self.subTest(route=route):
                arena, donor = ARENAS[route[0]], PACKAGES[route[1]]
                original = self.texts[arena.event_file]
                adapted = _adapter_events(arena, donor, self.texts, self.recipes, {}, True)
                corrected = finish_variety_entry(*route, original, adapted)
                self.assertEqual(corrected, finish_variety_entry(*route, original, corrected))
