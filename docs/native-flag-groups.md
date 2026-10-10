# Boss adapter flags in stored groups

Bloodborne keeps event flags in 1000-flag groups (`flag // 1000`) and only stores
flags in the groups it allocates. The read-only live probes in
`gascoigne-flag-bank-readback.json` and `paarl-gascoigne-flag-bank-readback.json`
found groups 12990 and 12995 absent. There, `SetEventFlag` does nothing, `EventFlag`
reads false, and an added event's own completion flag is never stored, so
`WaitFor(EventFlag(X))` hangs forever. No original event uses any group from 12990
to 12997.

PR #533 moved relocated Ludwig out of those groups. This change does the same for
every other reviewed boss route.

## Audit

`python -m tools.audit_boss_flags --output docs/native-flag-groups-audit.json`
runs every reviewed route through its adapter and records how each ID in
12990000-12997999 reaches the flag store:

- whether it is an event, and which slots initialize it;
- what reads it: `wait`, `end` (`EndIf`), `branch`, `condition`, a batch or
  event-value `range`, or the event's own `this-event` / `this-event-slot`;
- whether anything writes it;
- which other events' slot completions land on it;
- the module field that names it, and its native ID after relocation.

The audit covers 164 of the 368 reviewed routes, with 546 distinct IDs across 49
adapter modules. Of those IDs, 223 are read, including 105 events whose
completion something reads. Every read of a flag in 12990-12997 sees OFF.

| Adapters | Routes | What reads an unstored flag |
| --- | --- | --- |
| Arena contracts for Gehrman, Moon Presence, Micolash, Ludwig, Laurence, Lady Maria and Orphan of Kos, with Cleric Beast, BSB, Paarl, Amelia, Amygdala or Ebrietas as donor | 40 | The arena's health-bar event waits for the activation or readiness event to complete. The donor gets no AI or health bar, as relocated Ludwig did. |
| `micolash_donor` | 6 | The health-bar event waits for Micolash's readiness event. |
| `orphan_donor` | 6 | The death bridge waits on the combat-ready flag before it ties either body's death to the arena's completion. |
| `logarius_donor` | 9 | At Laurence's arena he waits on a readiness flag; elsewhere only the lifecycle `ThisEvent` and the entry-notification branch read his IDs. |
| `one_reborn_donor`, `one_reborn_shadows_contract` | 7 | Caster-count waits, plus phase-two and limb branches. |
| `wet_nurse_donor`, `wet_nurse_logarius_contract` | 7 | Six warp waits; the support-wave branches never see their flags. |
| `living_failures_laurence_contract`, `living_failures_maria_contract` | 6 | Wave, generator and combat-count waits. |
| `rom_ebrietas_contract` | 1 | Waves two and three wait on flags the phase event sets. |
| `witch_one_reborn_contract` | 1 | 27 read IDs: visibility, warp, minion, summon and shutdown flags. |
| `celestial_donor`, `celestial_rom_contract` | 7 | Wait on the giant-phase event. |
| `bsb_*` pair contracts, `amygdala_celestial_emissary_contract` | 5 | Phase two waits on phase one's completion. |
| `boss_contracts` (Amygdala, Ebrietas or Amelia at Cleric Beast) | 3 | Phase two waits on the first phase event's completion. |
| `final_boss_donors`, `laurence_donor`, `encounter_recipes` (Maria), `gascoigne_witch_contract`, `orphan_gascoigne_contract`, `amelia_witch_contract`, `micolash_gehrman_contract`, `micolash_moon_contract` | 31 | Health-initialized, phase-marker and notification branches. |
| `shadows_orphan_contract`, `shadows_celestial_contract`, `laurence_living_failures_contract`, `laurence_ludwig_contract`, `ludwig_arena`, `logarius_wet_nurse_contract` | 12 | Mostly `ThisEvent`/`ThisEventSlot`, which only matters after a reload. |

