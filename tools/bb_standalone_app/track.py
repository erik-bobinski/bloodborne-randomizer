"""``BloodborneRandomizer.exe track``: open the standalone tracker for a seed.

docs/SPEC-in-game-tracker.md, section 6. The tracker is ``tools/bb-tracker.exe``,
a separate program from the clients repo that reads the running game's event
flags and draws a window; it has no network code. This command only finds the
seed's plan and starts the tracker with the right paths. BBLauncher still
launches the game.

Revealed hints live under the app's own data folder, keyed by the plan's
hash: a plan sits inside a verified build or an exported BBLauncher package,
and neither may gain files after verification.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
from pathlib import Path
from typing import Callable, Sequence

from .settings import AppDirs, default_app_dirs

PLAN_NAME = "standalone-item-plan.json"
TRACKER_NAME = "bb-tracker.exe"
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200


class TrackError(ValueError):
    """A reason the tracker cannot start, worded for the player."""


def default_shad_log(environ: dict[str, str] | None = None) -> Path:
    env = os.environ if environ is None else environ
    base = env.get("APPDATA")
    root = Path(base) if base else Path.home() / "AppData" / "Roaming"
    return root / "shadPS4" / "log" / "shad_log.txt"


def find_plan(source: Path | None, dirs: AppDirs) -> Path:
    """The plan for ``source`` (a plan file, a build folder or an exported
    package folder), or the newest build's plan when no source is given."""
    if source is not None:
        source = source.expanduser()
        plan = source / PLAN_NAME if source.is_dir() else source
        if not plan.is_file():
            raise TrackError(f"no {PLAN_NAME} at {source}")
        return plan.resolve()
    candidates = sorted(
        (path for path in dirs.overlays.glob(f"*/{PLAN_NAME}") if path.is_file()),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    if not candidates:
        raise TrackError(
            "no randomized seed found; press Randomize first, or pass --plan "
            "with a build folder, an exported package folder or a plan file"
        )
    return candidates[0].resolve()


def tracker_arguments(
    plan: Path, package_root: Path, dirs: AppDirs, *,
    shad_log: Path, dock: bool,
) -> list[str]:
    tracker = package_root / "tools" / TRACKER_NAME
    if not tracker.is_file():
        raise TrackError(f"this package does not include the tracker ({tracker})")
    raw = plan.read_bytes()
    try:
        document = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise TrackError(f"{plan} is not a standalone plan: {exc}") from exc
    if not isinstance(document, dict) or "tracker_logic" not in document:
        raise TrackError(
            "this seed was randomized before the tracker existed; randomize it "
            "again with this release to track it"
        )
    key = hashlib.sha256(raw).hexdigest()[:16]
    tracker_dir = dirs.root / "tracker"
    arguments = [
        str(tracker),
        "--plan", str(plan),
        "--shad-log", str(shad_log),
        "--hints", str(tracker_dir / f"{key}.hints.json"),
        "--window-state", str(tracker_dir / "tracker-window.json"),
        "--log-file", str(dirs.logs / f"tracker-{key}.log"),
    ]
    if dock:
        arguments.append("--dock-tracker")
    return arguments


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="BloodborneRandomizer track",
        description="Open the read-only tracker for a standalone seed.",
    )
    parser.add_argument(
        "--plan", type=Path,
        help="a plan file, build folder or exported package folder "
             "(default: the newest seed this app randomized)",
    )
    parser.add_argument(
        "--shad-log", type=Path,
        help="shadPS4's log (default: %%APPDATA%%\\shadPS4\\log\\shad_log.txt)",
    )
    parser.add_argument(
        "--dock", action="store_true",
        help="dock the tracker over the game window (F6 cycles it, Ctrl+Shift+F10 undocks)",
    )
    return parser


def main(
    argv: Sequence[str], *, package_root: Path,
    dirs: AppDirs | None = None,
    popen: Callable[..., object] | None = None,
) -> int:
    args = _parser().parse_args(list(argv))
    dirs = dirs or default_app_dirs()
    try:
        plan = find_plan(args.plan, dirs)
        arguments = tracker_arguments(
            plan, package_root, dirs,
            shad_log=(args.shad_log or default_shad_log()).expanduser(),
            dock=args.dock,
        )
    except (OSError, TrackError) as exc:
        print(f"Cannot start the tracker: {exc}")
        return 2
    (dirs.root / "tracker").mkdir(parents=True, exist_ok=True)
    dirs.logs.mkdir(parents=True, exist_ok=True)
    flags = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    (popen or subprocess.Popen)(arguments, cwd=str(package_root), close_fds=True,
          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
          stderr=subprocess.DEVNULL, creationflags=flags)
    print(f"Tracker started for {plan}")
    return 0
