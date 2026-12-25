"""Compose boss event patches from originals read from the player's installation."""
from __future__ import annotations

import copy

from .native_event_deltas import NativeEventDeltas
from .native_events import compose_override, fingerprint, _apply_edits
from .repeat_placements import remap_event, remap_instruction, remap_route_record
from .route_repairs import repair_route


def matches_original_layer(data: dict, originals: dict) -> bool:
    """Accept equivalent event content even when its compression bytes differ."""
    if 'original_fingerprints' in data:
        expected = data['original_fingerprints']
        return bool(expected) and set(expected) == set(data['original_files']) and all(
            name in originals and {str(event['id']): fingerprint(event)
                                   for event in originals[name]['events']} == pins
            for name, pins in expected.items())
    return bool(data['original_files']) and all(name in originals and originals[name]['sha256'] == expected
        for name, expected in data['original_files'].items())


def merge_constructor(original: dict, records: list[dict], deltas: NativeEventDeltas) -> dict:
    """Merge the reviewed edit operations with the source compiler's ordering."""
    if original['parameters']:
        raise ValueError('constructor composition requires no parameters')
    changes, insertions = {}, {}
    for record in records:
        for operation in record['constructor_operations']:
            first, last = operation['first'], operation['last']
            if not 0 <= first <= last <= len(original['instructions']):
                raise ValueError('constructor operation is outside the original')
            if first == last:
                insertions.setdefault(first, {})[operation['group_rank']] = operation
            else:
                key = first, last
                if key in changes and changes[key]['group_rank'] != operation['group_rank']:
                    raise ValueError('conflicting boss constructor edits')
                changes[key] = operation
    edits = [(a, b, [deltas.instruction(ins) for ins in op['instructions']])
             for (a, b), op in changes.items()]
    for position, groups in insertions.items():
        ordered = [groups[rank] for rank in sorted(groups)]
        if len(ordered) == 1:
            instructions = [deltas.instruction(ins) for ins in ordered[0]['instructions']]
        elif all(op['source_first'] == 1 and op['resets'] for op in ordered):
            resets = {}
            for op in ordered:
                if len(op['resets']) != len(op['instructions']):
                    raise ValueError('invalid constructor reset witnesses')
                for flag, ins in zip(op['resets'], op['instructions']):
                    if flag <= 0:
                        raise ValueError('constructor reset requires a positive flag')
                    resolved = deltas.instruction(ins)
                    if flag in resets and resets[flag] != resolved:
                        raise ValueError('conflicting constructor reset')
                    resets[flag] = resolved
            instructions = [resets[flag] for flag in sorted(resets)]
        else:
            calls, owners, instructions = {}, set(), []
            existing = {owner for record in records for owner in record['original_bullet_owners']}
            for op in ordered:
                identities = op['identities']
                if identities is None or len(identities) != len(op['instructions']):
                    raise ValueError('conflicting constructor insertions require literal initializers')
                for identity, ins in zip(identities, op['instructions']):
                    resolved = deltas.instruction(ins)
                    if identity[0] == 'bullet_owner':
                        entity = identity[1]
                        if entity <= 0 or entity in owners or entity in existing:
                            raise ValueError('conflicting constructor bullet owner')
                        owners.add(entity)
                    elif identity[0] == 'initializer':
                        key = tuple(identity[1:])
                        if key in calls:
                            if calls[key] != resolved:
                                raise ValueError('conflicting constructor initializer slot')
                            continue
                        calls[key] = resolved
                    else:
                        raise ValueError('unknown constructor instruction identity')
                    instructions.append(resolved)
        edits.append((position, position, instructions))
    result = copy.deepcopy(original)
    result['instructions'] = _apply_edits(original['instructions'], edits)
    return result


