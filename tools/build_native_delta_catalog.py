"""Development export of native reference patches, without original scripts.

Requires private development inputs. The export contains instructions to copy
from the installed game and changed operand bytes, never original event bodies.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.bb_enemizer.native_event_deltas import DeltaBuilder, NativeEventDeltas
from tools.bb_enemizer.native_events import NativeEventCatalog, fingerprint
from tools.build_boss_encounters import (
    ARENAS, PACKAGES, patch_pair_events, reusable_recipes, chalice_recipes,
)
from tools.build_boss_catalog import build as build_catalog


def generate(originals: dict, catalog: NativeEventCatalog, bundle: Path) -> dict:
    from tools.bb_enemizer.boss_canary import event_blocks
    cached = lru_cache(maxsize=256)(event_blocks)
    def parse(text):
        return dict(cached(text))
    # The development sweep repeatedly parses the same original files.
    for name, module in list(sys.modules.items()):
        if name.startswith('tools.') and getattr(module, 'event_blocks', None) is event_blocks:
            module.event_blocks = parse
    texts = {name + '.js': catalog.source(name + '.js', record) for name, record in originals.items()}
    recipes = reusable_recipes()
    recipes.update(chalice_recipes())
    protection = build_catalog(bundle)
    builder = DeltaBuilder(originals)
    events, routes = {}, {}
    constructor_groups = set()
    expected = {}
    def variants():
        for arena_key, donor_key in catalog.data['coverage']:
            arena, donor = ARENAS[arena_key], PACKAGES[donor_key]
            terminals, relocations = {}, {}
            patched = patch_pair_events(arena, donor, texts, recipes, terminals,
                                        materialized=True, relocations=relocations)
            yield (arena_key + '/' + donor_key, 'boss', arena.event_file.removesuffix('.js'),
                   patched, terminals.get(arena.event_file, ()), relocations[arena_key])
        from tools.bb_enemizer.winter_lanterns import CALLEES, patch_winter_lanterns
        for map_name in sorted(CALLEES):
            file = map_name + '.emevd.dcx'
            yield ('winter-lanterns:' + map_name + '/remove', 'modifier', file,
                   patch_winter_lanterns(map_name, texts[file + '.js']), (), None)
        from tools.bb_enemizer.scripted_fallbacks import LINES, patch_initializers
        for key in sorted(LINES):
            map_name = key.split(':')[0]
            file = map_name + '.emevd.dcx'
            yield ('scripted:' + key + '/remove', 'modifier', file,
                   patch_initializers(map_name, texts[file + '.js'], [key]), (), None)

    for number, (route_key, kind, file, patched, terminal_rows, relocation) in enumerate(variants(), 1):
        terminal_ids = {row['event_id'] for row in terminal_rows}
        protected = sorted(row['completion_event'] for row in protection['encounters']
                           if row['map'] == file[:12])
        recipe = catalog.recipe(originals[file], texts[file + '.js'], patched,
                                [eid for eid in protected if eid not in terminal_ids], terminal_rows)
        from tools.bb_enemizer.boss_pool import validate_terminal_predicates
        validate_terminal_predicates(parse(texts[file + '.js']), parse(patched),
                                     protected, terminal_rows)
        keys = []
        for event in recipe['events']:
            key = fingerprint(event)
            keys.append(key)
            if key not in events:
                events[key] = builder.event(event)
                expected[key] = event
        routes[route_key] = {
            'kind': kind, 'file': file, 'events': keys, 'protected': protected,
            'terminals': terminal_rows,
            'relocation': asdict(relocation) if relocation is not None else None,
        }
        old_constructor = parse(texts[file + '.js'])[0]
        new_constructor = parse(patched)[0]
        native_constructor = next(event for event in originals[file]['events'] if event['id'] == 0)
        operations = catalog.constructor_operations(native_constructor, old_constructor, new_constructor)
        for operation in operations:
            group = tuple(operation.pop('source_lines'))
            constructor_groups.add(group)
            operation['_group'] = group
            operation['instructions'] = [builder.instruction(ins) for ins in operation['instructions']]
            statements = [line for line in group if line.strip() and not line.strip().startswith('//')]
            reset_matches = [re.fullmatch(r'\s*SetEventFlag\(\s*(\d+)\s*,\s*OFF\);\s*', line)
                             for line in statements]
            operation['resets'] = ([int(match[1]) for match in reset_matches]
                                   if reset_matches and all(reset_matches) else None)
            identities = []
            for line in statements:
                init = re.fullmatch(r'\s*\$InitializeEvent\(\s*(\d+)\s*,\s*(\d+)(?:\s*,[^;]*)?\);\s*', line)
                owner = re.fullmatch(r'\s*CreateBulletOwner\(\s*(\d+)\s*\);\s*', line)
                if init:
                    identities.append(['initializer', int(init[1]), int(init[2])])
                elif owner:
                    identities.append(['bullet_owner', int(owner[1])])
                else:
                    identities = None
                    break
            if identities is not None and len(identities) != len(operation['instructions']):
                raise ValueError('constructor statement is not one native instruction')
            operation['identities'] = identities
        routes[route_key]['constructor_operations'] = operations
        routes[route_key]['original_bullet_owners'] = sorted(set(map(int,
            re.findall(r'CreateBulletOwner\(\s*(\d+)\s*\)', old_constructor))))
        if number % 50 == 0:
            print(f'exported {number} routes', flush=True)
    group_ranks = {group: rank for rank, group in enumerate(sorted(constructor_groups))}
    for route in routes.values():
        for operation in route['constructor_operations']:
            operation['group_rank'] = group_ranks[operation.pop('_group')]
    result = builder.finish(events)
    result['routes'] = routes
    result['original_files'] = {name: file['sha256'] for name, file in sorted(originals.items())}
    result['original_fingerprints'] = {name: file['fingerprints'] for name, file in sorted(originals.items())}
    replay = NativeEventDeltas(result, originals)
    for key, event in expected.items():
        if replay.event(key) != event:
            raise ValueError(f'reference patch does not reproduce reviewed event {key}')
    authored = sum('authored' in ins for event in events.values() for ins in event['instructions'])
    if authored:
        raise ValueError(f'{authored} new instruction shapes require an authored-code review')
    # Defense against accidentally reintroducing the old source catalog.
    encoded = json.dumps(result, ensure_ascii=True, separators=(',', ':'))
    if '$Event(' in encoded or 'function()' in encoded or 'arg_data' in encoded:
        raise ValueError('export contains source scripts or complete instruction data')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--originals', required=True, type=Path)
    parser.add_argument('--bundle', type=Path, default=ROOT / 'research/bb_inputs.db')
    parser.add_argument('--catalog', type=Path, default=ROOT / 'tools/bb_enemizer/native_event_catalog.json')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise ValueError('choose a fresh export output')
    result = generate(json.loads(args.originals.read_text()), NativeEventCatalog(args.catalog), args.bundle)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, sort_keys=True, separators=(',', ':')) + '\n')
    print(json.dumps({'routes': len(result['routes']), 'events': len(result['events']),
                      'bytes': args.output.stat().st_size,
                      'sha256': hashlib.sha256(args.output.read_bytes()).hexdigest()}))


if __name__ == '__main__':
    main()
