"""Private development builds using the pinned oracle while catalogs refresh.

Does not alter production generation or install outputs. Every build exercises
the real builder/writer including materialization, FX preflight and receipts.
"""
import argparse
import copy
import json
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--source-root', type=Path, required=True)
parser.add_argument('--config', type=Path, required=True)
parser.add_argument('--writer', type=Path, required=True)
parser.add_argument('--darkscript', type=Path, required=True)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--pair', action='append', default=[], help='arena:donor')
parser.add_argument('--donor-coverage', action='store_true', help='Build one new receiver route per implemented donor')
parser.add_argument('--native', action='store_true', help='Use production native event catalog instead of oracle')
args = parser.parse_args()
sys.path.insert(0, str(args.source_root))
from tools import build_boss_encounters as builder
from tools.build_boss_canary import compile_events
from tools.bb_enemizer import native_events
from tools.bb_enemizer.boss_canary import event_blocks

config = json.loads(args.config.read_text(encoding='utf-8-sig'))
args.output.mkdir(parents=True, exist_ok=False)
original_read = native_events.read_native_sources
oracle_context = {}


def oracle_read(command, originals, output, catalog):
    texts, native = original_read(command, originals, output, catalog)
    source = output.parent / 'validation-oracle-original-source'
    compile_events(args.darkscript, 'decompile', originals, source, 'common.emevd.dcx.js')
    texts = {name: (source / name).read_text(encoding='utf-8-sig') for name in texts}
    oracle_context.update(texts=texts, native=native)
    return texts, native


def oracle_recipe(self, native, before, after, protected):
    filename = next(name for name, value in oracle_context['native'].items()
                    if value['sha256'] == native['sha256'])
    old, new = event_blocks(before), event_blocks(after)
    for eid in protected:
        if old[eid] != new[eid]:
            raise ValueError('oracle validation changes protected progression')
    with tempfile.TemporaryDirectory(prefix='bb-private-oracle-') as directory:
        root = Path(directory)
        source, compiled = root / 'source', root / 'compiled'
        source.mkdir()
        for name, text in oracle_context['texts'].items():
            (source / name).write_text(after if name == filename + '.js' else text, encoding='utf-8')
        compile_events(args.darkscript, 'compile', source, compiled, filename)
        dump = root / 'native.json'
        subprocess.run([str(args.writer), '--native-event-dump', str(compiled), str(dump)], check=True)
        emitted = json.loads(dump.read_text())[filename]
        original_ids = {e['id'] for e in native['events']}
        unexpected = {e['id'] for e in emitted['events']} - set(new) - original_ids
        if unexpected:
            raise ValueError(f'oracle emitted undeclared new events: {sorted(unexpected)}')
        changed = [copy.deepcopy(e) for e in emitted['events']
                   if e['id'] in new and new[e['id']] != old.get(e['id'])]
        return {'format': 'bb-native-event-recipe-v1', 'original_sha256': native['sha256'],
                'events': changed, 'fingerprints': {str(e['id']): native_events.fingerprint(e) for e in changed},
                'protected_events': protected}


if not args.native:
    native_events.read_native_sources = oracle_read
    native_events.NativeEventCatalog.recipe = oracle_recipe
real_run = subprocess.run
writer_log = {}
def logged_run(command, *positional, **keyword):
    if '--boss-encounters' not in command:
        return real_run(command, *positional, **keyword)
    should_check = keyword.pop('check', False)
    result = real_run(command, *positional, capture_output=True, text=True, **keyword)
    writer_log.update(stdout=result.stdout, stderr=result.stderr)
    if result.stdout:
        print(result.stdout, end='', flush=True)
    if result.stderr:
        print(result.stderr, end='', file=sys.stderr, flush=True)
    if should_check:
        result.check_returncode()
    return result
subprocess.run = logged_run
results = []
if args.donor_coverage:
    recipes = {**builder.reusable_recipes(), **builder.chalice_recipes()}
    for index, donor in enumerate(sorted(builder.PACKAGES)):
        choices = sorted(pair for pair, recipe in recipes.items()
                         if pair[1] == donor and recipe.adapter == 'all-boss-owner-admitted-v1')
        if not choices:
            choices = sorted(pair for pair in builder.good_boss_routes() if pair[1] == donor)
        arena, donor = choices[index % len(choices)]
        args.pair.append(arena + ':' + donor)
if not args.pair:
    parser.error('supply --pair or --donor-coverage')
for selection in args.pair:
    arena, donor = selection.split(':', 1)
    output = args.output / (arena + '--' + donor)
    command = ['--arena', arena, '--donor', donor, '--seed', 'private-oracle-validation',
               '--output', str(output), '--writer', str(args.writer), '--apply',
               '--bundle', str(args.source_root / 'research/bb_inputs.db')]
    for field in ('gameparam', 'paramdef', 'maps', 'scripts', 'events', 'sfx', 'characters'):
        command += ['--' + field, config[field]]
    row = {'arena': arena, 'donor': donor, 'output': str(output)}
    writer_log.clear()
    try:
        builder.main(command)
        row['status'] = 'passed'
    except Exception as error:
        row.update(status='failed', error=f'{type(error).__name__}: {error}', traceback=traceback.format_exc())
    if writer_log:
        row['writer_log'] = dict(writer_log)
    results.append(row)
    (args.output / 'validation-report.json').write_text(json.dumps(results, indent=2) + '\n')
    print(json.dumps({k: row[k] for k in ('arena', 'donor', 'status')}), flush=True)