Nine modules never read their IDs, so the absent groups did not affect them:
`chalice_beast_donors`, `chalice_giant_bloodletting_donors`, `chalice_rom`,
`chalice_one_reborn`, `ebrietas_rom_contract`, `gehrman_micolash_contract`,
`moon_micolash_contract`, `maria_living_failures_contract` and
`paarl_wet_nurse_contract`. They are relocated as well, so every route follows one
rule.

Twelve modules that spell logical IDs are not reached by any reviewed route,
because an encounter recipe or a newer adapter handles the pair first:
`arena_port`, `bsb_laurence_contract`, `bsb_logarius_contract`, `bsb_maria_contract`,
`celestial_arena_contract`, `celestial_paarl_contract`, `laurence_arena`,
`logarius_contract`, `one_reborn_ebrietas_contract`, `orphan_contract`,
`paarl_logarius_contract` and `wet_nurse_bsb_contract`. The same is true of the
Ludwig, Orphan, Laurence, Maria and Gascoigne allocations in
`build_boss_encounters.py`. If any of these is dispatched again, it goes through the
same relocation.

### Slot completions on other IDs

An event initialized in slot N completes flag `ID + N`. The original game spaces
slotted events so these never meet; 8 of its 2,797 slot instances land on another
event. Many adapters instead number copied events consecutively. In the logical
layouts, 265 IDs are also another event's slot completion, and 79 of those are read
or written, across 20 modules. Nothing was stored, so these collisions were
invisible. Once the flags are stored they would act:

- Rom at Ebrietas: spider controllers 12991904-06 each run 30 slots. Slots 4 and 5
  complete 12991908 and 12991909, the flags that release waves two and three, so
  the first spiders to finish would start later waves early.
- The seven arena contracts: attachment slots complete `ACTIVATION_EVENT`, so a
  limb or cloth controller could stand in for activation.
- Witch at One Reborn: the eight warp slots complete the post-warp, minion-count,
  minion-watch, summon and generator events.

## Fix

`tools/bb_enemizer/native_flags.py` gives each arena a 100-flag window inside the
group of its own health-bar event:

| Map | Arena windows |
| --- | --- |
| m21 | Gehrman 12104400, Moon Presence 12104500 |
| m22 | Witch 12204300 |
| m23 | Blood-starved Beast 12304600, Paarl 12304300 |
| m24_00 | Amelia 12404300 |
| m24_01 | Cleric Beast 12414104, Gascoigne 12414224 |
| m24_02 | Ebrietas 12424500, Celestial Emissary 12424600 |
| m25 | Logarius 12504300 |
| m26 | Wet Nurse 12604400, Micolash 12604500 |
| m27 | Shadows 12704300 |
| m28 | One Reborn 12804100 |
| m32 | Rom 13204300 |
| m33 | Amygdala 13304200 |
| m34 | Ludwig 13404500, Laurence 13404600 |
| m35 | Lady Maria 13504000, Living Failures 13504600 |
| m36 | Orphan 13604300 |

Each window lies in a group that holds original event IDs. It contains no literal
from the original EMEVD or MSB inventory, no fixed project allocation (Ludwig's
12304950+, Gascoigne's 12414780+) and no activation latch (12304980/81, for
example). It is also disjoint from both project blocks of the other arena in the
same event file: that arena's window here, and its 96-flag receiver block in
`stable_arena_adapter`. Routes at one arena never share a seed, so a window may
overlap its own arena's receiver block. Paarl, Cleric Beast, Gascoigne and One Reborn
do, because their groups have no other free run of 100.

`patch_pair_events` passes each adapter's output through `relocate_route`:

- every event gets one native ID per slot it is initialized in, so no slot
  completion reaches another ID;
- event-value and batch ranges stay contiguous, including ranges passed through
  initializer parameters;
- independent flags get one ID each;
- the destination constructor clears every relocated flag before anything is
  initialized.

A load therefore starts exactly as before, with every one of these flags OFF.
The only difference is that waits on them can now complete during the attempt.

The relocation refuses anything it cannot place without guessing: a literal that
reads another event's slot completion, a non-literal initializer slot, an ID with no
event-flag role, or a route that needs more than its window. `_build_once`
translates the route's plan with the same mapping (for example the effect
requirements' `destination_event_id`) and records it as
`boss_contract.native_flag_relocation`. Plans can also hold logical numbers that
the event text never uses, such as unused allocation fields and MSB generator event
IDs. Those are not event flags, so they are left as they are.

