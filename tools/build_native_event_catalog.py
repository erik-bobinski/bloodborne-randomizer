"""Refresh authored native event recipes with the pinned development oracle.

Seed generation consumes the resulting recipes, never this tool or DarkScript.
The catalog contains reviewed event bodies and literal instruction encodings;
it does not vendor the compiler's EMEDF instruction definitions.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import base64
import struct
import sys
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.bb_inputs import read_prefix
from tools.bb_enemizer.boss_canary import event_blocks
from tools.build_boss_canary import compile_events
from tools.build_cathedral_emevd import DARKSCRIPT_SHA256
from tools.build_boss_encounters import (
    ARENAS, PACKAGES, good_boss_routes, patch_pair_events, reusable_recipes, chalice_recipes,
)

CALL = re.compile(r"^\s*\$?\w+\([^\n]*\);\s*$")
INITIALIZER = re.compile(r"\$InitializeEvent\(\s*[^,]+,\s*(\d+)")


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def dump(writer: Path, source: Path, output: Path) -> dict:
    subprocess.run(['dotnet', str(writer), '--native-event-dump', str(source), str(output)], check=True)
    return json.loads(output.read_text())


def generate(args) -> dict:
    if hashlib.sha256(args.darkscript.read_bytes()).hexdigest() != DARKSCRIPT_SHA256:
        raise ValueError('catalog refresh requires the pinned DarkScript 3.6.3 oracle')
    # Adapters repeatedly inspect the same original maps. Cache parses for the
    # oracle sweep, returning fresh dictionaries to preserve caller ownership.
    original_parser = event_blocks
    cached = lru_cache(maxsize=128)(original_parser)
    def copied_parse(text):
        return dict(cached(text))
    for module_name, module in list(sys.modules.items()):
        if module_name.startswith('tools.') and getattr(module, 'event_blocks', None) is original_parser:
            module.event_blocks = copied_parse
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=args.resume)
    bundled = {Path(name).name: blob.decode('utf-8-sig')
               for name, blob in read_prefix(args.bundle, 'event/').items()}
    # Each --events directory is one complete installed layer: the base game
    # and, separately, the 1.09 update staged over it. Players build from
    # whichever they have, so every route is compiled against every layer.
    layers = []
    for index, events in enumerate(args.events):
        layer = work / f'layer{index}'
        original, source = layer / 'original', layer / 'source'
        original.mkdir(parents=True, exist_ok=args.resume)
        for name in bundled:
            shutil.copyfile(events / name.removesuffix('.js'), original / name.removesuffix('.js'))
        if not args.resume:
            compile_events(args.darkscript, 'decompile', original, source, 'm24_01_00_00.emevd.dcx.js')
        texts = {name: (source / name).read_text(encoding='utf-8-sig') for name in bundled}
        native = (json.loads((layer / 'original-native.json').read_text()) if args.resume
                  else dump(args.writer, original, layer / 'original-native.json'))
        for name, record in native.items():
            if hashlib.sha256((original / name).read_bytes()).hexdigest() != record['sha256']:
                raise ValueError('resume inputs differ from the extracted native originals')
        layers.append((texts, native))
    installed = layers[0][0]
    sources = {}
    for texts, native_originals in layers:
        for name, text in texts.items():
            records = native_originals[name.removesuffix('.js')]
            for eid, block in event_blocks(text).items():
                witnesses = sources.setdefault(name, {}).setdefault(str(eid), {})
                if witnesses.setdefault(records['fingerprints'][str(eid)], block) != block:
                    raise ValueError(f'native fingerprint has two source texts: {name} {eid}')

    recipes = reusable_recipes()
    recipes.update(chalice_recipes())
    blocks, calls, coverage = {}, {}, []
    direct_statements = {}
    for texts, native_originals in layers:
        for name, text in texts.items():
            native = native_originals[name.removesuffix('.js')]
            constructor = next((e for e in native['events'] if e['id'] == 0), None)
            if constructor is None:
                continue
            initializers = [i for i in constructor['instructions'] if i['bank'] == 2000 and i['id'] in (0, 6)]
            at = 0
            for line in event_blocks(text)[0].splitlines():
                match = re.fullmatch(r'\s*\$?Initialize(?:Common)?Event\(\s*(\d+)\s*,\s*(\d+)[^\n]*\);\s*', line)
                if match:
                    slot, eid = map(int, match.groups())
                    while at < len(initializers):
                        instruction = initializers[at]
                        at += 1
                        data = base64.b64decode(instruction['arg_data'])
                        if len(data) >= 8 and struct.unpack_from('<II', data) == (slot, eid):
                            direct_statements.setdefault(line.strip(), [instruction])
                            break
                    else:
                        raise ValueError(f'no original initializer witness for {name}: {line}')
    # An initializer's argument encoding follows its callee's parameters.
    # Routes at one arena share native event IDs, so each body and statement
    # is compiled against the callees of the route that emitted it.
    common_ids = set(event_blocks(installed['common.emevd.dcx.js']))
    contexts = {}

    def callees(body: str, route: dict) -> tuple:
        found, pending = {}, [body]
        while pending:
            for match in INITIALIZER.finditer(pending.pop()):
                eid = int(match[1])
                if eid in common_ids or eid in found:
                    continue
                if eid not in route:
                    raise ValueError(f'no development callee definition for {eid}')
                found[eid] = route[eid]
                pending.append(route[eid])
        return tuple(sorted(found.items()))

    def collect(text: str, before: str | None = None) -> None:
        route = event_blocks(text)
        old = event_blocks(before) if before else {}
        for eid, block in route.items():
            if eid != 0 and before is not None and old.get(eid) != block:
                blocks.setdefault(digest(block), block)
                contexts.setdefault(('event', digest(block)), set()).add(callees(block, route))
            elif eid == 0:
                for line in block.splitlines()[1:-1]:
                    if CALL.fullmatch(line) and line.strip() not in direct_statements:
                        calls.setdefault(line.strip(), line.strip())
                        contexts.setdefault(('call', line.strip()), set()).add(
                            callees(line.strip(), route))

    variants = [bundled, *(texts for texts, _native in layers)]
    for texts in variants:
        for text in texts.values():
            collect(text)
    for route_index, (arena_key, donor_key) in enumerate(sorted(good_boss_routes()), 1):
        arena, donor = ARENAS[arena_key], PACKAGES[donor_key]
        for texts in variants:
            try:
                patched = patch_pair_events(arena, donor, texts, recipes, {}, materialized=True)
            except ValueError as exc:
                raise ValueError(f'{arena_key}/{donor_key}: {exc}') from exc
            collect(patched, texts[arena.event_file])
        coverage.append([arena_key, donor_key])
        if route_index % 25 == 0:
            print(f'reviewed {route_index} source routes across {len(variants)} variants', flush=True)
    from tools.bb_enemizer.winter_lanterns import CALLEES, patch_winter_lanterns
    for name in CALLEES:
        for texts in variants:
            collect(patch_winter_lanterns(name, texts[name + '.emevd.dcx.js']), texts[name + '.emevd.dcx.js'])

    # Compile each distinct body once under an isolated temporary ID. The ID
    # is restored after export; instruction arguments and parameter records
    # remain exactly as compiled. Constructors use individual literal calls,
    # allowing seed-dependent insertions/removals without a script compiler.
    # A fresh stage prevents stale batches from a prior resume entering the
    # oracle dump and shadowing newly compiled temporary event IDs.
    import uuid
    stage = work / ('recipes-' + uuid.uuid4().hex)
    source_out, compiled = stage / 'source', stage / 'compiled'
    source_out.mkdir(parents=True)
    header = installed['m24_01_00_00.emevd.dcx.js'].split('$Event(', 1)[0]
    (source_out / 'common.emevd.dcx.js').write_text(installed['common.emevd.dcx.js'], encoding='utf-8')
    entries = [('event', key, body, context) for key, body in blocks.items()
               for context in sorted(contexts[('event', key)])]
    entries += [('call', key, f'$Event(0, Default, function() {{\n    {body}\n}});', context)
                for key, body in calls.items() for context in sorted(contexts[('call', key)])]
    index = {}
    files = {}
    aliases = {}
    # Bounded batches keep the oracle's per-file parser/compiler work small.
    for offset in range(0, len(entries), 100):
        chunk = entries[offset:offset + 100]
        filename = f'recipes{offset // 100:04d}.emevd.dcx.js'
        bodies = []
        local_aliases = {}
        extra_definitions = []
        def resolve_calls(body, context):
            definitions = dict(context)
            def resolve(match):
                eid = int(match[2])
                if eid in common_ids:
                    return match[0]
                key = (eid, digest(definitions[eid]))
                if key not in local_aliases:
                    alias = 800000000 + len(aliases) + 1
                    aliases[alias] = eid
                    local_aliases[key] = alias
                    definition = re.sub(r'\$Event\(\d+,', f'$Event({alias},', definitions[eid], count=1)
                    extra_definitions.append(resolve_calls(definition, context))
                return match[1] + str(local_aliases[key]) + match[3]
            return re.sub(r'(\$InitializeEvent\(\s*[^,]+,\s*)(\d+)([^\n;]*)', resolve, body)
        for n, (kind, key, body, context) in enumerate(chunk, start=offset + 1):
            temp_id = 900000000 + n
            bodies.append(resolve_calls(re.sub(r'\$Event\(\d+,', f'$Event({temp_id},', body, count=1),
                                        context))
            index[temp_id] = (kind, key, int(re.search(r'\$Event\((\d+),', body)[1]))
        bodies += extra_definitions
        (source_out / filename).write_text(header + '\n\n'.join(bodies) + '\n', encoding='utf-8')
        files[filename.removesuffix('.js')] = chunk
    compile_events(args.darkscript, 'compile', source_out, compiled, next(iter(files)))
    emitted = dump(args.writer, compiled, stage / 'native.json')
    events, statements = {}, {}
    for file in emitted.values():
        for event in file['events']:
            if event['id'] not in index:
                continue
            kind, key, real_id = index[event['id']]
            event['id'] = real_id
            for instruction in event['instructions']:
                data = bytearray(base64.b64decode(instruction['arg_data']))
                if instruction['bank'] == 2000 and instruction['id'] == 0 and len(data) >= 8:
                    target = struct.unpack_from('<I', data, 4)[0]
                    if target in aliases:
                        struct.pack_into('<I', data, 4, aliases[target])
                        instruction['arg_data'] = base64.b64encode(data).decode()
            if kind == 'event':
                if events.setdefault(key, event) != event:
                    raise ValueError(f'event body {key} encodes differently for its callers')
            else:
                if event['parameters']:
                    raise ValueError('constructor literal acquired parameter substitutions')
                if statements.setdefault(key, event['instructions']) != event['instructions']:
                    raise ValueError(f'constructor statement encodes differently for its callers: {key}')
    if len(events) != len(blocks) or len(statements) != len(calls):
        raise ValueError('oracle failed to emit the complete recipe corpus')
    statements.update(direct_statements)
    # Which witness each installed layer has, so coverage is checked per layer.
    layer_witnesses = []
    for _texts, native in layers:
        layer_witnesses.append({
            name: {eid: fingerprints[eid] for eid in witnesses if eid in fingerprints}
            for name, witnesses in sources.items()
            for fingerprints in [native[name.removesuffix('.js')]['fingerprints']]})
    result = {'format': 'bb-native-event-catalog-v1', 'coverage': coverage, 'layers': layer_witnesses,
              'sources': sources, 'events': events, 'statements': statements}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, sort_keys=True, separators=(',', ':')) + '\n',
                           encoding='utf-8', newline='\n')
    return {'routes': len(coverage), 'events': len(events), 'statements': len(statements)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--events', type=Path, action='append', required=True,
                        help='complete original event directory for one installed layer; '
                             'repeat for the base game and the 1.09 update staged over it')
    for name in ('darkscript', 'writer', 'work', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--bundle', type=Path, default=ROOT / 'research/bb_inputs.db')
    parser.add_argument('--resume', action='store_true', help='reuse completed original-source extraction')
    print(json.dumps(generate(parser.parse_args()), sort_keys=True))


if __name__ == '__main__':
    main()
