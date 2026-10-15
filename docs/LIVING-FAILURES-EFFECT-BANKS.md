# Living Failures effect bank collision isolation

The original m35 bank contains differing Micolash variants at IDs 626200,
626210, 626217, 626220, 626221, 626223 and 626224. Its whole-bank union collides
with the m22, m23 and m28 receiving area banks. Living Failures' five required
MapSFX meteor roots are 640320–640324 and do not intersect those variants.

The finalizer uses the existing pinned m35 literal isolation closure for these
three destinations. It preserves the destination variants while retaining all
338 other original source FXRs and every required meteor root. The native
writer checks the original bank hashes and every byte offset of every retained
FXR for excluded-ID literals. It refuses any excluded ID that becomes a
required root. No original required effect is suppressed or remapped.

The existing m35→m22 and m35→m28 closure proofs now allow the witnessed Living
Failures c4030/c4031 NPC bindings as well as Maria. The m35→m23 destination
has the same source exclusion closure with its own exact destination hash.
All 13 receiving story area-bank closures passed native preflight; the three
colliding destinations used isolation, and the other ten retained whole-bank
unions. The committed validation report records source/destination hashes and
policies. Context actors in that bank audit are synthetic; full native route
builds use the real donor bindings and MapSFX witnesses.

Call `apply_living_failures_effect_delivery(plan)` after projectile finalization
for a Living Failures port. The typed SFX event records and all required root
IDs remain unchanged. The proof is conservative literal isolation, not a
recursive FXR parser. Runtime effects and bank precedence still require
playtesting.