Every route at one arena now shares that arena's window, so a native event ID no
longer identifies one event definition across routes. `build_native_event_catalog`
used to encode an `$InitializeEvent` against the first definition it had seen for
the callee's ID. It now compiles each event body and constructor statement against
the callees of the route that emitted it, and fails if one statement or body would
need two encodings. The refresh hit this as an Int16 overflow before the change, and
reports no conflicts after it.

## Verification

- `tests/test_native_flags.py` checks the window table, the layout rules and every
  reviewed route. It asserts that no logical ID remains, that every added event and
  flag is in a group holding original event IDs, that nothing lands in the other
  arena's window, that no relocated slot completes another unit, and that every
  relocated flag is reset before the first initializer. It also checks that the
  largest route at each arena composes with the largest at the other arena in its
  map. With relocation disabled, the route checks fail for all 164 routes.
- The catalogue was regenerated with #530's two-layer refresh (the base events, then
  the 1.09 update staged over them) and the pinned DarkScript 3.6.3 oracle. Its
  source witnesses and layers are identical to main's. `tests/test_native_events.py`
  passes for all 368 routes on both layers.
- Native builds from the owner's 01.09 originals passed for 37 single routes and for
  `good` and `reviewed` seeds 1-4. The single routes cover every relocated family
  and one route from each new expansion adapter. In the pooled builds, Ludwig and
  Laurence (m34), Wet Nurse and Micolash (m26), Gehrman and Moon Presence (m21), and
  Cleric Beast and Gascoigne (m24_01) were each relocated together. Each kept its own
  window, and the compiled constructors clear every planned flag.
- For Rom at Ebrietas, the compiled EMEVD has no logical IDs and clears all 97 window
  flags first. The spider controllers sit at 12424504, 12424534 and 12424564, 30
  flags apart.
- `python tools/run_tests.py --expect-file tests/expected_counts.tsv` ran 2383 tests:
  all pass, 99 skipped. Its one gate failure is `test_launcher_external`: three
  symlink and case-folding tests that this Windows account cannot run and CI's Linux
  runner does.

None of this has been played. Retest the encounters below.

## Retest

Where a boss used to idle, it should now wake and show a health bar when the fight
starts. A second death or reload should restart from the first phase.

1. A base-game donor in a DLC or final arena: Cleric Beast at Gehrman, Moon Presence,
   Micolash, Laurence, Lady Maria or Orphan, or Amygdala at Ludwig. Expect AI and a
   health bar.
2. Micolash at a base arena (Cleric Beast, Amelia, BSB). Expect AI and a health bar.
3. Rom at Ebrietas. Waves two and three should start at Rom's thresholds, not when
   spiders die.
4. Witch of Hemwick at One Reborn. The second Witch, warps, minions and summons
   should cycle.
5. Wet Nurse at a base arena. Expect warps and support waves.
6. Living Failures at Cleric Beast or Lady Maria. Waves should spawn.
7. The One Reborn at a base arena. Casters and phase two should work.
8. Orphan at a base arena. Killing either form should clear the fog and complete the
   arena. Logarius at Laurence's arena should wake.
9. Celestial Emissary at Paarl or Rom. The giant phase should start.
10. Blood-starved Beast at Celestial, Living Failures, Orphan or Wet Nurse. Phase two
    should start.

## Coordination

- This branch is rebased on main after #529-#533. The 95 routes those expansions
  added allocate natively through `stable_arena_adapter` and carry no logical IDs.
  Any later adapter that allocates in 12990000-12997999 goes through the same
  relocation.
- The catalogue is regenerated with #530's two-layer refresh (base events, then the
  1.09 update staged over them). Whichever later PR changes adapter output must
  regenerate it the same way.
- The harness snapshots under `work/harness-update-2026-10-06*` carry a separate
  native-flag change for the Micolash arena (12604032-12604072). It does not overlap
  the Micolash window.
