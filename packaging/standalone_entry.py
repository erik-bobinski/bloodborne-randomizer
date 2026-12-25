"""Entry point for the self-contained standalone randomizer package.

The package ships two executables over one shared onedir runtime:
``BloodborneRandomizer.exe`` (console subsystem: the scriptable CLI) and
``BloodborneRandomizerGUI.exe`` (windowed subsystem: the desktop app).  Both
are frozen from this file.  With no arguments the console executable hands off
to its windowed twin and exits, so a double-click shows only the window, while
``build``/``export``/``verify``/``--help`` keep their console behaviour.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path
from typing import Sequence

GUI_EXECUTABLE = "BloodborneRandomizerGUI.exe"
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200


def application_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def _windowed_twin(package_root: Path) -> Path | None:
    """The sibling GUI executable, when this process is not already it."""
    if not getattr(sys, "frozen", False) or os.name != "nt":
        return None
    twin = package_root / GUI_EXECUTABLE
    if Path(sys.executable).name.casefold() == GUI_EXECUTABLE.casefold():
        return None
    return twin if twin.is_file() else None


def launch_gui(package_root: Path, *, popen=subprocess.Popen) -> int:
    twin = _windowed_twin(package_root)
    if twin is not None:
        popen([str(twin)], cwd=str(package_root), close_fds=True,
              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
              stderr=subprocess.DEVNULL,
              creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP)
        return 0
    from tools.bb_standalone_app.gui import run_gui

    return run_gui(package_root=package_root)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="BloodborneRandomizer build",
        description="Build a verified local standalone Bloodborne randomizer overlay.",
    )
    parser.add_argument(
        "--game-root",
        type=Path,
        required=True,
        help="the Bloodborne game folder (CUSA03173 or CUSA00900), its dvdroot_ps4, "
             "or a folder containing one of them; a separate 1.09 update folder beside "
             "it (<game>-UPDATE or -patch) is read over the base game, as in the "
             "desktop app",
    )
    parser.add_argument("--seed", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--runtime", choices=("shadps4", "bbport", "bbhost"), default="shadps4",
                        help="target runtime for this package (default: shadps4)")
    parser.add_argument("--randomize-items", dest="randomize_items", action="store_true", default=True,
                        help="randomize item awards (default)")
    parser.add_argument("--no-randomize-items", dest="randomize_items", action="store_false",
                        help="leave item awards unchanged")
    parser.add_argument("--include-dlc", action="store_true")
    parser.add_argument(
        "--goal",
        choices=("submit_to_gehrman", "refuse_gehrman", "moon_presence"),
        default="moon_presence",
    )
    parser.add_argument(
        "--randomize-enemies", action="store_true",
        help="randomize ordinary enemies",
    )
    parser.add_argument("--randomize-bosses", action="store_true",
                        help="shuffle bosses through the reviewed native encounter builder")
    parser.add_argument(
        "--boss-pool", choices=("vanilla", "reviewed", "good", "custom"),
        help="vanilla (default; 'reviewed' is the old name): the main game's bosses, "
             "each once; 'custom': the bosses named by --bosses (experimental); "
             "'good': custom with the Good preset. Requires --randomize-bosses",
    )
    parser.add_argument(
        "--bosses",
        help="custom pool: comma-separated boss names (for example "
             "father-gascoigne,lady-maria) and/or presets (preset:main, preset:good, "
             "preset:chalice, preset:all). With fewer bosses than arenas, bosses repeat. "
             "Chalice Dungeon bosses support CUSA03173 and CUSA00900 1.09",
    )
    parser.add_argument(
        "--no-winter-lanterns", action="store_true",
        help="replace every Winter Lantern with another enemy (requires enemies)",
    )
    parser.add_argument("--enemy-rng-version", choices=("legacy-v1", "slot-v2"),
                        default="slot-v2", help="ordinary enemy algorithm (default: slot-v2)")
    parser.add_argument("--rules", type=Path,
                        help="JSON file of shop, quest and enemy rules (default: built-in rules; "
                             "see the rules command)")
    parser.add_argument("--no-enhancements", action="store_true",
                        help="build exactly as Peliarch's original: vanilla shops and quest "
                             "gifts, and no added enemy effects")
    parser.add_argument("--maps", type=Path, help="development override for MapStudio")
    parser.add_argument(
        "--enemy-scripts", type=Path, help="development override for enemy AI scripts"
    )
    parser.add_argument("--boss-events", type=Path,
                        help="development override for the original event directory")
    parser.add_argument("--boss-sfx", type=Path,
                        help="development override for the original sfx directory")
    parser.add_argument("--boss-characters", type=Path,
                        help="development override for the original chr directory")
    parser.add_argument(
        "--item-writer", type=Path, help="development override for the item writer"
    )
    parser.add_argument(
        "--enemy-writer", type=Path, help="development override for the enemy writer"
    )
    parser.add_argument(
        "--dotnet", type=Path, help="development host for DLL writer overrides"
    )
    return parser


# Development overrides for original source inputs, by the desktop app's
# input names; an override replaces the file or folder read from --game-root.
SOURCE_OVERRIDES = (
    ("maps", "maps"), ("enemy_scripts", "scripts"), ("boss_events", "events"), ("boss_sfx", "sfx"), ("boss_characters", "characters"),
)


def _resolved(path: Path | None) -> Path | None:
    return None if path is None else path.expanduser().resolve()


def refuse_invalid_options(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    """Refuse option combinations the builder would refuse, before any copying."""
    if not (args.randomize_items or args.randomize_enemies or args.randomize_bosses):
        parser.error("select at least one randomization category")
    if args.no_winter_lanterns and not args.randomize_enemies:
        parser.error("--no-winter-lanterns requires --randomize-enemies")
    if args.no_winter_lanterns and args.no_enhancements and not args.randomize_bosses:
        parser.error("--no-winter-lanterns with --no-enhancements requires --randomize-bosses")
    if args.boss_pool is not None and not args.randomize_bosses:
        parser.error(f"--boss-pool {args.boss_pool} requires --randomize-bosses")
    if args.bosses is not None and args.boss_pool != "custom":
        parser.error("--bosses requires --boss-pool custom")
    if args.boss_pool == "custom" and not args.bosses:
        parser.error("--boss-pool custom requires --bosses")
    if args.no_enhancements and args.rules is not None:
        parser.error("--rules and --no-enhancements cannot be combined")


def build_request(args: argparse.Namespace):
    """The desktop app's request for these command-line options."""
    from dataclasses import replace

    from tools.bb_enhancements.rules import Rules, load_rules
    from tools.bb_standalone_app.pipeline import RandomizerRequest

    rules = None if args.no_enhancements else load_rules(args.rules) if args.rules else Rules()
    if rules is not None and args.no_winter_lanterns:
        rules = replace(rules, no_winter_lanterns=True)
    return RandomizerRequest(
        rules=rules,
        game_folder=str(args.game_root), mods_folder="", seed=args.seed,
        runtime=args.runtime,
        include_dlc=args.include_dlc, goal=args.goal,
        randomize_items=args.randomize_items,
        randomize_enemies=args.randomize_enemies,
        boss_pool={None: "reviewed", "vanilla": "reviewed"}.get(args.boss_pool, args.boss_pool),
        boss_selection=tuple((args.bosses or "").split(",")) if args.boss_pool == "custom" else (),
        randomize_bosses=args.randomize_bosses,
        no_winter_lanterns=args.randomize_enemies and (
            args.no_winter_lanterns if rules is None else rules.no_winter_lanterns),
        enemy_rng_version=args.enemy_rng_version,
    )


