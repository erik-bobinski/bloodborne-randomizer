#!/usr/bin/env python3
"""Prove the slim boss container plans exactly what the research bundle plans.

For each catalogued boss route this runs ``tools.build_boss_encounters`` up to
its effect preflight, with every native step stubbed, and hashes the per-route
plans it would hand to the native writer. Run once against the bundle and once
with reads redirected to ``research/enemizer/standalone_boss_inputs.sqlite``;
the two must agree route for route. Native pins are replaced by fixed stand-ins
in both modes, so this covers the Python planning inputs only: the player's
own event, map and effect binaries are still checked natively at build time.

    python -m tools.check_standalone_boss_inputs            # every route, both modes
    python -m tools.check_standalone_boss_inputs --sample   # the CI sample

Each mode runs in its own interpreter so no cached bundle read can leak from
one mode into the other.
"""
from __future__ import annotations

import argparse
import functools
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Sequence
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# One route per adapter family (main-game reciprocal, final arenas, Maria,
# Gascoigne, Orphan, Ludwig/Laurence, multi-actor donors, Chalice donors).
SAMPLE_ROUTES = (
    ("cleric-beast", "blood-starved-beast"),
    ("blood-starved-beast", "darkbeast-paarl"),
    ("gehrman", "moon-presence"),
    ("lady-maria", "cleric-beast"),
    ("cleric-beast", "father-gascoigne"),
    ("orphan-of-kos", "shadows-of-yharnam"),
    ("ludwig", "cleric-beast"),
    ("laurence", "living-failures"),
    ("rom", "ebrietas"),
    ("the-one-reborn", "witch-of-hemwick"),
    ("lady-maria", "pthumerian-descendant"),
    ("cleric-beast", "watchdog-of-the-old-lords"),
)


class _Stop(Exception):
    pass


class _Assignment:
    def __init__(self, mapping: dict[str, str]) -> None:
        self.arena_to_donor = mapping

    def as_dict(self) -> dict:
        return {}


def _plan_hashes(slim: bool, routes: Sequence[tuple[str, str]] | None) -> dict[str, str]:
    import tools.bb_inputs as inputs

    if slim:
        from tools.build_standalone_enemy_data import BOSS_INPUTS_OUTPUT as BOSS_INPUTS

        inputs.redirect_default_bundle(BOSS_INPUTS)
    # Cache decompressed reads for speed; the cached functions still honour
    # the redirect, and each mode runs in a fresh interpreter.
    read_prefix = inputs.read_prefix
    cached_prefix = functools.lru_cache(None)(
        lambda bundle, prefix: tuple(read_prefix(bundle, prefix).items()))
    inputs.read_blob = functools.lru_cache(None)(inputs.read_blob)
    inputs.read_prefix = lambda bundle, prefix: dict(cached_prefix(bundle, prefix))

    import tools.build_boss_encounters as builder
    from tools.bb_enemizer import inventory
    from tools.bb_enemizer.native_events import NativeEventCatalog

    catalog = NativeEventCatalog()
    texts = {name: "\n\n".join(next(iter(bodies.values())) for bodies in events.values()) + "\n"
             for name, events in catalog.data["sources"].items()}
    load = inventory.load_slots

    @functools.lru_cache(None)
    def cached_slots(digest: str, path: str, fixed: bool):
        return tuple(load(path, fixed_maps_only=fixed))

    def load_slots(path, fixed_maps_only=True):
        digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
        return list(cached_slots(digest, str(path), fixed_maps_only))

    selected = [tuple(row) for row in catalog.data["coverage"]] if routes is None else list(routes)
    results: dict[str, str] = {}
    for arena, donor in selected:
        captured: dict[str, str] = {}

        def preflight(args, scratch, pairs, plans):
            captured["plans"] = json.dumps(plans, sort_keys=True, default=str)
            raise _Stop()

        with tempfile.TemporaryDirectory() as raw:
            empty = Path(raw)
            args = argparse.Namespace(
                pool="good", arena=None, donor=None, seed="7", events=empty, maps=empty,
                scripts=empty, gameparam=empty, paramdef=empty, bundle=inputs.DEFAULT_BUNDLE,
                writer=Path("writer"), dotnet=None, sfx=None, characters=None,
                ordinary_plan=None, event_overrides=None, no_scaling=False,
                output=empty / "out")
            patches = [
                mock.patch.object(builder, "assign_good_bosses",
                                  lambda *a, _m={arena: donor}, **k: _Assignment(_m)),
                mock.patch.object(builder, "validate_original_source", lambda *a, **k: None),
                mock.patch.object(builder, "check_output", lambda *a, **k: None),
                mock.patch.object(builder.shutil, "copyfile", lambda *a, **k: None),
                mock.patch("tools.bb_enemizer.native_events.read_native_sources",
                           lambda *a: (dict(texts), {})),
                mock.patch.object(builder, "pin_actor_requirements", lambda a, r: r),
                mock.patch.object(builder, "pin_region_requirements", lambda a, r: r),
                mock.patch.object(builder, "pin_object_requirements", lambda a, r: r),
                mock.patch.object(builder, "verify_sfx_requirements", lambda *a: None),
                mock.patch.object(builder, "verify_retained_helpers", lambda *a: None),
                mock.patch.object(builder, "preflight_boss_effects", preflight),
                mock.patch.object(builder, "gascoigne_actor_pins", lambda a, s: ({}, [])),
                mock.patch.object(builder, "orphan_actor_pins", lambda a: {}),
                mock.patch.object(builder, "maria_external_reference", lambda *a: {}),
                mock.patch.object(builder, "load_slots", load_slots),
            ]
            for patch in patches:
                patch.start()
            try:
                builder._build_once(args)
                status = "no-preflight"
            except _Stop:
                status = hashlib.sha256(captured["plans"].encode("utf-8")).hexdigest()
            except Exception as error:  # noqa: BLE001 - recorded and compared per route
                status = f"error: {type(error).__name__}: {error}"[:300]
            finally:
                for patch in patches:
                    patch.stop()
        results[f"{arena}<-{donor}"] = status
    return results


