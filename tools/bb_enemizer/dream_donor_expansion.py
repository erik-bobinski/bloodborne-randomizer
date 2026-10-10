"""Explicit Gehrman and Moon Presence ports through their pinned combat adapters.

Their native encounters share m21, but remain distinct progression slots. Each
receiver owns entry, completion and geometry; source combat and effects follow
the donor. Native identity pairs retain the vanilla encounter.
"""
from functools import cache

from .boss_contracts import CLERIC_ARENA
from .encounter_recipes import EncounterRecipe, _baseline_reusable_recipes
from .hemwick_donors import finish_variety_entry, retarget_combat_requirements
from .stable_arena_adapter import (
    _text, receiving_arena, patch_canonical_donor, plan_canonical_donor,
)
from .stable_donor_expansion import CanonicalStablePayload

DONORS = ('gehrman', 'moon-presence')
DESTINATIONS = (
    'celestial-emissary', 'father-gascoigne', 'lady-maria', 'laurence',
    'living-failures', 'ludwig', 'martyr-logarius', 'mergos-wet-nurse',
    'orphan-of-kos', 'rom', 'shadows-of-yharnam', 'the-one-reborn',
    'witch-of-hemwick',
)


@cache
def canonical(donor):
    if donor not in DONORS:
        raise ValueError('unreviewed Hunter\'s Dream combat donor')
    return _baseline_reusable_recipes()[('cleric-beast', donor)]


def payload(donor, source, slots=None, npcs=None, effects=None, seed='dream-expansion'):
    recipe = canonical(donor)
    original = _text(CLERIC_ARENA.event_file)
    plan = {} if slots is None else recipe.native_plan(slots, npcs, effects, seed)
    if slots is not None:
        additions = recipe.actor_requirements(slots)
        if additions:
            plan['boss_actor_additions'] = additions
    return CanonicalStablePayload(
        donor, CLERIC_ARENA.key, original, recipe.patch(original, source),
        plan,
    )


def patch_donor(arena, donor, destination, source):
    if arena not in DESTINATIONS:
        raise ValueError('unreviewed Hunter\'s Dream donor receiving arena')
    patched = patch_canonical_donor(arena, payload(donor, source), destination)
    return finish_variety_entry(arena, donor, destination, patched)


def plan_donor(arena, donor, slots, npcs, effects, seed):
    if arena not in DESTINATIONS:
        raise ValueError('unreviewed Hunter\'s Dream donor receiving arena')
    combat = payload(donor, _text(canonical(donor).donor.event_file), slots, npcs, effects, seed)
    plan = plan_canonical_donor(arena, combat, slots, npcs, effects, seed)
    retarget_combat_requirements(arena, combat, plan)
    from .bullet_ffx import apply_bullet_effect_delivery
    if apply_bullet_effect_delivery(plan):
        raise ValueError('Hunter\'s Dream donor requires complete projectile-effect delivery')
    plan['boss_contract']['receiving_adapter'] = 'dream-pinned-combat-v1'
    return plan


def recipes():
    for arena in DESTINATIONS:
        for donor in DONORS:
            yield EncounterRecipe(
                receiving_arena(arena), canonical(donor).donor, 'dream-pinned-combat-v1',
                lambda destination, source, a=arena, d=donor: patch_donor(a, d, destination, source),
                lambda slots, npcs, effects, seed, a=arena, d=donor:
                    plan_donor(a, d, slots, npcs, effects, seed),
                lambda slots: [],
            )