class NativeRoutes:
    def __init__(self, data: dict, originals: dict):
        self.data = data
        self.originals = originals
        if not matches_original_layer(data, originals):
            raise ValueError('unsupported installed event file layer')
        self.deltas = NativeEventDeltas(data, originals)

    def compose(self, routes: list[str], remaps: dict[str, dict[int, int]] | None = None
                ) -> dict[str, dict]:
        """Return native recipes, protection lists and terminal bridge metadata.

        Each route was exported against the same original layer. Constructor
        insertions are merged against that original; conflicting edits abort.
        ``remaps`` gives a repeated placement's identifiers by route key
        (repeat_placements.py); its resolved instructions are rewritten.
        """
        remaps = remaps or {}
        if set(remaps) - set(routes):
            raise ValueError('identifier remap for an unselected route')
        if len(routes) != len(set(routes)):
            raise ValueError('duplicate boss route')
        grouped = {}
        arenas = set()
        for route in routes:
            arena = route.split('/')[0]
            if arena in arenas:
                raise ValueError('multiple donors for one arena')
            arenas.add(arena)
            metadata = self.data['routes'][route]
            ints = remaps.get(route)
            if ints:
                metadata = remap_route_record(metadata, ints)
                for operation in metadata['constructor_operations']:
                    operation['instructions'] = [
                        {'authored': remap_instruction(self.deltas.instruction(ins), ints)}
                        for ins in operation['instructions']]
                metadata['remapped_events'] = [remap_event(self.deltas.event(key), ints)
                                               for key in metadata['events']]
            metadata = {**metadata, 'route': route}
            grouped.setdefault(metadata['file'], []).append(metadata)
        result = {}
        for filename, records in grouped.items():
            original = self.originals[filename]
            before = {event['id']: event for event in original['events']}
            protected = sorted({eid for record in records for eid in record['protected']})
            terminals = [copy.deepcopy(row) for record in records for row in record['terminals']]
            terminal_ids = {row['event_id'] for row in terminals}
            if len(terminal_ids) != len(terminals) or not terminal_ids <= set(protected):
                raise ValueError('conflicting or unprotected terminal predicate')
            recipe = {'format': 'bb-native-event-recipe-v1', 'original_sha256': original['sha256'],
                      'events': [], 'fingerprints': {},
                      'protected_events': [eid for eid in protected if eid not in terminal_ids]}
            for record in records:
                edits = repair_route(record['route'], original['events'], record.get('remapped_events') or [
                    self.deltas.event(key) for key in record['events']])
                if len({event['id'] for event in edits}) != len(edits):
                    raise ValueError('duplicate route event identity')
                owned_terminals = {row['event_id'] for row in record['terminals']}
                constructor = next((event for event in edits if event['id'] == 0), None)
                if record['constructor_operations']:
                    reconstructed = merge_constructor(before[0], [record], self.deltas)
                    if constructor is None or fingerprint(reconstructed) != fingerprint(constructor):
                        raise ValueError('constructor operations differ from reviewed route output')
                elif constructor is not None:
                    raise ValueError('constructor output has no reviewed operations')
                for event in edits:
                    if event['id'] in protected and event['id'] not in owned_terminals:
                        raise ValueError('route changes protected completion event')
                for terminal in record['terminals']:
                    bridge = terminal['bridge_event_id']
                    if bridge in before or bridge not in {event['id'] for event in edits}:
                        raise ValueError('terminal predicate has no new bridge event')
                    if terminal['event_id'] not in before:
                        raise ValueError('terminal predicate has no original completion event')
                # compose_override accepts a complete native file; unedited
                # events remain references to our runtime originals here.
                variant = dict(before)
                variant.update({event['id']: event for event in edits if event['id'] != 0})
                recipe = compose_override(original, recipe, {'events': list(variant.values())})
            if any(record['constructor_operations'] for record in records):
                constructor = merge_constructor(before[0], records, self.deltas)
                recipe['events'].append(constructor)
            # Independent protection check also covers empty/invalid originals.
            for eid in recipe['protected_events']:
                if eid not in before:
                    raise ValueError('missing protected completion event')
            recipe['events'].sort(key=lambda event: event['id'])
            recipe['fingerprints'] = {str(event['id']): fingerprint(event) for event in recipe['events']}
            result[filename] = {'recipe': recipe, 'protected': protected, 'terminals': terminals}
        return result
