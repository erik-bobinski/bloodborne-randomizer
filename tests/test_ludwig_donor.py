from tools.test_tiers import private_inputs
import hashlib
import shutil
import subprocess
import tempfile
import unittest
from dataclasses import asdict, replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

from tools.bb_inputs import read_blob, read_prefix
from tools.bb_enemizer.boss_actor_scaling import allocate_actor_scaling
from tools.bb_enemizer.boss_canary import event_blocks
from tools.bb_enemizer.boss_activation import arena_entry_predicate
from tools.bb_enemizer.inventory import load_slots
from tools.bb_enemizer.ludwig_donor import (
    ARENAS, CO_OP_RESTORE_EVENTS, DESTINATION_FFX,
    EVENT_FILE, EVENTS, LUDWIG_EFFECT, PART_PINS, PHASE_ONE, PHASE_TWO,
    P1, P2, SOURCE_FFX_FILE, SOURCE_FFX_SHA256, SOURCE_HASHES,
    LUDWIG_EFFECT_OCCURRENCE_COUNT,
    SOURCE_INITIALIZATION, SOURCE_PARTS, LudwigDonorAllocation,
    arena_ludwig_allocation, ludwig_donor_contract, native_plan_ludwig_donor,
    patch_ludwig_donor, portable_ludwig_arenas,
)
from tools.bb_enemizer.scaling import load_params

BUNDLE = ROOT / "research" / "bb_inputs.db"


