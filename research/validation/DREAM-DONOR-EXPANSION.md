# Gehrman and Moon Presence receiving expansion

Gehrman and Moon Presence each gain 13 receiving adapters, bringing each donor
to all 21 nonidentity story/DLC encounter slots. Native identity encounters keep
their vanilla implementation. Their original fights share the Hunter's Dream
map (`m21_00_00_00`) but have distinct actors, entry events and completion events;
the randomizer continues to represent those progression slots separately.

The new receivers are Gascoigne, Hemwick, Shadows, Rom, One Reborn, Logarius,
Celestial Emissary, Wet Nurse, Ludwig, Laurence, Living Failures, Maria and Orphan.
The existing six reusable adapters and two specialized routes per donor are
retained. No other donors gain eligibility, and no chalice receiving maps are added.

Combat is extracted through each donor's pinned Cleric adapter and combined
with the receiver's lifecycle. Gehrman's physical event-target helper follows
every receiving map state. Receiving completion events remain unchanged; source
combat controls phases and the donor health-bar labels. Rom and Celestial entry
corrections apply to their new routes. These are native receiving anchors, not
a collision-mesh fit certification.

Projectile-effect requirements now survive boss-plan and ordinary/boss-plan
composition. The native writer validates their source actor, behavior/Bullet
parameters and effect roots, includes them in exact merge coverage, verifies
delivered effects, and records them in the receipt. Original Bullet rows are
retained. This does not assert recursive FXR closure or live visual correctness.

## Validation

The pinned DarkScript 3.6.3 oracle compiled all 26 new routes: 319 event bodies
and 5,651 literal statements. Native catalog coverage is 341 routes.

Complete native builds and output hashes are recorded in
`dream-donor-expansion.json`. The extra composition fixture combines Gehrman at
Gascoigne and Moon Presence at Hemwick through the production build pipeline;
only route selection is supplied by the fixture.

Focused Python checks pass: 11 adapter/registry/quality tests, 27 donor/native/
pool/prior-expansion tests (one optional compiler fixture skipped), and 25
composition/quality tests. The native writer integration suite also passes.

In the same 1,000 string seeds `0..999`, with self placement disabled and before
asset preflight, observed pairings increase from 254 to 282. The worst pairing
falls from 77.4% to 61.6% (Ludwig at Shadows). Gehrman's peak is 12.5%; Moon
Presence's is 13.8%. See `dream-donor-seed-sample.json`.

These new routes still require live playtesting. Prioritize Gehrman's phase
transition and bullet attacks, Moon Presence's limb/player-effect behavior,
Hemwick arena fit, and entry/retry at Rom, Celestial and Gascoigne.
