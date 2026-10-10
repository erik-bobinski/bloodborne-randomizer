"""Explicit further ports for Paarl and Logarius using pinned combat seams.

These are build-validated ports, not gameplay or collision-fit claims. Paarl
at Celestial Emissary and Living Failures is withheld for native FX conflicts.
"""
from .encounter_recipes import EncounterRecipe
from .hemwick_donors import _canonical, _payload, retarget_combat_requirements, finish_variety_entry
from .stable_arena_adapter import _text, receiving_arena, patch_canonical_donor, plan_canonical_donor

DESTINATIONS = {
    'darkbeast-paarl': ('shadows-of-yharnam', 'rom', 'the-one-reborn'),
    'martyr-logarius': ('shadows-of-yharnam', 'rom', 'the-one-reborn',
        'micolash', 'celestial-emissary', 'gehrman', 'moon-presence',
        'ludwig', 'living-failures', 'orphan-of-kos'),
}


def _require(arena, donor):
    if arena not in DESTINATIONS.get(donor, ()):
        raise ValueError('unreviewed well-behaved donor destination')


def patch_donor(arena, donor, destination, source):
    _require(arena, donor)
    patched = patch_canonical_donor(arena, _payload(donor, source), destination)
    return finish_variety_entry(arena, donor, destination, patched)


def plan_donor(arena, donor, slots, npcs, effects, seed):
    _require(arena, donor)
    recipe = _canonical(donor)
    payload = _payload(donor, _text(recipe.donor.event_file), slots, npcs, effects, seed)
    plan = plan_canonical_donor(arena, payload, slots, npcs, effects, seed)
    retarget_combat_requirements(arena, payload, plan)
    plan['boss_contract']['receiving_adapter'] = 'well-behaved-pinned-combat-v1'
    return plan


def recipes():
    for donor, arenas in DESTINATIONS.items():
        for arena in arenas:
            yield EncounterRecipe(receiving_arena(arena), _canonical(donor).donor,
                'well-behaved-pinned-combat-v1',
                lambda destination, source, a=arena, d=donor: patch_donor(a, d, destination, source),
                lambda slots, npcs, effects, seed, a=arena, d=donor: plan_donor(a, d, slots, npcs, effects, seed),
                lambda slots: [])