def run_build(args: argparse.Namespace, package_root: Path) -> int:
    """Resolve, stage and build exactly as the desktop app does, then report.

    The game folder is resolved (update over base) and the originals are
    staged by the desktop app's own code, so both front ends hand the builder
    the same inputs.  Staged copies live beside the output and are removed.
    """
    import shutil
    import uuid
    from dataclasses import replace

    from tools import build_standalone_randomizer as builder
    from tools.bb_standalone_app.install import require_separate
    from tools.bb_standalone_app.pipeline import (
        build_config, prepare_inputs, stage_sources, subprocess_runner,
    )

    request = build_request(args)
    overrides = {name: _resolved(getattr(args, option)) for option, name in SOURCE_OVERRIDES
                 if getattr(args, option) is not None}
    prepared = prepare_inputs(
        request, package_root=package_root, supplied=tuple(overrides),
        item_writer=_resolved(args.item_writer), enemy_writer=_resolved(args.enemy_writer))
    output = args.output.expanduser().resolve()
    require_separate(output, [("The game folder", root)
                              for root in prepared.folders.protected_roots()])
    if output.exists() or output.is_symlink():
        raise ValueError(f"refusing to overwrite existing output: {output}")
    folders = prepared.folders
    print(f"Game folder: {folders.base}")
    print(f"Update folder: {folders.patch or '(none; merged 1.09 install)'}")
    output.parent.mkdir(parents=True, exist_ok=True)
    staging = output.parent / f".bb-standalone-inputs-{uuid.uuid4().hex}"
    try:
        sources = stage_sources(request, prepared.inputs, staging, print, supplied=overrides)
        config = build_config(request, prepared, output=output, **sources)
        config = replace(config, dotnet=_resolved(args.dotnet))
        receipt = builder.build(config, runner=subprocess_runner(print))
        # What the desktop app requires before it installs a seed.
        from tools.export_standalone_mod import validate_overlay

        validate_overlay(output)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    print(f"Verified standalone overlay built: {config.output}")
    print(f"Seed: {config.seed}; verified files: {len(receipt['files'])}")
    print(f"Build receipt: {config.output / 'standalone-build-receipt.json'}")
    return 0


