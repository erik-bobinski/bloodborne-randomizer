"""Private integration smoke: build from player files with legacy inputs blocked."""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('game', 'writer', 'plans', 'output'):
        parser.add_argument('--' + name, required=True, type=Path)
    parser.add_argument('--routes', required=True, nargs='+', type=Path)
    parser.add_argument('--pool', default='good')
    parser.add_argument('--seed', default='player-boss-remediation-smoke')
    parser.add_argument('--events', type=Path)
    parser.add_argument('--characters', type=Path)
    parser.add_argument('--ordinary-plan', type=Path)
    args = parser.parse_args()
    from tools.build_boss_encounters import main as build
    from tools.bb_enemizer.native_events import NativeEventCatalog
    command = ['--writer', str(args.writer.resolve()), '--dotnet', shutil.which('dotnet'),
               '--gameparam', str(args.game / 'param/gameparam/gameparam.parambnd.dcx'),
               '--paramdef', str(args.game / 'paramdef/paramdef.paramdefbnd.dcx'),
               '--maps', str(args.game / 'map/MapStudio'), '--scripts', str(args.game / 'script'),
               '--events', str(args.events or args.game / 'event'), '--sfx', str(args.game / 'sfx'),
               '--characters', str(args.characters or args.game / 'chr'), '--pool', args.pool, '--seed', args.seed,
               '--native-routes', *map(str, args.routes), '--native-plans', str(args.plans),
               '--output', str(args.output), '--bundle', str(ROOT / 'private-inputs-unavailable/inputs.db'),
               '--apply', '--release-boss-policy']
    if args.ordinary_plan:
        command.extend(['--ordinary-plan', str(args.ordinary_plan)])
    with patch('sqlite3.connect', side_effect=AssertionError('research database access is forbidden')), \
         patch.object(NativeEventCatalog, '__init__', side_effect=AssertionError('legacy script catalog access is forbidden')):
        return build(command)


if __name__ == '__main__':
    raise SystemExit(main())
