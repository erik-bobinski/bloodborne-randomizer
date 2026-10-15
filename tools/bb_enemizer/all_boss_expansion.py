"""Owner-admitted experimental receiver ports for every implemented donor.

Existing adapters retain precedence. Missing routes transplant a source-pinned
combat package through the destination's existing lifecycle; admission is not
a claim of gameplay validation or collision fit.
"""
import copy
import hashlib
import json
from pathlib import Path

from .encounter_recipes import EncounterRecipe, DonorIdentity
from .good_boss_pool import GOOD_ARENAS
from .stable_donor_expansion import CanonicalStablePayload
from .stable_arena_adapter import _text, receiving_arena, patch_canonical_donor, plan_canonical_donor
from .hemwick_donors import finish_variety_entry, retarget_combat_requirements

ADAPTER = 'all-boss-owner-admitted-v1'
RECEIVER_PINS = Path(__file__).with_name('all_boss_receiver_pins.json')
RECEIVER_PINS_SHA256 = '690188d4e018b33d5a9e985829d3552a0953c61ae1da8abb69d2fce6f82c1eeb'


def materialize_spatial_support(combat, plan, slots):
    """Clone authored regions and generators for each receiving physical state."""
    bindings = plan['primary_init_source_bindings']
    by_slot = {slot.key: slot for slot in slots}
    raw = RECEIVER_PINS.read_bytes()
    if hashlib.sha256(raw).hexdigest() != RECEIVER_PINS_SHA256:
        raise ValueError('receiving arena actor pin resource drift')
    pins = json.loads(raw)
    states = dict(combat.canonical_source_state_bindings)
    canonical_parts = {row['destination_map']: row['destination_part']
                       for row in combat.native_plan.get('primary_init_source_bindings', [])}
    for field, identity_field in (('boss_region_additions', 'destination_region'),
                                  ('boss_generator_additions', 'destination_event'),
                                  ('boss_sfx_additions', 'destination_event')):
        groups = {}
        for row in combat.native_plan.get(field, []):
            groups.setdefault(row[identity_field], []).append(row)
        if not groups:
            continue
        rows = []
        for actor in bindings:
            target = by_slot[actor['destination_map'] + ':' + actor['destination_part']]
            state = states[target.map_name.rsplit('_', 1)[-1]]
            for group in groups.values():
                source = next((row for row in group if row['destination_map'].endswith('_' + state)), None)
                if source is None:
                    raise ValueError('spatial support lacks an explicit canonical map-state witness')
                row = copy.deepcopy(source)
                if (combat.donor_key == 'living-failures' and field == 'boss_region_additions'
                        and row['destination_region'].startswith('ap_lf_spawn_')
                        and plan['boss_contract'].get('arena') != 'cleric-beast'
                        and row.get('placement_policy') == 'destination-anchor'):
                    # Bridge obstacle clearance is destination-owned; other
                    # arenas keep the original Research Hall wave offsets.
                    row.pop('placement_policy')
                row['destination_map'] = target.map_name
                if field in ('boss_region_additions', 'boss_sfx_additions'):
                    # SFX records bind a destination Part and Region by name, so
                    # they follow the regions into each receiving map.
                    row['destination_anchor_part'] = target.part_name
                    row['destination_anchor_provenance'] = {
                        'format': 'bb-boss-actor-pin-v1',
                        'part_sha256': pins[target.key]['part_sha256']}
                if field != 'boss_region_additions' and row.get('destination_part_name') is not None:
                    row['destination_part_name'] = target.collision_name
                if row.get('spawn_part_map'):
                    # Generators spawn from the receiving actor, not the canonical
                    # one; plan-added helper parts (ap_*) keep their names.
                    canonical = canonical_parts.get(source['destination_map'])
                    spawn = {}
                    for key, part in row['spawn_part_map'].items():
                        if part == canonical:
                            spawn[key] = target.part_name
                        elif part.startswith('ap_'):
                            spawn[key] = part
                        else:
                            raise ValueError('generator spawn part lacks a canonical actor witness')
                    row['spawn_part_map'] = spawn
                rows.append(row)
        plan[field] = rows


