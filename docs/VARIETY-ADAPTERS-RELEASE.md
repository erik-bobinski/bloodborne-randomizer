# Paarl and Logarius variety ports

This release port adds 15 directed pairings to the current main-branch pool. It registers only these pairings; the broader testing-branch expansion and geometry experiments are not included.

| Donor | New receiving arenas |
| --- | --- |
| Darkbeast Paarl | Hemwick, Shadows of Yharnam, Rom, One Reborn |
| Martyr Logarius | Hemwick, Shadows of Yharnam, Rom, One Reborn, Micolash, Celestial Emissary, Gehrman, Moon Presence, Ludwig, Living Failures, Orphan |

Each route extracts the pinned Cleric combat package and composes it with the destination's native entry, fog, rewards, completion and helper retirement. Logarius carries his sword and effect owner into every physical map state; helper scaling follows the receiving primary. Paarl retains limb and phase controllers, with backread guards before startup. No new collision or visible geometry is authored.

The new ports also use the testing branch's source-pinned entry corrections: persistent completed entry restores Micolash's start flag; Rom starts from lake entry rather than waiting for damage against an invincible replacement; Celestial's hidden replacement is enabled and loaded before combat. These corrections are applied only through the new variety recipes. Existing routes are not removed or rewritten.

Old direct-build gates now accept registered recipes for Hemwick, Shadows, Celestial and Living Failures, while preserving rejection of unimplemented pairs. Exact installed-original source variants and freshly compiled event recipes are added to the native catalog without replacing existing witnesses.

Sampling the same string seeds 0–999 with self placements disabled grows the selectable graph from 258 to 273 routes and observed pairings from 186 to 216. Both samples produce 1,000 distinct layouts. Hemwick receives Logarius 41 times and Paarl 29 times; Gascoigne falls from 892 to 858 appearances. These are assignment results before asset preflight, not gameplay validation. The sample is recorded in `research/validation/variety-release-seed-sample.json`.

Full build verification and test results are recorded in `research/validation/variety-release-port.json`. Native compilation, hash checks and static actor/effect checks do not establish geometry fit or runtime combat. Playtest entry, startup, phases, attacks, helpers, death, fog clearance and onward access for each new pair.

The updated main-branch base includes the submodule-collection correction from PR #517 and Gascoigne's phase-health correction from PR #518. Frozen packages still need rebuilding; source-only changes do not update an already downloaded launcher.
