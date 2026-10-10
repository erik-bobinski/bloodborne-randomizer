"""Remaining Wet Nurse ports through its pinned Cleric combat and receiving lifecycles."""
from functools import cache
import copy
import hashlib
import json
from pathlib import Path
from .boss_contracts import CLERIC_ARENA
from .encounter_recipes import EncounterRecipe, _baseline_reusable_recipes
from .stable_donor_expansion import CanonicalStablePayload
from .stable_arena_adapter import _text, receiving_arena, patch_canonical_donor, plan_canonical_donor
from .hemwick_donors import retarget_combat_requirements
from .hemwick_donors import finish_variety_entry

DESTINATIONS = ('father-gascoigne', 'celestial-emissary', 'gehrman', 'lady-maria', 'laurence',
    'living-failures', 'ludwig', 'micolash', 'moon-presence', 'orphan-of-kos', 'rom',
    'shadows-of-yharnam', 'the-one-reborn', 'witch-of-hemwick')

@cache
def canonical():
    return _baseline_reusable_recipes()[('cleric-beast', 'mergos-wet-nurse')]

def payload(source, slots=None, npcs=None, effects=None, seed='wet-nurse-expansion'):
    recipe = canonical()
    original = _text(CLERIC_ARENA.event_file)
    return CanonicalStablePayload(recipe.donor.key, CLERIC_ARENA.key, original,
        recipe.patch(original, source),
        {} if slots is None else recipe.native_plan(slots, npcs, effects, seed))

def patch_donor(arena, destination, source):
    if arena not in DESTINATIONS:
        raise ValueError('unreviewed Wet Nurse receiving arena')
    return finish_variety_entry(arena, canonical().donor.key, destination,
        patch_canonical_donor(arena, payload(source), destination))

@cache
def receiver_anchors():
    path = Path(__file__).with_suffix('.json')
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != 'ef4dbda04b6f1517f01873e1a58d6a5f401858ac00a5cc6e32981f5978a30ef0':
        raise ValueError('Wet Nurse receiving anchor proof changed')
    return json.loads(raw)['anchors']


def retarget_physical_additions(plan, combat, arena):
    anchors = receiver_anchors()
    # Source witnesses are unchanged. Each receiving state gets six regions
    # and the object, anchored to its own pinned original primary.
    for field in ('boss_region_additions', 'boss_object_additions'):
        groups = {}
        for row in combat.native_plan[field]:
            groups.setdefault(row['destination_entity_id'], []).append(row)
        rows = []
        for target in plan['primary_init_source_bindings']:
            key = target['destination_map'] + ':' + target['destination_part']
            proof = anchors[key]
            if proof['arena'] != arena or proof['entity_id'] != target['destination_entity_id']:
                raise ValueError('Wet Nurse receiving anchor identity drift')
            state = dict(combat.canonical_source_state_bindings)[target['destination_map'].rsplit('_', 1)[-1]]
            for candidates in groups.values():
                original = next(r for r in candidates if r['destination_map'].endswith('_'+state))
                row = copy.deepcopy(original)
                row.update(destination_map=target['destination_map'],
                    destination_anchor_part=target['destination_part'],
                    destination_anchor_provenance={'format':'bb-boss-actor-pin-v1',
                        'part_sha256':proof['part_sha256']})
                rows.append(row)
        plan[field] = rows


def plan_donor(arena, slots, npcs, effects, seed):
    if arena not in DESTINATIONS:
        raise ValueError('unreviewed Wet Nurse receiving arena')
    combat = payload(_text(canonical().donor.event_file), slots, npcs, effects, seed)
    plan = plan_canonical_donor(arena, combat, slots, npcs, effects, seed)
    retarget_physical_additions(plan, combat, arena)
    retarget_combat_requirements(arena, combat, plan)
    if arena == 'orphan-of-kos':
        for merge in plan['boss_ffx_merges']:
            if (merge['source_file'], merge['destination_file']) != (
                    'frpg_sfxbnd_m26.ffxbnd.dcx', 'frpg_sfxbnd_m36.ffxbnd.dcx'):
                raise ValueError('Wet Nurse isolated bank identity drift')
            if set(merge['required_effect_ids']) & {625601, 926023}:
                raise ValueError('Wet Nurse isolation would omit a required effect')
            merge['policy'] = 'wet_nurse_m26_m36_literal_isolation_v1'
            merge['preserve_destination_effect_ids'] = [625601, 926023]
    plan['boss_contract']['receiving_adapter'] = 'wet-nurse-pinned-combat-v1'
    return plan

def recipes():
    for arena in DESTINATIONS:
        yield EncounterRecipe(receiving_arena(arena), canonical().donor,
            'wet-nurse-pinned-combat-v1',
            lambda destination, source, a=arena: patch_donor(a, destination, source),
            lambda slots, npcs, effects, seed, a=arena: plan_donor(a, slots, npcs, effects, seed),
            lambda slots: [])
