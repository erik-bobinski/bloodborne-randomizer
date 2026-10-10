# Ludwig under boss shuffle

Relocated Ludwig has three adapters: the generic donor at Cleric Beast, Blood-Starved
Beast, Paarl, Amelia, Amygdala and Ebrietas (`ludwig_donor.py`), and dedicated ones
for Shadows of Yharnam (`ludwig_shadows_contract.py`) and Orphan of Kos
(`ludwig_orphan_contract.py`).

## What players saw

| Build | Arenas | Observed |
| --- | --- | --- |
| main, 0.2.0.9 | generic donor | Accursed idles, no health bar, no AI (Cleric, Paarl, BSB) |
| main, 0.2.0.9 | Shadows | Accursed only; reported as "worked normally" twice |
| 0.2.0.10, 0.2.0.11 | BSB | Holy Blade, sword drawn, full health, on arrival |
| Oct 4 damage gate | BSB | Accursed opens; first hit swaps to the Holy Blade |
| Oct 4 vanilla parking | BSB | Early Holy Blade again |
| 0.2.0.10 Shadows | Shadows | Accursed fights to about half, then an empty Holy Blade bar |

## Causes

1. **Unstored flags.** Every adapter kept its phase graph in synthetic groups
   (12990, 12991, 12993, 12995). The live readbacks in
   `gascoigne-flag-bank-readback.json` and `paarl-gascoigne-flag-bank-readback.json`
   show those groups absent: `SetEventFlag` is a no-op and an event's completion flag
   is never stored. The generic donor's readiness event therefore never completed, so
   AI and the health bar never started. At Shadows and Orphan the threshold event's
   completion never released the transition.
2. **Decimal corruption.** Each adapter's `_remap` re-rendered every integer token, so
   the Holy Blade's `0.067` and `0.033` low-health thresholds became `0.67` and `0.33`
   in the emitted events.
3. **Limb slot collisions.** The limb controller runs in slots 0-2, completing
   `limb_event`, `+1` and `+2`. Those were the IDs of the low-health and effect events.
4. **m34-only transition content.** Shadows kept Ludwig's cutscene, the player warp to
   region 3402807 and the warps to 3402900 and 3402806. None of these exist in m27, so
   the Holy Blade never appeared. Flag 9180 was also left ON.
5. **Early Holy Blade (0.2.0.10/0.2.0.11).** At BSB the phase threshold
   `HPRatio(Accursed) < 0.5` passed at spawn, whether the Holy Blade body sat on the
   anchor or was parked below. At Shadows the same check timed correctly. The engine
   reason is not proven. Every failing build also forced backread state on the Accursed
   (`SetCharacterBackreadState(P1, false)` plus a default-backread change), which the
   working Shadows adapter never did. HP scaling does not separate the two arenas,
   since both are scaled below half (x0.349 at BSB, x0.401 at Shadows), and the BSB
   checkpoint carries no flags in the new ranges.

## Fix

- Each adapter allocates in the flag group of its arena's own health-bar event:
  12414960+ (Cleric), 12304950+ (BSB), 12304963+ (Paarl), 12404960+ (Amelia),
  13304960+ (Amygdala), 12424960+ (Ebrietas), 12704950+ (Shadows) and
  13604950+ (Orphan). Each allocation is checked against every original operand and
  the other arena in the same map. Limb slots are kept clear, and the constructor
  clears all phase-graph flags so each attempt starts as the Accursed.
- The design follows m34. The Holy Blade body is parked 103.8 m below the Accursed,
  enabled, frozen, and loaded on the same collision part, so it receives the
  Accursed's referred damage. The Accursed's backread state is left alone.
- The phase-two threshold also requires the parked pool body below half health.
  Vanilla keeps the two ratios equal, so this changes nothing there, but an anomalous
  Accursed ratio can no longer open the Holy Blade on its own. If referral ever fails,
  the fight degrades to an Accursed-only kill rather than an early swap.
- The transition copies the live Accursed's floor to the Holy Blade before hiding the
  Accursed. The cutscene, m34 regions and flag 9180 are removed.
- Remaps leave float digits alone.
- Ludwig at BSB and Paarl had been refused by effect preflight: ten m34 and m23 FXRs
  differ. The release's pinned literal-isolation proof is ported to
  `ludwig_ffx_collision.py` and the native writer, so Old Yharnam keeps its own copies.
  Routes sharing a bank pair with different merge policies now report an effect
  conflict, so pooled seeds re-roll instead of failing composition.

## Verification

- Native builds from the owner's 01.09 originals pass all eight Ludwig routes, with
  8 to 11 verified files each. A decompile of the compiled BSB, Shadows and Cleric
  events matches the intended threshold, transition, decimals and resets.
- The catalogue was refreshed against the 01.09 originals and unioned with the
  committed catalogue, keeping its 38 two-revision source witnesses. Main's catalogue
  lacked the 01.09 recipes for the Ludwig and Lady Maria health events at the base
  arenas, so those seeds failed with `no reviewed native recipe` from 01.09 originals.
  The union compiles every route for both witnessed revisions and the research bundle.
  #530 makes per-layer refreshes and tests the standard; regenerate with that tool once
  both land.
- Gameplay is unverified. Retest at BSB (where the early swap reproduced) and at
  Shadows: the Accursed should fight to half health, then turn into a visible
  Holy Blade at the same health; the Holy Blade staggers near 35%, 6.7% and 3.3%;
  and killing either form clears the fog.
