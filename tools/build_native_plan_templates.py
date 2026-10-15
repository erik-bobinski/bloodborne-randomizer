"""Export authored boss placement plans without runtime source-script reads."""
from __future__ import annotations
import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.build_boss_encounters import (
    ARENAS, PACKAGES, build_materializations, build_pair_plan, reusable_recipes, chalice_recipes,
)
from tools.bb_enemizer.inventory import load_slots
from tools.bb_enemizer.scaling import load_params
from tools.bb_enemizer.native_flags import NativeFlagRelocation, Unit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('game', 'writer', 'inventory', 'deltas', 'output'):
        parser.add_argument('--' + name, required=True, type=Path)
    parser.add_argument('--bundle', type=Path, default=ROOT / 'research/bb_inputs.db')
    parser.add_argument('--route', action='append',
                        help='export only this arena/donor route; repeat for focused development checks')
    options = parser.parse_args()
    if options.output.exists():
        raise ValueError('choose a fresh plan export output')
    base = options.game.resolve()
    args = argparse.Namespace(
        writer=options.writer.resolve(), dotnet=Path(shutil.which('dotnet')),
        gameparam=base / 'param/gameparam/gameparam.parambnd.dcx',
        paramdef=base / 'paramdef/paramdef.paramdefbnd.dcx', maps=base / 'map/MapStudio',
        scripts=base / 'script', events=base / 'event', sfx=base / 'sfx', characters=base / 'chr',
        seed='bb-native-plan-template-v1',
    )
    slots = load_slots(options.inventory, fixed_maps_only=False)
    npcs, effects = load_params(options.bundle)
    recipes = reusable_recipes()
    recipes.update(chalice_recipes())
    deltas = json.loads(options.deltas.read_text())
    selected = set(options.route or ())
    if selected - deltas['routes'].keys():
        raise ValueError('unknown requested placement routes: ' + ', '.join(sorted(selected - deltas['routes'].keys())))
    plans = {}
    for index, (route, metadata) in enumerate(deltas['routes'].items(), 1):
        if selected and route not in selected:
            continue
        if metadata.get('kind', 'boss') != 'boss':
            continue
        arena_key, donor_key = route.split('/')
        arena, donor = ARENAS[arena_key], PACKAGES[donor_key]
        placement = build_materializations(args, [(arena, donor)], recipes, slots)
        record = metadata['relocation']
        relocation = None if record is None else NativeFlagRelocation(
            record['arena'], [Unit(**unit) for unit in record['units']],
            {int(k): v for k, v in record['mapping'].items()})
        plan = build_pair_plan(args, arena, donor, recipes, slots, npcs, effects, placement, relocation)
        # The canonical plan is a mod specification: no original event source,
        # encoded bytecode, or native asset bodies may enter this export.
        text = json.dumps(plan, ensure_ascii=True)
        if any(marker in text for marker in ('$Event(', 'function()', 'arg_data', str(base).replace('\\', '\\\\'))):
            raise ValueError('plan contains original source, bytecode, or private path')
        plans[route] = plan
        if index % 25 == 0:
            print(f'exported {index} placement plans', flush=True)
    options.output.parent.mkdir(parents=True, exist_ok=True)
    options.output.write_text(json.dumps({'format': 'bb-native-plan-templates-v1',
                                        'plans': plans}, sort_keys=True, separators=(',', ':')) + '\n')
    print(json.dumps({'plans': len(plans), 'bytes': options.output.stat().st_size}))


if __name__ == '__main__':
    main()
