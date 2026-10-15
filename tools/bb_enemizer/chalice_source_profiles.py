"""Reviewed alternate Chalice actors for installations missing donor maps."""
from pathlib import Path


ALTERNATE_MAP = 'm29_01_20_42'
ALTERNATE_PATH = 'm29_01_20_00/m29_01_20_42.msb.dcx'
PROFILES = {
    'm29_01_13_08': {
        'part': 'c3130_0000', 'original_entity': 2900100, 'entity': 2900200,
        'original_pin': '806103d444e88845ab17c11cbfe40661e9bed8c401b698ac0e23a406f8fb4156',
        'pin': '506ced868df086ee99e70eb786bfa77d92f8df7d7e66eff3b03590eeb9b60437',
        'archetype': {'model_name': 'c3130', 'npc_param_id': 10313090,
                      'think_param_id': 313090, 'chara_init_id': 0},
    },
    'm29_01_13_09': {
        'part': 'c7500_0000', 'original_entity': 2900100, 'entity': 2900100,
        'original_pin': '423d640abaf0c164429451a5c68f6751f46e329b1c99c9c453cb71143865a09e',
        'pin': '804c5e9fc8e47f64de1c3fb15d03b67ec7e7b3a0f940ae66eea06bfde5f627eb',
        'archetype': {'model_name': 'c7500', 'npc_param_id': 10750090,
                      'think_param_id': 750090, 'chara_init_id': 0},
    },
}
INITIALIZATION = {'talk_id': 0, 'unk_t18': -1, 'init_anim_id': -1, 'damage_anim_id': -1}
IDENTITY_LISTS = ('boss_actor_initializations', 'primary_init_source_bindings',
                  'boss_character_ffx_requirements', 'boss_character_ffx_bank_requirements')


def source_map_candidates(canonical_relative_path):
    canonical = str(canonical_relative_path).replace('\\', '/')
    name = Path(canonical).name.removesuffix('.msb.dcx').removesuffix('.msb')
    return (canonical, ALTERNATE_PATH) if name in PROFILES else (canonical,)


def _map_exists(directory, name):
    return any((directory / relative).is_file()
               for suffix in ('.msb.dcx', '.msb')
               for relative in (name + suffix, name[:-2] + '00/' + name + suffix))


def adapt_chalice_sources(plans, maps, inspect):
    """Use exact reviewed alternatives only when the original map is absent.

    ``inspect`` returns the native actor pin report for a logical map name.
    Native writing still repeats the exact actor pin and initialization checks.
    """
    maps = Path(maps)
    report = None
    for plan in plans:
        contract = plan.get('boss_contract', {})
        original = contract.get('source_map')
        if original not in PROFILES or _map_exists(maps, original):
            continue
        profile = PROFILES[original]
        if not _map_exists(maps, ALTERNATE_MAP):
            raise ValueError('missing reviewed alternate Chalice source map ' + ALTERNATE_MAP)
        if report is None:
            report = inspect(ALTERNATE_MAP)
        parts = [row for row in report['parts'] if row['name'] == profile['part']]
        if (report.get('map') != ALTERNATE_MAP or len(parts) != 1
                or parts[0].get('kind') != 'enemy'
                or parts[0].get('entity_id') != profile['entity']
                or parts[0].get('fingerprint') != profile['pin']
                or parts[0].get('source_archetype') != profile['archetype']
                or parts[0].get('source_initialization') != INITIALIZATION):
            raise ValueError('reviewed alternate Chalice actor provenance drift: ' + profile['part'])
        initializations = [row for field in ('boss_actor_initializations', 'primary_init_source_bindings')
                           for row in plan.get(field, []) if row.get('source_map') == original]
        if any(not any(row.get('source_map') == original for row in plan.get(field, []))
               for field in ('boss_actor_initializations', 'primary_init_source_bindings')):
            raise ValueError('Chalice profile has no original actor initialization')
        for row in initializations:
            if (row.get('source_part') != profile['part']
                    or row.get('source_entity_id') != profile['original_entity']
                    or row.get('source_archetype') != profile['archetype']
                    or row.get('source_initialization') != INITIALIZATION
                    or row.get('source_provenance', {}).get('format') != 'bb-boss-actor-pin-v1'
                    or row.get('source_provenance', {}).get('part_sha256') != profile['original_pin']):
                raise ValueError('Chalice profile does not match reviewed original actor')
        for field in IDENTITY_LISTS:
            for row in plan.get(field, []):
                if row.get('source_map') != original:
                    continue
                if (row.get('source_part') != profile['part']
                        or row.get('source_entity_id') != profile['original_entity']):
                    raise ValueError('Chalice profile source identity differs across requirements')
                row.update(source_map=ALTERNATE_MAP, source_part=profile['part'],
                           source_entity_id=profile['entity'])
                if 'source_provenance' in row:
                    row['source_provenance'] = {'format': 'bb-boss-actor-pin-v1',
                                                'part_sha256': profile['pin']}
        contract['source_profile'] = {
            'format': 'bb-chalice-source-profile-v1', 'original_source_map': original,
            'original_source_map_file': original[:-2] + '00/' + original + '.msb.dcx',
            'original_source_part': profile['part'], 'original_entity_id': profile['original_entity'],
            'original_part_sha256': profile['original_pin'], 'source_map': ALTERNATE_MAP,
            'source_part': profile['part'], 'source_entity_id': profile['entity'],
            'source_part_sha256': profile['pin'], 'validation_status': 'static-contract-only',
            'source_map_file': ALTERNATE_PATH,
        }
        contract.update(source_map=ALTERNATE_MAP, source_map_sha256=report['map_sha256'])
        contract.pop('chalice_source_constructor', None)
        contract.pop('source_constructor_sha256', None)
    return plans
