"""Packaged AP boss builder: installed game inputs plus reviewed mod patches."""
from __future__ import annotations
from pathlib import Path
import sys

DATA = Path(__file__).resolve().parent / 'bb_enemizer'
NATIVE_ROUTES = (DATA / 'native_routes_base.json', DATA / 'native_routes_update.json')
NATIVE_PLANS = DATA / 'native_plan_templates.json'


def main(argv=None):
    arguments = list(sys.argv[1:] if argv is None else argv)
    for flag in ('--bundle', '--darkscript', '--native-routes', '--native-plans'):
        if any(argument == flag or argument.startswith(flag + '=') for argument in arguments):
            raise SystemExit(f'packaged boss builder does not accept {flag}')
    from tools.build_boss_encounters import main as build
    return build([*arguments, '--native-routes', *map(str, NATIVE_ROUTES),
                  '--native-plans', str(NATIVE_PLANS)])


if __name__ == '__main__':
    main()
