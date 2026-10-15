"""Exercise every story receiver/donor pair without publishing or installing.

The output separates registry, source patch, protected progression, plan and
native catalog evidence. Success is static evidence, never a gameplay claim.
"""
import argparse
import json
import sys
import tempfile
import copy
import subprocess
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

_source_parser = argparse.ArgumentParser(add_help=False)
_source_parser.add_argument('--source-root', type=Path)
_source_args, _ = _source_parser.parse_known_args()
sys.path.insert(0, str(_source_args.source_root or Path(__file__).resolve().parents[1]))
from tools import build_boss_encounters as builder
from tools.bb_inputs import read_blob
from tools.bb_enemizer.boss_canary import event_blocks
from tools.bb_enemizer.inventory import load_slots
from tools.bb_enemizer.native_events import NativeEventCatalog, read_native_sources
from tools.bb_enemizer.scaling import load_params
from tools.bb_enemizer.stable_arena_adapter import receiving_arena


def audit(bundle, native_config=None, selected_pairs=None, preflight=False):
    recipes = {**builder.reusable_recipes(), **builder.chalice_recipes()}
    routes = builder.good_boss_routes()
    donors = sorted(builder.PACKAGES)
    receivers = sorted(builder.ARENAS)
    files = {p.event_file for p in builder.PACKAGES.values()}
    files |= {builder.ARENAS[k].event_file for k in receivers}
    files.add('common.emevd.dcx.js')
    texts = {f: read_blob(bundle, 'event/' + f).decode('utf-8-sig') for f in files}
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        inventory = root / 'slots.tsv'
        inventory.write_bytes(read_blob(bundle, 'mined/msb_enemies.tsv'))
        slots = load_slots(inventory, fixed_maps_only=False)
        npcs, effects = load_params(bundle)
        native = None
        catalog = NativeEventCatalog()
        if native_config:
            native_texts, native = read_native_sources([native_config['writer']],
                Path(native_config['events']), root / 'native.json', catalog)
            texts.update(native_texts)
        rows = []
        pin_args = None
        if preflight:
            pin_args = SimpleNamespace(writer=Path(native_config['writer']), dotnet=None,
                maps=Path(native_config['maps']), sfx=Path(native_config['sfx']), _actor_pin_cache={})
        def legacy_plan(arena, donor):
            from tools.bb_enemizer import native_events
            from tools.bb_enemizer.boss_pool import combine_native_plans
            class Captured(Exception):
                pass
            captured = {}
            real_preflight = builder.preflight_boss_effects
            real_read = native_events.read_native_sources
            def capture(arguments, scratch, pairs, plans):
                captured['plan'] = combine_native_plans(arguments.seed, plans)
                raise Captured()
            def cached_read(command, originals, output, catalog):
                return dict(texts), dict(native)
            builder.preflight_boss_effects = capture
            native_events.read_native_sources = cached_read
            command = ['--arena', arena, '--donor', donor, '--seed', 'matrix-audit',
                '--output', str(root / 'legacy-never-published'), '--apply', '--bundle', str(bundle)]
            for field in ('writer', 'gameparam', 'paramdef', 'maps', 'scripts', 'events', 'sfx', 'characters'):
                command += ['--' + field, native_config[field]]
            try:
                try:
                    builder.main(command)
                except Captured:
                    return captured['plan']
                raise ValueError('legacy capture unexpectedly completed build')
            finally:
                builder.preflight_boss_effects = real_preflight
                native_events.read_native_sources = real_read
        for arena_key in receivers:
            for donor_key in donors:
                if arena_key == donor_key:
                    continue
                pair = (arena_key, donor_key)
                if selected_pairs is not None and pair not in selected_pairs:
                    continue
                row = {'arena': arena_key, 'donor': donor_key, 'registered': pair in routes}
                rows.append(row)
                if pair not in routes:
                    row['status'] = 'unregistered'
                    continue
                stage = 'patch'
                try:
                    arena, donor = builder.ARENAS[arena_key], builder.PACKAGES[donor_key]
                    relocations = {}
                    patched = builder.patch_pair_events(arena, donor, texts, recipes, {}, materialized=True,
                                                        relocations=relocations)
                    row['patch'] = 'passed'
                    stage = 'progression'
                    completion = receiving_arena(arena_key).completion_event
                    before, after = event_blocks(texts[arena.event_file]), event_blocks(patched)
                    if before[completion] != after[completion]:
                        raise ValueError('destination completion event changed')
                    row['progression'] = 'passed'
                    row['changed_events'] = [e for e in after if after[e] != before.get(e)]
                    stage = 'plan'
                    if pair in recipes:
                        plan = recipes[pair].native_plan(slots, npcs, effects, 'matrix-audit')
                        if preflight:
                            if plan.get('boss_actor_additions'):
                                plan['boss_actor_additions'] = builder.pin_actor_requirements(pin_args, plan['boss_actor_additions'])
                            if plan.get('primary_init_source_bindings'):
                                plan['boss_actor_initializations'] = builder.pin_actor_requirements(pin_args, plan['primary_init_source_bindings'])
                            if plan.get('boss_region_additions'):
                                plan['boss_region_additions'] = builder.pin_region_requirements(pin_args, plan['boss_region_additions'])
                            if plan.get('boss_object_additions'):
                                plan['boss_object_additions'] = builder.pin_object_requirements(pin_args, plan['boss_object_additions'])
                            builder.verify_retained_helpers(pin_args, plan)
                            if donor.key == 'ludwig':
                                builder.apply_ludwig_effect_delivery(plan)
                            plan = builder.relocate_plan(plan, relocations[arena.key])
                        row['plan'] = 'passed'
                        row['physical_destination_maps'] = sorted({r['destination_map']
                            for r in plan.get('primary_init_source_bindings', [])})
                        row['materialized_requirements'] = {k: plan.get(k, []) for k in (
                            'boss_actor_additions', 'boss_region_additions',
                            'boss_generator_additions', 'boss_object_additions')}
                        row['effects'] = {k: plan.get(k, []) for k in (
                            'boss_ffx_merges', 'boss_character_ffx_requirements',
                            'boss_bullet_ffx_requirements', 'boss_sfx_additions',
                            'boss_character_ffx_bank_requirements')}
                    else:
                        row['plan'] = 'specialized-builder-dispatch-not-exercised'
                        if preflight:
                            plan = legacy_plan(arena_key, donor_key)
                            row['plan'] = 'passed-real-specialized-builder-dispatch'
                    if preflight and native_config.get('plan_output'):
                        plan_path = Path(native_config['plan_output']) / (arena_key + '--' + donor_key + '.json')
                        plan_path.parent.mkdir(parents=True, exist_ok=True)
                        plan_path.write_text(json.dumps(plan, indent=2) + '\n', encoding='utf-8')
                        row['plan_file'] = str(plan_path)
                    stage = 'native_catalog'
                    if native is not None:
                        recipe = catalog.recipe(native[arena.event_file.removesuffix('.js')],
                            texts[arena.event_file], patched, [completion])
                        row['native_catalog'] = 'passed'
                        row['native_edit_count'] = len(recipe['events'])
                    else:
                        row['native_catalog'] = 'not-requested'
                    if preflight:
                        stage = 'ffx_preflight'
                        scratch = root / ('ffx-' + arena_key + '--' + donor_key)
                        scratch.mkdir()
                        arguments = SimpleNamespace(seed='matrix-audit', writer=Path(native_config['writer']),
                            dotnet=None, sfx=Path(native_config['sfx']))
                        builder.preflight_boss_effects(arguments, scratch, [(arena, donor)], [plan])
                        row['ffx_preflight'] = 'passed' if plan.get('boss_ffx_merges') else 'no-declared-merges'
                    row['status'] = 'passed'
                except Exception as error:
                    row['status'] = 'failed'
                    row['failure_stage'] = stage
                    row['error'] = f'{type(error).__name__}: {error}'
                    if isinstance(error, subprocess.CalledProcessError):
                        row['writer_stdout'] = error.stdout
                        row['writer_stderr'] = error.stderr
                print(json.dumps({'arena': arena_key, 'donor': donor_key, 'status': row['status'],
                    'failure_stage': row.get('failure_stage')}), flush=True)
                if native_config and native_config.get('checkpoint_output'):
                    Path(native_config['checkpoint_output']).write_text(json.dumps(rows, indent=2) + '\n', encoding='utf-8')
        return {'format': 'bb-boss-matrix-audit-v1', 'receivers': list(receivers),
            'donors': donors, 'pair_count': len(rows), 'registered_count': len(routes),
            'native_controls': [{'arena': k, 'donor': k, 'status': 'vanilla-control-not-built'}
                                for k in receivers if k in donors],
            'declared_unavailable': ['loran-darkbeast: no implemented independent donor identity'],
            'summary': dict(Counter(r['status'] for r in rows)), 'pairs': rows,
            'scope': ('actual native actor/region/object pins, retained helpers, final plans, native catalog and native FFX preflight'
                      if preflight else 'static patch, completion preservation, reusable plan, optional native catalog')
                     + '; no installation or gameplay'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-root', type=Path, help='Import implementation from an isolated worktree')
    parser.add_argument('--bundle', type=Path, default=Path(__file__).resolve().parents[1] / 'research/bb_inputs.db')
    parser.add_argument('--native-config', type=Path)
    parser.add_argument('--retry-report', type=Path, help='Recheck only failed pairs from a previous audit')
    parser.add_argument('--preflight', action='store_true', help='Actual native FFX checks plus legacy builder plan dispatch')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    config = json.loads(args.native_config.read_text(encoding='utf-8-sig')) if args.native_config else None
    if args.preflight and not config:
        parser.error('--preflight requires --native-config')
    if args.preflight:
        original_run = subprocess.run
        def logged_preflight(command, *positional, **keyword):
            if '--boss-ffx-preflight' not in command:
                return original_run(command, *positional, **keyword)
            check = keyword.pop('check', False)
            result = original_run(command, *positional, capture_output=True, text=True, **keyword)
            if check:
                result.check_returncode()
            return result
        subprocess.run = logged_preflight
    if config:
        config['checkpoint_output'] = str(args.output.with_suffix('.checkpoint.json'))
        config['plan_output'] = str(args.output.with_suffix('.plans'))
        args.output.parent.mkdir(parents=True, exist_ok=True)
    selected = None
    if args.retry_report:
        previous = json.loads(args.retry_report.read_text(encoding='utf-8'))
        selected = {(r['arena'], r['donor']) for r in previous['pairs'] if r['status'] != 'passed'}
    report = audit(args.bundle, config, selected, args.preflight)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: report[k] for k in ('pair_count', 'registered_count', 'summary')}))