def run_inspect(arguments: Sequence[str], package_root: Path) -> int:
    """Print a shareable JSON compatibility report; never writes or builds.

    Inspection accepts CUSA03173 and CUSA00900 at 01.09. It reports identity,
    source hashes, the matching compatibility profile and a native
    item-contract comparison.
    """
    import json

    from tools.bb_standalone import StandaloneOptions
    from tools.bb_standalone.inspection import inspect_with_native
    from tools.build_standalone_randomizer import EnemyOptions

    parser = argparse.ArgumentParser(prog="BloodborneRandomizer inspect")
    parser.add_argument("--game-root", type=Path, required=True,
                        help="the game directory, its dvdroot_ps4, or a parent containing one game")
    parser.add_argument("--include-dlc", action="store_true")
    parser.add_argument("--no-dlc-gear", action="store_true",
                        help="exclude DLC weapons from the requested item options")
    parser.add_argument("--randomize-enemies", action="store_true")
    parser.add_argument("--expanded-coverage", action="store_true")
    parser.add_argument("--item-writer", type=Path,
                        help="development override for the read-only native inspector")
    parser.add_argument("--dotnet", type=Path)
    args = parser.parse_args(arguments)
    report = inspect_with_native(
        args.game_root,
        item_options=StandaloneOptions(include_dlc=args.include_dlc,
                                       include_dlc_gear=not args.no_dlc_gear),
        enemy_options=EnemyOptions(enabled=args.randomize_enemies,
                                   expanded_coverage=args.expanded_coverage),
        writer=args.item_writer or package_root / "tools" / "BBStandaloneItemWriter.exe",
        dotnet=args.dotnet)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


def _print_help() -> None:
    print(
        "BloodborneRandomizer commands:\n"
        "  inspect Read installation identity and compatibility without writes.\n"
        "  build   Generate a verified standalone item/enemy/boss overlay.\n"
        "  export  Export an overlay as a BBLauncher/BBPort directory or ZIP.\n"
        "  verify  Verify an exported directory or ZIP and its receipt.\n"
        "  track   Open the read-only tracker for a randomized seed.\n"
        "  rules   Print the default rules as JSON, to edit and pass to build --rules.\n"
        "  gui    Open the desktop app (also the default with no command).\n\n"
        "Run BloodborneRandomizer <command> --help for command options."
    )


def main(
    argv: Sequence[str] | None = None, *, package_root: Path | None = None
) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments[:1] == ["--internal-gui-native-regression"]:
        from tools.packaged_native_probe import main as native_probe_main
        return native_probe_main(arguments[1:], package_root or application_root())
    if arguments[:1] == ["--internal-enemy-planner"]:
        from tools.bb_enemizer.cli import main as planner_main

        return planner_main(arguments[1:])
    if arguments[:1] == ["--internal-boss-builder"]:
        from tools.standalone_boss_builder import main as boss_main

        return boss_main(arguments[1:])
    if arguments[:1] == ["--internal-boss-plan-check"]:
        # Release smoke: instantiate packaged plans without original game data.
        from tools.check_standalone_boss_inputs import main as plan_check_main

        return plan_check_main(arguments[1:])
    if arguments[:1] == ["--version"]:
        from tools.bb_standalone_app.version import product_version

        print(f"Bloodborne Standalone Randomizer {product_version()}")
        return 0
    if not arguments or arguments[0] == "gui":
        return launch_gui(package_root or application_root())
    if arguments[0] in ("-h", "--help"):
        _print_help()
        return 0
    if arguments[0] in ("describe", "check", "run", "seeds", "use", "remove"):
        from tools.bb_standalone_app.bridge import main as bridge_main

        return bridge_main(arguments, package_root or application_root())
    if arguments[0] == "rules":
        from tools.bb_enhancements.rules import Rules, dump_rules

        print(dump_rules(Rules()), end="")
        return 0
    if arguments[0] == "track":
        from tools.bb_standalone_app.track import main as track_main

        return track_main(arguments[1:], package_root=package_root or application_root())
    if arguments[0] == "inspect":
        return run_inspect(arguments[1:], package_root or application_root())
    if arguments[0] in ("export", "verify"):
        from tools.export_standalone_mod import main as export_main

        return export_main(arguments)
    if arguments[0] != "build":
        print(f"Unknown command: {arguments[0]}", file=sys.stderr)
        _print_help()
        return 2

    parser = _build_parser()
    parsed = parser.parse_args(arguments[1:])
    refuse_invalid_options(parser, parsed)
    return run_build(parsed, package_root or application_root())


def entrypoint(argv: Sequence[str] | None = None) -> int:
    # A windowed executable has no standard streams unless a parent supplied
    # them; keep stray prints (help, planner progress) from raising.
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
    try:
        return main(argv)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(entrypoint())
