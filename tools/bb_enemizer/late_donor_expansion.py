"""Explicit Orphan and Maria receiver ports with typed and projectile effects."""
from functools import cache
from .boss_contracts import CLERIC_ARENA
from .encounter_recipes import EncounterRecipe, _baseline_reusable_recipes
from .hemwick_donors import finish_variety_entry, retarget_combat_requirements
from .stable_donor_expansion import CanonicalStablePayload
from .stable_arena_adapter import _text, receiving_arena, patch_canonical_donor, plan_canonical_donor

DESTINATIONS = {
    'orphan-of-kos': ('celestial-emissary', 'gehrman', 'lady-maria', 'laurence',
        'living-failures', 'ludwig', 'martyr-logarius', 'mergos-wet-nurse', 'micolash',
        'moon-presence', 'rom', 'shadows-of-yharnam', 'the-one-reborn', 'witch-of-hemwick'),
    'lady-maria': ('celestial-emissary', 'father-gascoigne', 'gehrman', 'ludwig',
        'martyr-logarius', 'mergos-wet-nurse', 'micolash', 'moon-presence', 'orphan-of-kos',
        'rom', 'shadows-of-yharnam', 'the-one-reborn', 'witch-of-hemwick'),
}


@cache
def canonical(donor):
    if donor not in DESTINATIONS:
        raise ValueError('unreviewed late combat donor')
    return _baseline_reusable_recipes()[('cleric-beast', donor)]


def payload(donor, source, slots=None, npcs=None, effects=None, seed='late-expansion'):
    recipe = canonical(donor)
    original = _text(CLERIC_ARENA.event_file)
    plan = {} if slots is None else recipe.native_plan(slots, npcs, effects, seed)
    return CanonicalStablePayload(donor, CLERIC_ARENA.key, original, recipe.patch(original, source), plan)


def patch_donor(arena, donor, destination, source):
    if arena not in DESTINATIONS.get(donor, ()):
        raise ValueError('unreviewed late donor receiving arena')
    patched = patch_canonical_donor(arena, payload(donor, source), destination)
    return finish_variety_entry(arena, donor, destination, patched)


def plan_donor(arena, donor, slots, npcs, effects, seed):
    if arena not in DESTINATIONS.get(donor, ()):
        raise ValueError('unreviewed late donor receiving arena')
    combat = payload(donor, _text(canonical(donor).donor.event_file), slots, npcs, effects, seed)
    plan = plan_canonical_donor(arena, combat, slots, npcs, effects, seed)
    retarget_combat_requirements(arena, combat, plan)
    from .late_donor_character_ffx import apply_character_effect_delivery
    from .bullet_ffx import apply_bullet_effect_delivery
    apply_character_effect_delivery(plan)
    if apply_bullet_effect_delivery(plan):
        raise ValueError('Orphan/Maria receiver requires complete projectile-effect delivery')
    plan['boss_contract']['receiving_adapter'] = 'late-donor-pinned-combat-v1'
    return plan


def recipes():
    for donor, destinations in DESTINATIONS.items():
        for arena in destinations:
            yield EncounterRecipe(
                receiving_arena(arena), canonical(donor).donor, 'late-donor-pinned-combat-v1',
                lambda destination, source, a=arena, d=donor: patch_donor(a, d, destination, source),
                lambda slots, npcs, effects, seed, a=arena, d=donor:
                    plan_donor(a, d, slots, npcs, effects, seed), lambda slots: [])
