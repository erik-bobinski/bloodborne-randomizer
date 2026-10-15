"""Compare reference-patch composition to the private development compiler.

This development check reads original game inputs. None are written or packaged.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.bb_enemizer.native_events import NativeEventCatalog
from tools.bb_enemizer.native_routes import NativeRoutes
from tools.bb_enemizer.boss_pool import compose_event_patches
from tools.bb_enemizer.good_boss_pool import assign_good_bosses
from tools.build_boss_encounters import ARENAS, PACKAGES, patch_pair_events, reusable_recipes, chalice_recipes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--originals', required=True, type=Path)
    parser.add_argument('--deltas', required=True, type=Path)
    parser.add_argument('--seeds', type=int, default=20)
    args = parser.parse_args()
    original = json.loads(args.originals.read_text())
    data = json.loads(args.deltas.read_text())
    runtime = NativeRoutes(data, original)
    catalog = NativeEventCatalog()
    texts = {name + '.js': catalog.source(name + '.js', record) for name, record in original.items()}
    recipes = reusable_recipes()
    recipes.update(chalice_recipes())
    from tools.bb_enemizer.boss_canary import event_blocks
    cached = lru_cache(maxsize=256)(event_blocks)
    def parse(text):
        return dict(cached(text))
    for name, module in list(sys.modules.items()):
        if name.startswith('tools.') and getattr(module, 'event_blocks', None) is event_blocks:
            module.event_blocks = parse

    @lru_cache(maxsize=None)
    def variant(route):
        if route.startswith('winter-lanterns:'):
            from tools.bb_enemizer.winter_lanterns import patch_winter_lanterns
            map_name = route.split(':', 1)[1].split('/')[0]
            return patch_winter_lanterns(map_name, texts[map_name + '.emevd.dcx.js'])
        if route.startswith('scripted:'):
            from tools.bb_enemizer.scripted_fallbacks import patch_initializers
            key = route.removeprefix('scripted:').removesuffix('/remove')
            map_name = key.split(':')[0]
            return patch_initializers(map_name, texts[map_name + '.emevd.dcx.js'], [key])
        arena, donor = route.split('/')
        return patch_pair_events(ARENAS[arena], PACKAGES[donor], texts, recipes, {},
                                 materialized=True, relocations={})

    count = 0
    for seed in range(args.seeds):
        assignment = assign_good_bosses(f'delta-equivalence-{seed}',
                                       {tuple(route.split('/')) for route, metadata in data['routes'].items()
                                        if metadata.get('kind', 'boss') == 'boss'}, allow_self=False)
        routes = [arena + '/' + donor for arena, donor in assignment.arena_to_donor.items()]
        routes.extend(route for route, metadata in data['routes'].items()
                      if metadata.get('kind') == 'modifier' and (seed == 0 or
                          hashlib.sha256(f'{seed}:{route}'.encode()).digest()[0] % 2 == 0))
        actual = runtime.compose(routes)
        for filename, record in actual.items():
            source = texts[filename + '.js']
            selected = [route for route in routes if data['routes'][route]['file'] == filename]
            combined = compose_event_patches(source, [variant(route) for route in selected],
                                             record['protected'], record['terminals'])
            terminal_ids = {row['event_id'] for row in record['terminals']}
            protected = [eid for eid in record['protected'] if eid not in terminal_ids]
            expected = catalog.recipe(original[filename], source, combined, protected, record['terminals'])
            if expected['fingerprints'] != record['recipe']['fingerprints']:
                differing = [eid for eid in expected['fingerprints'].keys() | record['recipe']['fingerprints'].keys()
                             if expected['fingerprints'].get(eid) != record['recipe']['fingerprints'].get(eid)]
                raise ValueError(f'composition differs: seed {seed}, {filename}, events {differing}')
            count += 1
        print(f'compared seed {seed}: {len(routes)} routes, {len(actual)} files', flush=True)
    print(json.dumps({'seeds': args.seeds, 'composed_files': count, 'exact_fingerprints': True}))


if __name__ == '__main__':
    main()