@private_inputs
class LudwigDonorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ludwig = read_blob(BUNDLE, "event/" + EVENT_FILE).decode("utf-8-sig")
        cls.destinations = {
            arena.key: read_blob(BUNDLE, "event/" + arena.event_file).decode("utf-8-sig")
            for arena in ARENAS
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "slots.tsv"
            path.write_bytes(read_blob(BUNDLE, "mined/msb_enemies.tsv"))
            cls.slots = load_slots(path)
        cls.npcs, cls.effects = load_params(BUNDLE)

    def patched(self, arena):
        return event_blocks(patch_ludwig_donor(
            arena, self.destinations[arena.key], self.ludwig
        ))

    def test_allocations_use_each_arenas_native_flag_group(self):
        joined = b"\n".join(
            body for prefix in ("event/", "mined/")
            for body in read_prefix(BUNDLE, prefix).values()
        ).decode("utf-8-sig")
        by_map = {}
        for arena in ARENAS:
            with self.subTest(arena=arena.key):
                ids = arena_ludwig_allocation(arena)
                # The synthetic 12995 group has no runtime storage, so the
                # readiness event never completed and Ludwig stood idle.
                flags = [*ids.values()[:-1], ids.limb_event + 1, ids.limb_event + 2]
                self.assertEqual(983300, ids.phase_entity)
                self.assertEqual(len(flags), len(set(flags)))
                self.assertEqual({arena.health_bar_event // 1000},
                                 {flag // 1000 for flag in flags})
                for value in (*flags, ids.phase_entity):
                    self.assertNotRegex(joined, rf"(?<![\w]){value}(?![\w])")
                by_map.setdefault(arena.event_file, []).append(set(flags))
        # BSB and Paarl share m23_00_00_00; both encounters can be live there.
        bsb, paarl = by_map["m23_00_00_00.emevd.dcx.js"]
        self.assertTrue(bsb.isdisjoint(paarl))
        self.assertEqual(ARENAS, portable_ludwig_arenas())

    def test_limb_slot_completion_flags_do_not_name_other_events(self):
        for arena in ARENAS:
            with self.subTest(arena=arena.key):
                ids = arena_ludwig_allocation(arena)
                after = self.patched(arena)
                self.assertEqual(3, after[0].count(f", {ids.limb_event},"))
                for slot in (1, 2):
                    self.assertNotIn(ids.limb_event + slot, after)

    def test_full_normal_source_graph_phase_transition_and_saved_state_all_six(self):
        for arena in ARENAS:
            with self.subTest(arena=arena.key):
                ids = arena_ludwig_allocation(arena)
                added = {*ids.event_ids().values(), ids.readiness_event,
                         ids.terminal_bridge_event}
                before = event_blocks(self.destinations[arena.key])
                after = self.patched(arena)
                self.assertEqual(added, set(after) - set(before))
                health = after[arena.health_bar_event]
                self.assertIn(
                    f"CreateReferredDamagePair({arena.actor}, {ids.phase_entity})",
                    health,
                )
                # The hidden pool stays loaded on the destination floor.
                self.assertLess(
                    health.index(f"ChangeCharacterEnableState({ids.phase_entity}, Enabled)"),
                    health.index("CreateReferredDamagePair("),
                )
                self.assertNotIn(f"ChangeCharacterEnableState({ids.phase_entity}, Disabled)", health)
                self.assertNotIn(f"SetCharacterBackreadState({arena.actor},", health)
                self.assertNotIn(f"if (EventFlag({ids.phase_25}))", health)
                self.assertNotIn("451005", health)
                transition = after[ids.phase_25]
                self.assertNotIn("ThisEvent()", transition)
                self.assertNotIn(f"HPRatio({ids.phase_entity})", transition)
                phase_threshold = after[ids.phase_24]
                self.assertLess(
                    phase_threshold.index(f"WaitFor(EventFlag({ids.readiness_event}))"),
                    phase_threshold.index(f"HPRatio({arena.actor}) < 0.5"),
                )
                self.assertLess(
                    transition.index(f"WaitFor(EventFlag({ids.readiness_event}))"),
                    transition.index(f"EventFlag({ids.phase_24})"),
                )
                warp = (f"WarpCharacterAndCopyFloor({ids.phase_entity}, "
                        f"TargetEntityType.Character, {arena.actor}, -1, {arena.actor})")
                self.assertLess(transition.index(warp), transition.index(
                    f"ChangeCharacterEnableState({arena.actor}, Disabled)", transition.index(warp)))
                self.assertLess(transition.index("WaitFixedTimeFrames(1)", transition.index(warp)),
                                transition.index(f"ChangeCharacterEnableState({arena.actor}, Disabled)"))
                self.assertIn(
                    f"ChangeCharacterDispmask({ids.phase_entity}, 1, ON)", transition
                )
                for literal in ("PlayCutscene", "TargetEntityType.Area", "9180"):
                    self.assertNotIn(literal, transition)
                self.assertNotIn("9180", phase_threshold)
                self.assertNotIn("13400999", "\n".join(
                    after[ids.event_ids()[event]] for event in EVENTS
                ))
                for source in EVENTS:
                    if source not in (13404824, 13404825):
                        imported = after[ids.event_ids()[source]]
                        self.assertLess(
                            imported.index(f"WaitFor(EventFlag({ids.readiness_event}))"),
                            imported.index("WaitFor(", imported.index(
                                f"WaitFor(EventFlag({ids.readiness_event}))") + 1),
                        )

    def test_phase_two_uses_retail_primary_health_threshold(self):
        for arena in ARENAS:
            with self.subTest(arena=arena.key):
                ids = arena_ludwig_allocation(arena)
                threshold = self.patched(arena)[ids.phase_24]
                self.assertNotIn(f"HPRatio({ids.phase_entity})", threshold)
                health = self.patched(arena)[arena.health_bar_event]
                self.assertLess(health.index(f"SetCharacterInvincibility({ids.phase_entity}, Disabled)"), health.index("CreateReferredDamagePair("))
                self.assertIn(
                    f"CharacterBackreadStatus({arena.actor}) && "
                    f"CharacterBackreadStatus({ids.phase_entity}) && "
                    f"HPRatio({arena.actor}) < 0.5 && HPRatio({arena.actor}) > 0",
                    threshold,
                )

    def test_phase_two_low_health_thresholds_keep_source_decimals(self):
        source = event_blocks(self.ludwig)[13404835]
        self.assertIn("HPRatio(3400801) < 0.067", source)
        for arena in ARENAS:
            with self.subTest(arena=arena.key):
                ids = arena_ludwig_allocation(arena)
                low = self.patched(arena)[ids.phase_two_low_health]
                for value in ("0.35", "0.067", "0.033"):
                    self.assertIn(f"HPRatio({ids.phase_entity}) < {value}", low)
                for corrupted in ("< 0.67", "< 0.33"):
                    self.assertNotIn(corrupted, low)

    def test_each_load_clears_phase_state_before_scheduling_the_graph(self):
        for arena in ARENAS:
            with self.subTest(arena=arena.key):
                ids = arena_ludwig_allocation(arena)
                constructor = self.patched(arena)[0]
                first_initializer = constructor.index("$InitializeEvent(")
                for flag in ids.reset_flags():
                    self.assertLess(constructor.index(f"SetEventFlag({flag}, OFF);"),
                                    first_initializer)
                self.assertIn(ids.phase_25, ids.reset_flags())
                self.assertNotIn(ids.terminal_bridge_event, ids.reset_flags())

    def test_per_load_readiness_gates_first_and_saved_health_paths(self):
        restorations = {
            "cleric-beast": "SetCharacterGravity",
            "blood-starved-beast": None,
            "darkbeast-paarl": "SetCharacterInvincibility",
            "vicar-amelia": "ChangeCharacterEnableState",
            "amygdala": "SetCharacterInvincibility",
            "ebrietas": "SetCharacterImmortality",
        }
        for arena in ARENAS:
            with self.subTest(arena=arena.key):
                ids = arena_ludwig_allocation(arena)
                after = self.patched(arena)
                constructor = after[0]
                reset = f"SetEventFlag({ids.readiness_event}, OFF)"
                initialize = f"$InitializeEvent(0, {ids.readiness_event})"
                self.assertLess(constructor.index(reset), constructor.index(initialize))
                ready = after[ids.readiness_event]
                self.assertIn(
                    f"WaitFor(EventFlag({arena.start_flag}) && "
                    f"({arena_entry_predicate(arena.key)}))", ready)
                if restorations[arena.key]:
                    self.assertIn(restorations[arena.key], ready)
                health = after[arena.health_bar_event]
                gate = f"WaitFor(EventFlag({ids.readiness_event}))"
                self.assertEqual(2, health.count(gate))
                self.assertLess(health.rindex(gate),
                                health.index("GotoIf(L1, NumberOfCoopClients()"))
                self.assertLess(health.rindex(gate),
                                health.index(f"SetCharacterAIState({arena.actor}, Enabled)"))

    def test_terminal_coop_entry_and_progression_remain_exact(self):
        for arena in ARENAS:
            with self.subTest(arena=arena.key):
                ids = arena_ludwig_allocation(arena)
                before = event_blocks(self.destinations[arena.key])
                after = self.patched(arena)
                self.assertEqual(before[arena.completion_event], after[arena.completion_event])
                coop = CO_OP_RESTORE_EVENTS[arena.key]
                self.assertEqual(before[coop], after[coop])
                bridge = after[ids.terminal_bridge_event]
                self.assertIn(f"CharacterDead({arena.actor})", bridge)
                self.assertIn(f"CharacterDead({ids.phase_entity})", bridge)
                force = f"ForceCharacterDeath({arena.actor}, false)"
                completion = f"WaitFor(EventFlag({arena.completion_event}))"
                self.assertLess(bridge.index(force), bridge.index(completion))
                self.assertIn(
                    f"EventFlag({arena.completion_event}) || ThisEvent()", bridge
                )
                self.assertEqual(
                    [arena.completion_event, coop],
                    ludwig_donor_contract(arena)["preserved_destination_events"],
                )

    def test_destination_entry_music_camera_notification_and_telemetry(self):
        for arena in ARENAS:
            with self.subTest(arena=arena.key):
                ids = arena_ludwig_allocation(arena)
                before = event_blocks(self.destinations[arena.key])
                after = self.patched(arena)
                activation = after[arena.activation_event]
                self.assertNotRegex(
                    activation,
                    rf"ForceAnimationPlayback\({arena.actor}, (?:700[0-9]|3028)",
                )
                if arena.key in ("darkbeast-paarl", "amygdala"):
                    self.assertLess(
                        activation.index(
                            f"SetCharacterInvincibility({arena.actor}, Enabled)"),
                        activation.index("WaitFor("),
                    )
                if arena.key == "ebrietas":
                    self.assertLess(
                        activation.index(
                            f"SetCharacterImmortality({arena.actor}, Enabled)"),
                        activation.index("HasDamageType("),
                    )
                self.assertIn(f"EventFlag({ids.phase_24})", after[arena.music_event])
                camera = after[arena.lockcam_event]
                self.assertIn(
                    f"SetLockcamSlotNumber({arena.lockcam_map}, {arena.lockcam_subarea},",
                    camera,
                )
                for instruction in ("CreatePlaylog", "StartTimeMeasurement"):
                    expected = [line.strip() for line in before[arena.health_bar_event].splitlines()
                                if line.strip().startswith(instruction + "(")]
                    actual = [line.strip() for line in after[arena.health_bar_event].splitlines()
                              if line.strip().startswith(instruction + "(")]
                    self.assertEqual(expected, actual)
                if arena.key == "vicar-amelia":
                    self.assertIn("if (!EventFlag(12404223))",
                                  after[arena.health_bar_event])
                else:
                    self.assertIn(f"SetEventFlag({ids.notification_flag}, ON)",
                                  after[arena.health_bar_event])

    def test_native_plan_pins_all_states_scales_helper_and_declares_ffx(self):
        source_effect = event_blocks(self.ludwig)[13404840]
        self.assertEqual(
            LUDWIG_EFFECT_OCCURRENCE_COUNT,
            source_effect.count(f"SpawnOneshotSFX(TargetEntityType.Character, 10000, 236, {LUDWIG_EFFECT})"),
        )
        for arena in ARENAS:
            with self.subTest(arena=arena.key):
                ids = arena_ludwig_allocation(arena)
                plan = native_plan_ludwig_donor(
                    arena, self.slots, self.npcs, self.effects, "ludwig-donor"
                )
                primary = plan["primary_init_source_bindings"]
                helpers = plan["boss_actor_additions"]
                self.assertEqual(arena.destination_count, len(primary))
                self.assertEqual(arena.destination_count, len(helpers))
                self.assertEqual({"destination-anchor"},
                                 {row["placement_policy"] for row in helpers})
                self.assertEqual(asdict(ids), plan["boss_contract"]["allocation"])
                for row, entity, archetype in (
                    *((row, PHASE_ONE, P1) for row in primary),
                    *((row, PHASE_TWO, P2) for row in helpers),
                ):
                    self.assertEqual(SOURCE_PARTS[entity], row["source_part"])
                    self.assertEqual(asdict(archetype), row["source_archetype"])
                    self.assertEqual(PART_PINS[entity],
                                     row["source_provenance"]["part_sha256"])
                    self.assertEqual(SOURCE_INITIALIZATION,
                                     row["source_initialization"])
                parents = {
                    (row["destination_map"], row["destination_part"]):
                    plan["boss_contract"]["helper_scaling_parent"][
                        f'{row["destination_map"]}:{row["destination_part"]}'
                    ] for row in helpers
                }
                self.assertEqual(len(helpers), len(allocate_actor_scaling(
                    plan, self.npcs, parents
                )))
                requirement = plan["boss_emevd_ffx_requirements"][0]
                self.assertEqual((13404840, ids.player_warp_event, LUDWIG_EFFECT,
                                  LUDWIG_EFFECT_OCCURRENCE_COUNT),
                                 (requirement["source_event_id"],
                                  requirement["destination_event_id"],
                                  requirement["effect_id"],
                                  requirement["occurrence_count"]))
                merge = plan["boss_ffx_merges"][0]
                self.assertEqual(SOURCE_FFX_FILE, merge["source_file"])
                self.assertEqual(SOURCE_FFX_SHA256, merge["source_sha256"])
                self.assertEqual(DESTINATION_FFX[arena.key],
                                 (merge["destination_file"],
                                  merge["destination_sha256"]))

    def test_rejects_allocation_source_and_native_pin_drift(self):
        arena = ARENAS[0]
        ids = arena_ludwig_allocation(arena)
        with self.assertRaisesRegex(ValueError, "collides"):
            patch_ludwig_donor(
                arena, self.destinations[arena.key], self.ludwig,
                replace(ids, phase_21=ids.phase_20),
            )
        with self.assertRaisesRegex(ValueError, "collides"):
            patch_ludwig_donor(
                arena, self.destinations[arena.key], self.ludwig,
                replace(ids, phase_two_low_health=ids.limb_event + 1),
            )
        with self.assertRaisesRegex(ValueError, "native group"):
            patch_ludwig_donor(
                arena, self.destinations[arena.key], self.ludwig,
                replace(ids, readiness_event=12995810),
            )
        with self.assertRaisesRegex(ValueError, "Ludwig donor"):
            patch_ludwig_donor(
                arena, self.destinations[arena.key],
                self.ludwig.replace("SetSpEffect(3400801, 5333, false)",
                                    "SetSpEffect(3400801, 5334, false)"),
            )
        missing = [slot for slot in self.slots if slot.entity_id != PHASE_TWO]
        with self.assertRaisesRegex(ValueError, "exact source actor"):
            native_plan_ludwig_donor(
                arena, missing, self.npcs, self.effects, "missing-phase"
            )

    def test_all_six_actual_decompiled_outputs_compile_when_available(self):
        compiler = ROOT / "work" / "DarkScript3" / "DarkScript3.exe"
        events = ROOT / "work" / "boss-shuffle-validation" / "events"
        names = {"common.emevd.dcx", "m34_00_00_00.emevd.dcx",
                 *(arena.event_file.removesuffix(".js") for arena in ARENAS)}
        if not compiler.is_file() or any(not (events / name).is_file() for name in names):
            self.skipTest("pinned DarkScript/original event fixture unavailable")
        self.assertEqual(
            "c86fd23ee28f7d39032a5bc792f9510bbd171ca72de1c547d956fe5e161d54de",
            hashlib.sha256(compiler.read_bytes()).hexdigest(),
        )
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            original, source = work / "original", work / "source"
            original.mkdir()
            for name in names:
                shutil.copyfile(events / name, original / name)
            subprocess.run([
                str(compiler), "/cmd", "-decompile", "-game", "bb",
                "-indir", str(original), "-outdir", str(source), "-force", "-silent",
            ], check=True)
            actual_donor = (source / "m34_00_00_00.emevd.dcx.js").read_text(
                encoding="utf-8-sig"
            )
            m23_original = (source / "m23_00_00_00.emevd.dcx.js").read_text(
                encoding="utf-8-sig"
            )
            for selected, suffix in (
                (tuple(a for a in ARENAS if a.key != "darkbeast-paarl"), "main"),
                ((next(a for a in ARENAS if a.key == "darkbeast-paarl"),), "paarl"),
            ):
                (source / "m23_00_00_00.emevd.dcx.js").write_text(
                    m23_original, encoding="utf-8-sig"
                )
                for arena in selected:
                    path = source / arena.event_file
                    current = path.read_text(encoding="utf-8-sig")
                    path.write_text(
                        patch_ludwig_donor(arena, current, actual_donor),
                        encoding="utf-8-sig",
                    )
                output = work / ("output-" + suffix)
                subprocess.run([
                    str(compiler), "/cmd", "-compile", "-game", "bb",
                    "-indir", str(source), "-outdir", str(output), "-force", "-silent",
                ], check=True)
                self.assertTrue((output / "m23_00_00_00.emevd.dcx").is_file())


if __name__ == "__main__":
    unittest.main()
