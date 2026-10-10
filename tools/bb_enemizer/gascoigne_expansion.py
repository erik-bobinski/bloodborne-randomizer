"""Explicit Gascoigne ports using his pinned two-body combat and local receivers."""
from .boss_contracts import CLERIC_ARENA
from .encounter_recipes import EncounterRecipe, DonorIdentity
from .gascoigne_donor import patch_gascoigne_donor, native_plan_gascoigne_donor
from .stable_donor_expansion import CanonicalStablePayload
from .stable_arena_adapter import _text, receiving_arena, patch_canonical_donor, plan_canonical_donor
from .hemwick_donors import retarget_combat_requirements
from .hemwick_donors import finish_variety_entry

DESTINATIONS = ('shadows-of-yharnam', 'rom', 'the-one-reborn',
                'celestial-emissary', 'living-failures', 'gehrman', 'lady-maria',
                'laurence', 'ludwig', 'martyr-logarius', 'mergos-wet-nurse',
                'micolash', 'moon-presence', 'orphan-of-kos')
DONOR = DonorIdentity('father-gascoigne', 'm24_01_00_00.emevd.dcx.js')


def payload(source, slots=None, npcs=None, effects=None, seed='gascoigne-expansion'):
    original = _text(CLERIC_ARENA.event_file)
    return CanonicalStablePayload(DONOR.key, CLERIC_ARENA.key, original,
        patch_gascoigne_donor(CLERIC_ARENA, original, source),
        {} if slots is None else native_plan_gascoigne_donor(CLERIC_ARENA, slots, npcs, effects, seed))


def patch_donor(arena, destination, source):
    if arena not in DESTINATIONS:
        raise ValueError('unreviewed Gascoigne destination')
    return finish_variety_entry(arena, DONOR.key, destination,
        patch_canonical_donor(arena, payload(source), destination))


def plan_donor(arena, slots, npcs, effects, seed):
    if arena not in DESTINATIONS:
        raise ValueError('unreviewed Gascoigne destination')
    combat = payload(_text(DONOR.event_file), slots, npcs, effects, seed)
    plan = plan_canonical_donor(arena, combat, slots, npcs, effects, seed)
    retarget_combat_requirements(arena, combat, plan)
    plan['boss_contract']['receiving_adapter'] = 'gascoigne-pinned-two-body-v1'
    return plan


def recipes():
    for arena in DESTINATIONS:
        yield EncounterRecipe(receiving_arena(arena), DONOR, 'gascoigne-pinned-two-body-v1',
            lambda destination, source, a=arena: patch_donor(a, destination, source),
            lambda slots, npcs, effects, seed, a=arena: plan_donor(a, slots, npcs, effects, seed),
            lambda slots: [])