def special_sources():
    from .rom_ebrietas_contract import patch_rom_at_ebrietas, native_plan_rom_at_ebrietas
    from .witch_amygdala_contract import patch_witch_at_amygdala, native_plan_witch_at_amygdala
    return {
        'rom': EncounterRecipe(receiving_arena('ebrietas'),
            DonorIdentity('rom', 'm32_00_00_00.emevd.dcx.js'), 'rom-ebrietas-pinned',
            patch_rom_at_ebrietas, native_plan_rom_at_ebrietas, lambda slots: []),
        'witch-of-hemwick': EncounterRecipe(receiving_arena('amygdala'),
            DonorIdentity('witch-of-hemwick', 'm22_00_00_00.emevd.dcx.js'), 'witch-amygdala-pinned',
            patch_witch_at_amygdala, native_plan_witch_at_amygdala, lambda slots: []),
    }


def canonical_sources(existing):
    result = special_sources()
    for (arena, donor), recipe in sorted(existing.items()):
        if (donor not in result or arena == 'cleric-beast'
                or (donor == 'cleric-beast' and arena == 'blood-starved-beast')):
            result[donor] = recipe
    return result


def payload(recipe, source, slots=None, npcs=None, effects=None, seed='all-boss'):
    original = _text(recipe.arena.event_file)
    plan = {} if slots is None else recipe.native_plan(slots, npcs, effects, seed)
    if slots is not None:
        additions = recipe.actor_requirements(slots)
        if additions and not plan.get('boss_actor_additions'):
            plan['boss_actor_additions'] = additions
    return CanonicalStablePayload(recipe.donor.key, recipe.arena.key, original,
        recipe.patch(original, source), plan, canonical_arena=recipe.arena,
        canonical_source_state_bindings=(
            (('00', '00'), ('01', '00'), ('11', '00'))
            if recipe.donor.key == 'witch-of-hemwick' else
            (('00', '00'), ('01', '01'), ('11', '00'))
            if recipe.donor.key in ('cleric-beast', 'rom') else
            (('00', '00'), ('01', '01'), ('11', '11'))))


def patch_port(arena, recipe, destination, source):
    return finish_variety_entry(arena, recipe.donor.key, destination,
        patch_canonical_donor(arena, payload(recipe, source), destination))


