"""Prepare a boss build from installed files and reference-only mod patches."""
from __future__ import annotations

import base64
import copy
import json
import shutil
import struct
import subprocess

from .inventory import load_slots
from .player_inputs import verify_player_inputs
from .native_events import compose_override, fingerprint, write_native_events
from .native_routes import NativeRoutes, matches_original_layer
from .scaling import load_scaling_params
from .scripted_fallbacks import scripted_fallback_keys


def original_operand_ids(files: dict) -> set[int]:
    """Conservatively reserve every possible 32-bit integer in original events.

    Parameter layouts include unaligned arguments, so every byte offset is
    inspected. This can reject extra values but never relies on source scripts
    or guesses which instructions contain entity/event identifiers.
    """
    used = set()
    for file in files.values():
        for event in file['events']:
            used.add(event['id'])
            for instruction in event['instructions']:
                data = base64.b64decode(instruction['arg_data'], validate=True)
                used.update(struct.unpack_from('<I', data, offset)[0]
                            for offset in range(max(0, len(data) - 3)))
    return used


def with_seed(value, seed):
    if isinstance(value, dict):
        return {key: seed if key == 'seed' else with_seed(item, seed) for key, item in value.items()}
    if isinstance(value, list):
        return [with_seed(item, seed) for item in value]
    return value


def prepare_player_events(args, scratch, pairs, has_chalice):
    from tools.build_boss_encounters import command_for, digest, preflight_boss_effects, inspect_actor_map

    if not getattr(args, 'native_plans', None):
        raise ValueError('player boss builds require native placement plans')
    catalogs = [json.loads(path.read_text(encoding='utf-8')) for path in args.native_routes]
    filenames = {name for catalog in catalogs for name in catalog['original_files']}
    originals = scratch / 'original'
    originals.mkdir()
    for name in sorted(filenames):
        if '/' in name or '\\' in name or not name.endswith('.emevd.dcx'):
            raise ValueError('invalid original event filename')
        shutil.copyfile(args.events / name, originals / name)
    native_path = scratch / 'native-originals.json'
    subprocess.run(command_for(args) + ['--native-event-dump', str(originals), str(native_path)], check=True)
    native = json.loads(native_path.read_text(encoding='utf-8'))
    matches = [catalog for catalog in catalogs if matches_original_layer(catalog, native)]
    if len(matches) != 1:
        raise ValueError('installed event layer has no unique reviewed native patch catalog')
    routes = NativeRoutes(matches[0], native)
    player_inputs = scratch / 'player-inputs'
    subprocess.run(command_for(args) + ['--player-inputs', str(args.maps), str(args.gameparam),
        str(args.paramdef), str(player_inputs)], check=True)
    verify_player_inputs(player_inputs, maps=args.maps, gameparam=args.gameparam, paramdef=args.paramdef)
    slots = load_slots(player_inputs / 'enemy-inventory.tsv', fixed_maps_only=not has_chalice)
    npcs, _effects = load_scaling_params(player_inputs / 'scaling-params.json')
    ordinary_path = getattr(args, 'ordinary_plan', None)
    ordinary = json.loads(ordinary_path.read_text(encoding='utf-8-sig')) if ordinary_path else None
    selected = [arena.key + '/' + donor.key for arena, donor in pairs]
    plan_data = json.loads(args.native_plans.read_text(encoding='utf-8'))
    if plan_data.get('format') != 'bb-native-plan-templates-v1':
        raise ValueError('unsupported native placement plan format')
    plans = [with_seed(copy.deepcopy(plan_data['plans'][key]), args.seed) for key in selected]
    for plan in plans:
        for reference in plan.get('boss_external_references', []):
            # Hash the chosen player's layer, retaining all semantic reference
            # fields. The native writer independently validates the operand and
            # absence of a matching map entity, then repeats it after writing.
            name = reference['source_event_file']
            if name not in native:
                raise ValueError('external reference has no reviewed source event file')
            reports = {name: inspect_actor_map(args, name)
                       for name in [reference['source_map'], *reference['destination_maps']]}
            if any(reference['entity_id'] in report['entity_ids'] for report in reports.values()):
                raise ValueError('external event target unexpectedly resolves to an MSB entity')
            reference['source_event_sha256'] = native[name]['sha256']
            reference['source_map_sha256'] = reports[reference['source_map']]['map_sha256']
            reference['destination_map_sha256'] = {
                destination: reports[destination]['map_sha256'] for destination in reference['destination_maps']}
    if ordinary:
        for keys in scripted_fallback_keys(ordinary).values():
            selected.extend('scripted:' + key + '/remove' for key in keys)
        if ordinary.get('options', {}).get('no_winter_lanterns'):
            from .winter_lanterns import CALLEES
            selected.extend('winter-lanterns:' + name + '/remove' for name in sorted(CALLEES))
    composed = routes.compose(selected)
    preflight_boss_effects(args, scratch, pairs, plans)
    compiled = scratch / 'compiled'
    compiled.mkdir()
    overrides, override_inputs = {}, []
    if getattr(args, 'event_overrides', None):
        override_dir = scratch / 'override-binary'
        override_dir.mkdir()
        for filename in sorted(composed):
            path = args.event_overrides / filename
            if path.is_file():
                shutil.copyfile(path, override_dir / filename)
                override_inputs.append({'file': filename, 'sha256': digest(path)})
        if override_inputs:
            override_json = scratch / 'native-overrides.json'
            subprocess.run(command_for(args) + ['--native-event-dump', str(override_dir), str(override_json)], check=True)
            overrides = json.loads(override_json.read_text(encoding='utf-8'))
    records = []
    for filename, composed_file in sorted(composed.items()):
        recipe = composed_file['recipe']
        if filename in overrides:
            recipe = compose_override(native[filename], recipe, overrides[filename])
        write_native_events(command_for(args), originals / filename, compiled / filename,
                            scratch / (filename + '.native.json'), recipe)
        pins = subprocess.run(command_for(args) + ['--boss-encounter-pins', str(compiled / filename)],
                              check=True, capture_output=True, text=True)
        persisted = json.loads(pins.stdout)
        for eid, expected in recipe['fingerprints'].items():
            if persisted.get(eid) != expected:
                raise ValueError('persisted native boss event differs from prepared patch')
        original_ids = {event['id'] for event in native[filename]['events']}
        edits = {int(eid) for eid in recipe['fingerprints']}
        records.append({'destination_event_file': filename,
            'original_event_sha256': native[filename]['sha256'],
            'changed_event_ids': sorted(edits & original_ids),
            'added_event_ids': sorted(edits - original_ids),
            'compiled_event_fingerprints': recipe['fingerprints'],
            'protected_completion_event_ids': composed_file['protected'],
            'terminal_predicates': composed_file['terminals']})
    return (slots, npcs, ordinary, plans, records, originals, compiled, override_inputs,
            original_operand_ids(native))
