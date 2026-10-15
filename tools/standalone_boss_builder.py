#!/usr/bin/env python3
"""Run the reviewed boss encounter builder from the standalone package.

Original events, map actors and scaling parameters are read from the player's
installation. Bundled reference patches describe the edits; no research or
slim event database is required. AP-only overrides and development input
overrides are refused, and the pool must be ``reviewed``, ``good`` or
``custom`` (with ``--bosses``).
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DATA = ROOT / "tools" / "bb_enemizer"
NATIVE_ROUTES = (DATA / 'native_routes_base.json', DATA / 'native_routes_update.json')
NATIVE_PLANS = DATA / 'native_plan_templates.json'
POOLS = ("reviewed", "good", "custom")
_REFUSED = ("--bundle", "--event-overrides", "--darkscript", "--arena", "--donor",
            "--native-routes", "--native-plans")


def _option_value(arguments: Sequence[str], name: str) -> str | None:
    for index, argument in enumerate(arguments):
        if argument == name and index + 1 < len(arguments):
            return arguments[index + 1]
        if argument.startswith(name + "="):
            return argument.split("=", 1)[1]
    return None


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    for refused in _REFUSED:
        if any(argument == refused or argument.startswith(refused + "=")
               for argument in arguments):
            raise SystemExit(f"standalone boss builder does not accept {refused}")
    if _option_value(arguments, "--pool") not in POOLS:
        raise SystemExit("standalone boss builder requires --pool reviewed, good or custom")
    from tools.build_boss_encounters import main as boss_main

    return boss_main([*arguments, "--release-boss-policy", "--native-routes", *map(str, NATIVE_ROUTES),
                      "--native-plans", str(NATIVE_PLANS)])


if __name__ == "__main__":
    raise SystemExit(main())
