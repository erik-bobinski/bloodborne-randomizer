import copy
from tools.test_tiers import private_inputs
import tempfile
import unittest
from pathlib import Path

from tools.bb_inputs import read_blob
from tools.bb_enemizer.inventory import load_slots
from tools.bb_enemizer.laurence_donor import SUPPORTED_LAURENCE_ARENAS, native_plan_laurence_donor
from tools.bb_enemizer.scaling import (
    LAURENCE_EFFECT_START, NATIVE_BOSS_EFFECTS, load_params,
)


@private_inputs
class LaurenceNativeScalingTests(unittest.TestCase):
    def test_living_failures_destination_keeps_reviewed_native_boost(self):
        from tools.bb_enemizer.laurence_living_failures_contract import native_plan_laurence_at_living_failures
        plan = native_plan_laurence_at_living_failures(self.slots, self.npcs, self.effects, "native-rates")
        change = plan["scaling"]["changes"][0]
        self.assertEqual(7487, change["destination_native_effect_id"])
        self.assertEqual(60205, change["minted_sp_effect_id"])
    @classmethod
    def setUpClass(cls):
        bundle = Path(__file__).resolve().parents[1] / "research/bb_inputs.db"
        cls.npcs, cls.effects = load_params(bundle)
        with tempfile.TemporaryDirectory() as directory:
            inventory = Path(directory) / "slots.tsv"
            inventory.write_bytes(read_blob(bundle, "mined/msb_enemies.tsv"))
            cls.slots = load_slots(inventory)

    def test_native_boost_is_normalized_to_each_original_arena_actor(self):
        for arena in SUPPORTED_LAURENCE_ARENAS:
            with self.subTest(arena=arena.key):
                plan = native_plan_laurence_donor(arena, self.slots, self.npcs, self.effects, "native-rates")
                change = plan["scaling"]["changes"][0]
                source = self.effects[7484]
                target_id = int(self.npcs[arena.archetype.npc_param_id]["spEffectID6"])
                target = self.effects[target_id]
                self.assertEqual(7484, change["source_native_effect_id"])
                self.assertEqual(target_id, change["destination_native_effect_id"])
                self.assertEqual(LAURENCE_EFFECT_START + NATIVE_BOSS_EFFECTS.index(target_id), change["minted_sp_effect_id"])
                for field, multiplier in (("maxHpRate", "hp_multiplier"), ("physicsAttackPowerRate", "attack_multiplier"),
                                          ("physicsDiffenceRate", "defense_multiplier")):
                    self.assertAlmostEqual(float(target[field]), float(source[field]) * change[multiplier], places=5)
                if arena.key == "cleric-beast":
                    self.assertLess(change["hp_multiplier"], 0.25)
                    self.assertAlmostEqual(change["hp_multiplier"], 1.117 / 7.868, places=6)
                    self.assertAlmostEqual(change["attack_multiplier"], 1.037 / 2.771, places=6)

    def test_native_effect_provenance_and_rates_reject_drift(self):
        arena = SUPPORTED_LAURENCE_ARENAS[0]
        npcs = copy.deepcopy(self.npcs)
        npcs[450000]["spEffectID6"] = "7483"
        with self.assertRaisesRegex(ValueError, "reviewed native"):
            native_plan_laurence_donor(arena, self.slots, npcs, self.effects, "drift")
        for field, value in (("spCategory", "1"), ("effectEndurance", "60"),
                             ("magicAttackPowerRate", "1"), ("maxHpRate", "nan"), ("maxHpRate", "0")):
            with self.subTest(field=field):
                effects = copy.deepcopy(self.effects)
                effects[7484][field] = value
                with self.assertRaises(ValueError):
                    native_plan_laurence_donor(arena, self.slots, self.npcs, effects, "drift")

    def test_native_effects_have_distinct_identity_when_combined_with_tier_scaling(self):
        from tools.bb_enemizer.boss_pool import combine_native_plans
        from tools.bb_enemizer.gascoigne_donor import native_plan_gascoigne_donor
        laurence = native_plan_laurence_donor(SUPPORTED_LAURENCE_ARENAS[0], self.slots, self.npcs, self.effects, "mixed")
        gascoigne = native_plan_gascoigne_donor(SUPPORTED_LAURENCE_ARENAS[1], self.slots, self.npcs, self.effects, "mixed")
        combined = combine_native_plans("mixed", [laurence, gascoigne])
        changes = combined["scaling"]["changes"]
        self.assertEqual(2, len(changes))
        self.assertEqual(2, len({change["minted_sp_effect_id"] for change in changes}))
        for change in changes:
            if change["source_npc_param_id"] == 450000:
                self.assertEqual(7484, change["source_native_effect_id"])
                self.assertGreaterEqual(change["minted_sp_effect_id"], LAURENCE_EFFECT_START)
            else:
                self.assertNotIn("source_native_effect_id", change)
                self.assertLess(change["minted_sp_effect_id"], LAURENCE_EFFECT_START)
