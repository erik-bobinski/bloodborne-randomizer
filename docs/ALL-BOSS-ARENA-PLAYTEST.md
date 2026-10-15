# All-boss arena playtest expansion

The owner-admitted adapter graph contains all 660 non-native combinations of
the 31 implemented donor identities and 22 story/DLC receiving arenas. Native
identities remain vanilla controls. This adds 292 pairings over the previous
368-route release. Chalice maps are outside this expansion. Loran Darkbeast is
still an unavailable donor variant; it has no implemented source package.

Existing specialized adapters retain precedence. New adapters transport a
source-pinned combat package through the receiver's lifecycle, including
alternate map states, helpers, phase bodies and authored regions/generators.
Native event recipes cover both the bundled and installed 1.09 event sources.
Registration and successful construction are not gameplay passes.

## Testing priorities

Run `tools/triage_boss_matrix.py` against the active smoke suite. Its report
preserves recorded outcomes and distinguishes registration, checkpoint/control
availability and gameplay risk. See [risk CLI documentation](BOSS-RISK-TRIAGE.md).

Test missing vanilla controls first, then concentrate on:

- Large or jumping bosses in Micolash, Hemwick, Maria, Logarius, Cleric or BSB.
- Ludwig/Gascoigne/Celestial phase handoffs: trigger, placement, health carryover
  and both actors' effects.
- Rom, Witch, Living Failures, Shadows and One Reborn: every helper appears,
  remains reachable, and participates correctly in completion.
- Scripted donors such as Micolash and Wet Nurse: entry, active combat and
  termination without dependence on the original chase or teleport regions.
- Visual effects, including character effects and projectile trails. Bank-byte
  checks do not establish runtime area/subarea precedence or recursive FXR
  resource closure. Paarl and Ebrietas ports particularly need visual inspection.

Lower-risk untested pairs remain untested, not passed. Previous passes retain
their recorded build and notes and do not prove unrelated combinations.

## Micolash's native puppets

The native controller `12604890` makes sixteen chase puppets immortal. Replaced
Micolash encounters now retire those exact initialized puppets on map load,
clearing their immortality and disabling their AI and actors. Other map enemies,
Wet Nurse's encounter and vanilla Micolash are not modified by this cleanup.

## Variety sample

The deterministic 1,000-seed graph sample after expansion had a worst pairing
frequency of 6.9% in the good-boss pool and 7.0% in the reviewed pool. This is a
matcher sample before effect-bank compatibility preflight; it is not a claim
that every sampled seed was built or played. The existing pool rosters remain
unchanged; the expansion opens their receiving edges.
