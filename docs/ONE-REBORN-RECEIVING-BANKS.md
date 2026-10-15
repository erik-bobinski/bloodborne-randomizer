# One Reborn receiving bank delivery

Gascoigne's generic area-bank retarget collided on effect 610502 when importing
the whole original m28 bank into m24. This effect is a required typed c1050
caster root, so preserving the destination's variant by excluding that source
root would violate the donor proof.

The new delivery helper retains every character and Bullet requirement and
uses the pinned receiving subarea bank for newly admitted arenas. Gascoigne
uses m24_01, the same conflict-free bank already used by Cleric. All six older
destination choices remain in the proof. All 22 declared destination closures
were checked with the native writer's full-bank preflight and returned zero
conflicts; all 32 unique declared character/projectile roots remain required.
The validation summary pins the proof, writer and destination bank hashes.

`apply_character_effect_delivery(plan, arena_key)` must run after projectile
finalization for a One Reborn port. It rebuilds the complete multipart character
roster, redirects typed projectile requirements, retains all previously
required m28 effect IDs and replaces their old area merge with the pinned
destination merge. Its marker allows repeat projectile finalization to reuse
that pinned destination instead of restoring the colliding area bank.

The native Bullet validator permits either the actor's exact area bank or
its exact subarea bank. Unrelated subareas and areas remain rejected. Required
root bytes are verified against originals by the existing final delivery
checks; no new omission policy or effect-ID remapping is used.

These are construction and direct-root delivery proofs. They do not establish
recursive FXR dependencies or game runtime area/subarea precedence. Playtest
all caster projectiles and body effects at each new receiving arena before
claiming visual correctness. Full route builds also validate actor placement,
serialization and additional effect merges outside this bank-only audit.
