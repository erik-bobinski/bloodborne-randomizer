"""Explicit Paarl and Logarius ports into Hemwick's destination lifecycle.

Combat is extracted from their pinned Cleric adapters. Hemwick keeps its
fog, rewards and two-Witch terminal witness; this does not certify arena fit.
"""
from functools import cache
import json
from pathlib import Path

from .boss_contracts import CLERIC_ARENA
from .encounter_recipes import EncounterRecipe, _baseline_reusable_recipes
from .stable_donor_expansion import CanonicalStablePayload
from .stable_arena_adapter import (
    _text, _canonical_mapping, patch_canonical_donor, plan_canonical_donor, receiving_arena,
)

DONORS = ('darkbeast-paarl', 'martyr-logarius')


@cache
def _canonical(key):
    if key not in DONORS:
        raise ValueError('unsupported Hemwick combat donor')
    return _baseline_reusable_recipes()[('cleric-beast', key)]


def _payload(key, source, slots=None, npcs=None, effects=None, seed='hemwick'):
    recipe = _canonical(key)
    original = _text(CLERIC_ARENA.event_file)
    return CanonicalStablePayload(key, CLERIC_ARENA.key, original,
        recipe.patch(original, source),
        {} if slots is None else recipe.native_plan(slots, npcs, effects, seed))


def patch_hemwick_donor(key, destination, source):
    patched = patch_canonical_donor('witch-of-hemwick', _payload(key, source), destination)
    return finish_variety_entry('witch-of-hemwick', key, destination, patched)


def finish_variety_entry(arena_key, donor_key, original, patched):
    from .variety_entry import (
        correct_micolash_receiver_resume, correct_celestial_receiver_visibility,
        correct_rom_receiver_entry,
    )
    arena = receiving_arena(arena_key)
    for correction in (correct_micolash_receiver_resume,
                       correct_celestial_receiver_visibility, correct_rom_receiver_entry):
        patched = correction(arena, original, patched)
    if donor_key == 'darkbeast-paarl':
        from .paarl_readiness import guard_paarl_readiness
        patched = guard_paarl_readiness(arena, original, patched)
    return patched


def plan_hemwick_donor(key, slots, npcs, effects, seed):
    recipe = _canonical(key)
    payload = _payload(key, _text(recipe.donor.event_file), slots, npcs, effects, seed)
    plan = plan_canonical_donor('witch-of-hemwick', payload, slots, npcs, effects, seed)
    retarget_combat_requirements('witch-of-hemwick', payload, plan)
    plan['boss_contract']['receiving_adapter'] = 'hemwick-pinned-combat-v1'
    return plan


def retarget_combat_requirements(arena_key, payload, plan):
    # The canonical combat's explicit EMEVD FX witness follows the allocated
    # destination event. Its source provenance stays unchanged.
    arena = receiving_arena(arena_key)
    bank = 'frpg_sfxbnd_' + arena.event_file[:3] + '.ffxbnd.dcx'
    proof = json.loads(Path(__file__).with_name('bullet_ffx.json').read_text())
    mapping, _, _ = _canonical_mapping(arena, payload, _text(arena.event_file))
    for row in plan.get('boss_emevd_ffx_requirements', []):
        row['destination_map'] = plan['primary_init_source_bindings'][0]['destination_map']
        row['destination_event_file'] = arena.event_file.removesuffix('.js')
        row['destination_event_id'] = mapping[row['destination_event_id']]
    for row in plan.get('boss_ffx_merges', []):
        row['destination_file'] = bank
        row['destination_sha256'] = proof['banks'][bank]
    for row in plan.get('boss_actor_scaling_requirements', []):
        row['parent_logical_key'] = plan['swaps'][0]['logical_key']


def recipes():
    arena = receiving_arena('witch-of-hemwick')
    for key in DONORS:
        yield EncounterRecipe(arena, _canonical(key).donor, 'hemwick-pinned-combat-v1',
            lambda destination, source, d=key: patch_hemwick_donor(d, destination, source),
            lambda slots, npcs, effects, seed, d=key: plan_hemwick_donor(d, slots, npcs, effects, seed),
            lambda slots: [])