def run_mode(slim: bool, routes: Sequence[tuple[str, str]] | None) -> dict[str, str]:
    """Plan hashes for one mode, computed in a fresh interpreter."""
    command = [sys.executable, "-m", "tools.check_standalone_boss_inputs", "--mode",
               "slim" if slim else "bundle"]
    if routes is not None:
        for arena, donor in routes:
            command.extend(["--route", f"{arena}<-{donor}"])
    completed = subprocess.run(command, cwd=ROOT, check=True, capture_output=True, text=True)
    return json.loads(completed.stdout)


def compare(routes: Sequence[tuple[str, str]] | None) -> tuple[dict[str, str], dict[str, str]]:
    return run_mode(False, routes), run_mode(True, routes)


def _parse_route(raw: str) -> tuple[str, str]:
    arena, separator, donor = raw.partition("<-")
    if not separator or not arena or not donor:
        raise argparse.ArgumentTypeError(f"route must be ARENA<-DONOR: {raw}")
    return arena, donor


def player_plan_hashes(routes):
    """Exercise packaged plan instantiation without reading original game data.

    Real event reconstruction and native output verification require a player's
    installation and are covered by check_player_boss_build, not this smoke.
    """
    from tools.standalone_boss_builder import NATIVE_PLANS, NATIVE_ROUTES
    from tools.bb_enemizer.player_boss_inputs import with_seed
    data = json.loads(NATIVE_PLANS.read_text(encoding='utf-8'))
    if data.get('format') != 'bb-native-plan-templates-v1':
        raise ValueError('unsupported native plan resource')
    layers = [json.loads(path.read_text(encoding='utf-8')) for path in NATIVE_ROUTES]
    selected = [tuple(key.split('/')) for key in data['plans']] if routes is None else routes
    result = {}
    for arena, donor in selected:
        key = arena + '/' + donor
        plan = with_seed(data['plans'][key], '7')
        if plan.get('seed') != '7' or not plan.get('swaps'):
            raise ValueError('native plan resource did not instantiate')
        for layer in layers:
            record = layer['routes'][key]
            if not all(event in layer['events'] for event in record['events']):
                raise ValueError('route has a missing native event patch')
        result[arena + '<-' + donor] = hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()
    return result


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mode", choices=("bundle", "slim", "player"),
                        help="print one mode's plan hashes as JSON (internal)")
    parser.add_argument("--route", action="append", type=_parse_route, default=[])
    parser.add_argument("--sample", action="store_true", help="only the CI sample routes")
    args = parser.parse_args(argv)
    routes = args.route or (list(SAMPLE_ROUTES) if args.sample else None)
    if args.mode == 'player':
        print(json.dumps(player_plan_hashes(routes), sort_keys=True))
        return 0
    if args.mode is not None:
        print(json.dumps(_plan_hashes(args.mode == "slim", routes), sort_keys=True))
        return 0
    bundle, slim = compare(routes)
    planned = [route for route, value in bundle.items() if len(value) == 64]
    differing = sorted(route for route in bundle if bundle[route] != slim.get(route))
    print(f"routes={len(bundle)} planned={len(planned)} differing={len(differing)}")
    for route in differing:
        print(f"  {route}: bundle={bundle[route][:80]} slim={slim.get(route, '')[:80]}")
    return 1 if differing or len(planned) != len(bundle) else 0


if __name__ == "__main__":
    raise SystemExit(main())