def retarget_effect_delivery(arena, plan):
    """Bind typed effect witnesses to the transplanted actors, not the template."""
    actors = [*plan['primary_init_source_bindings'], *plan.get('boss_actor_additions', [])]
    donor = plan['boss_contract']['donor']
    # A receiving arena may materialize fewer physical map states than the
    # canonical combat did. Source-only TAE proofs must describe that actual
    # roster, rather than retaining unused canonical-state actors.
    source_identities = {tuple(actor[key] for key in ('source_map', 'source_part', 'source_entity_id'))
                         for actor in actors}
    if 'boss_character_ffx_requirements' in plan:
        plan['boss_character_ffx_requirements'] = [row for row in plan['boss_character_ffx_requirements']
            if tuple(row[key] for key in ('source_map', 'source_part', 'source_entity_id')) in source_identities]
    if 'chalice_source_constructor' in plan['boss_contract']:
        from .chalice_character_ffx import character_ffx_plan
        requirements, deliveries, merges = {}, [], {}
        limits = []
        for actor in actors:
            assets = character_ffx_plan(actor, arena)
            for row in assets['boss_character_ffx_requirements']:
                requirements[row['source_map'], row['source_part'], row['source_entity_id']] = row
            deliveries.extend(assets['boss_character_ffx_bank_requirements'])
            for row in assets['boss_ffx_merges']:
                key = row['source_file'], row['destination_file']
                if key in merges:
                    merges[key]['required_effect_ids'] = sorted(set(merges[key]['required_effect_ids']) |
                                                               set(row['required_effect_ids']))
                else:
                    merges[key] = row
            limits.append(assets['chalice_character_effect_limits'])
        plan['boss_character_ffx_requirements'] = list(requirements.values())
        plan['boss_character_ffx_bank_requirements'] = deliveries
        plan['boss_ffx_merges'] = list(merges.values())
        plan['boss_contract']['chalice_character_effect_limits'] = limits[0]
        return

    # Isolation omissions belong to a particular destination's bytes. Recompute
    # them from the target proof instead of carrying a canonical arena's list.
    for merge in plan.get('boss_ffx_merges', []):
        merge.pop('preserve_destination_effect_ids', None)
        merge['policy'] = 'preserve_destination_union_source_v1'
    templates = plan.get('boss_character_ffx_bank_requirements', [])
    deliveries = []
    for actor in actors:
        identity = tuple(actor[key] for key in ('source_map', 'source_part', 'source_entity_id'))
        seen = set()
        for template in templates:
            if tuple(template[key] for key in ('source_map', 'source_part', 'source_entity_id')) != identity:
                continue
            source_file = template['source_ffx_file']
            if source_file in seen:
                continue
            seen.add(source_file)
            row = copy.deepcopy(template)
            row.update({key: actor[key] for key in ('destination_map', 'destination_part', 'destination_entity_id')})
            row['destination_ffx_file'] = 'frpg_sfxbnd_' + actor['destination_map'][:3] + '.ffxbnd.dcx'
            deliveries.append(row)
    if templates:
        plan['boss_character_ffx_bank_requirements'] = deliveries
    if donor in ('orphan-of-kos', 'lady-maria'):
        from .late_donor_character_ffx import apply_character_effect_delivery
        apply_character_effect_delivery(plan)
    # Ludwig's destination conflict policy and character-bank witness are owned
    # by the build's central finalizer after every route plan is assembled.
    if donor != 'ludwig':
        from .bullet_ffx import apply_bullet_effect_delivery
        plan.pop('boss_bullet_ffx_requirements', None)
        deferred = apply_bullet_effect_delivery(plan)
        if deferred:
            plan['boss_contract']['deferred_projectile_effect_delivery'] = deferred
    if donor == 'the-one-reborn':
        from .one_reborn_character_ffx import apply_character_effect_delivery
        apply_character_effect_delivery(plan, arena)
    if donor == 'living-failures':
        from .living_failures_effects import apply_living_failures_effect_delivery
        apply_living_failures_effect_delivery(plan)


def plan_port(arena, recipe, slots, npcs, effects, seed):
    combat = payload(recipe, _text(recipe.donor.event_file), slots, npcs, effects, seed)
    plan = plan_canonical_donor(arena, combat, slots, npcs, effects, seed)
    materialize_spatial_support(combat, plan, slots)
    retarget_combat_requirements(arena, combat, plan)
    retarget_effect_delivery(arena, plan)
    plan['boss_contract'].update(receiving_adapter=ADAPTER,
        admission='owner-requested-all-arenas', runtime_status='unobserved')
    return plan


def recipes(existing, excluded=()):
    sources = canonical_sources(existing)
    occupied = set(existing) | set(excluded)
    for arena in GOOD_ARENAS:
        for donor, source in sorted(sources.items()):
            if arena == donor or (arena, donor) in occupied:
                continue
            yield EncounterRecipe(receiving_arena(arena), source.donor, ADAPTER,
                lambda destination, donor_source, a=arena, r=source:
                    patch_port(a, r, destination, donor_source),
                lambda slots, npcs, effects, seed, a=arena, r=source:
                    plan_port(a, r, slots, npcs, effects, seed), lambda slots: [])
