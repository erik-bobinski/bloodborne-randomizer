"""Classify the logical boss IDs each reviewed route uses, before relocation.

For every route this records how each ID in 12990000-12997999 reaches the
event-flag store: as an event (with the slots it is initialized in), as a
flag that something reads or writes, or as part of a value or batch range.
It also records where the relocation places each ID and which slot
completions previously landed on another ID.

    python -m tools.audit_boss_flags --output docs/native-flag-groups-audit.json
"""
from __future__ import annotations

import argparse
import dataclasses
import importlib
import json
import pkgutil
import re
import sys
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.bb_enemizer import boss_canary  # noqa: E402
from tools.bb_enemizer.flag_usage import FlagUsage  # noqa: E402
from tools.bb_enemizer.native_flags import LOGICAL_TOKEN, is_logical, relocate_route  # noqa: E402


def _labels() -> dict[int, list[str]]:
    """Names the adapter modules give their logical IDs."""
    import tools.bb_enemizer as package
    import tools.build_boss_encounters as builder
    found: dict[int, set[str]] = defaultdict(set)
    defaults: dict[int, set[str]] = defaultdict(set)

    def visit(owner: str, name: str, value, depth: int = 0, into=found) -> None:
        if depth > 3 or isinstance(value, bool):
            return
        if isinstance(value, int):
            if is_logical(value) and not re.search(r'(MIN|MAX)(_ID)?$', name):
                into[value].add(f'{owner}.{name}')
        elif isinstance(value, (tuple, list)):
            for index, item in enumerate(value):
                visit(owner, f'{name}[{index}]', item, depth + 1, into)
        elif isinstance(value, dict):
            for key, item in value.items():
                visit(owner, f'{name}[{key}]', item, depth + 1, into)
        elif dataclasses.is_dataclass(value) and not isinstance(value, type):
            for item in dataclasses.fields(value):
                visit(owner, f'{name}.{item.name}', getattr(value, item.name), depth + 1, into)
        elif dataclasses.is_dataclass(value):
            for item in dataclasses.fields(value):
                if isinstance(item.default, int):
                    visit(owner, f'{name}.{item.name}', item.default, depth + 1, defaults)

    modules = [importlib.import_module(f'tools.bb_enemizer.{info.name}')
               for info in pkgutil.iter_modules(package.__path__)]
    for module in [*modules, builder]:
        if not LOGICAL_TOKEN.search(Path(module.__file__).read_text(encoding='utf-8')):
            continue
        short = module.__name__.rsplit('.', 1)[1]
        for name, value in vars(module).items():
            if not name.startswith('__'):
                visit(short, name, value)
    named = {value: sorted(names) for value, names in found.items()}
    for value, names in defaults.items():
        named.setdefault(value, sorted(names))
    # Name IDs an adapter derives from a base field, such as first+2.
    bases = dict(named)
    for value in range(12990000, 12998000):
        if value in named:
            continue
        base = next((value - offset for offset in range(1, 41)
                     if (value - offset) // 100 == value // 100 and value - offset in bases), None)
        if base is not None:
            named[value] = [f'{name}+{value - base}' for name in bases[base]]
    return named


def _owners() -> dict[str, set[int]]:
    """Logical literals spelled in each adapter module's source."""
    found = {}
    for path in [*sorted((ROOT / 'tools/bb_enemizer').glob('*.py')),
                 ROOT / 'tools/build_boss_encounters.py']:
        values = {int(token) for token in LOGICAL_TOKEN.findall(path.read_text(encoding='utf-8'))}
        if values:
            found[path.stem] = values
    return found


def _route_modules(values: set[int], owners: dict[str, set[int]]) -> list[str]:
    exact = sorted(name for name, spelled in owners.items() if spelled & values)
    if exact:
        return exact
    blocks = {value // 100 for value in values}
    return sorted(name for name, spelled in owners.items()
                  if blocks & {value // 100 for value in spelled})


def _reader_kind(statement: str) -> str:
    text = statement.strip()
    if 'WaitFor(' in text:
        return 'wait'
    if text.startswith('EndIf(') or 'EndIf(' in text:
        return 'end'
    if re.match(r'(\}\s*else\s+)?if\s*\(|GotoIf\(|SkipIf', text):
        return 'branch'
    return 'condition'


def audit() -> dict:
    from tools.bb_enemizer.native_events import NativeEventCatalog
    from tools.build_boss_encounters import (
        ARENAS, PACKAGES, _adapter_events, chalice_recipes, good_boss_routes, reusable_recipes,
    )
    catalog = NativeEventCatalog()
    texts = {name: '\n\n'.join(next(iter(variants.values())) for variants in events.values()) + '\n'
             for name, events in catalog.data['sources'].items()}
    recipes = reusable_recipes()
    recipes.update(chalice_recipes())
    cached = lru_cache(maxsize=128)(boss_canary.event_blocks)
    for name, module in list(sys.modules.items()):
        if name.startswith('tools.') and getattr(module, 'event_blocks', None) is boss_canary.event_blocks:
            module.event_blocks = lambda text: dict(cached(text))
    common_text = texts['common.emevd.dcx.js']
    common = dict(cached(common_text))
    labels = _labels()
    owners = _owners()
    routes = {}
    for arena_key, donor_key in sorted(good_boss_routes()):
        arena, donor = ARENAS[arena_key], PACKAGES[donor_key]
        logical = _adapter_events(arena, donor, texts, recipes, {}, True)
        values = {int(token) for token in LOGICAL_TOKEN.findall(logical)}
        if not values:
            continue
        blocks = dict(cached(logical))
        focus = {eid: block for eid, block in blocks.items() if LOGICAL_TOKEN.search(block)}
        usage = FlagUsage(focus, {**common, **blocks}, interesting=is_logical)
        _, relocation = relocate_route(arena_key, logical, common_text)
        events = {eid for eid in blocks if is_logical(eid)}
        completions = defaultdict(list)
        for eid in events:
            for slot in sorted(usage.slots.get(eid, ())):
                completions[eid + slot].append([eid, slot])
        readers = defaultdict(set)
        for uses in usage.uses.values():
            for use in uses:
                if use.kind != 'read':
                    continue
                readers[use.value].add(_reader_kind(use.statement))
                for flag in range(use.value + 1, use.value + use.width):
                    readers[flag].add('range')
        for eid, statements in usage.self_reads.items():
            if any('ThisEventSlot()' in statement for statement in statements):
                for flag in usage.completions(eid) or {eid}:
                    readers[flag].add('this-event-slot')
            if any('ThisEvent()' in statement for statement in statements):
                readers[eid].add('this-event')
        rows = []
        for value in sorted(values | {flag for flag in completions if is_logical(flag)}):
            uses = usage.uses.get(value, [])
            rows.append({
                'logical': value,
                'native': relocation.translate(value) if value in values else None,
                'names': labels.get(value, []),
                'event': value in events,
                'slots': sorted(usage.slots.get(value, ())) if value in events else [],
                'read': bool(readers.get(value)),
                'readers': sorted(readers.get(value, ())),
                'written': any(use.kind == 'write' for use in uses),
                'completed_by_other_slots': [pair for pair in completions.get(value, [])
                                             if pair[0] != value],
            })
        routes[f'{arena_key}<-{donor_key}'] = {
            'event_file': arena.event_file,
            'modules': _route_modules(values, owners),
            'logical_blocks': sorted({value // 100 * 100 for value in values}),
            'window': relocation.record()['window'],
            'ids': rows,
        }
    return {'format': 'bb-native-flag-audit-v1', 'logical_range': [12990000, 12997999],
            'routes': routes}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    report = audit()
    args.output.write_text(json.dumps(report, indent=1, sort_keys=True) + '\n',
                           encoding='utf-8', newline='\n')
    print(json.dumps({'routes': len(report['routes'])}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
