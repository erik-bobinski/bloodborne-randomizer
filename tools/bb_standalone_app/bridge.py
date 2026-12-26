"""Machine-readable commands for a separate front end.

``describe`` lists the choices, ``check`` tests the folders, and ``seeds``, ``use`` and ``remove``
manage the seeds already made for BBPort.

``run`` writes one JSON event per line: any number of ``log`` events, then exactly one
``done``, ``failed`` or ``cancelled``. Writing ``cancel`` to its input, or closing it,
stops the run and removes what it had written.
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import threading
from pathlib import Path
from typing import Any, Mapping, Sequence

from tools.bb_enhancements.rules import Rules

from .library import Library, require_closed
from .pipeline import (
    GOAL_LABELS, BOSS_LABELS, CancelToken, RandomizerPipeline, RandomizerRequest, RunCancelled,
    SetupError, describe_mods_folder, explain_failure, new_run_log, prepare_inputs,
)
from .settings import AppDirs, default_app_dirs
from .version import product_version

ROOT = Path(__file__).resolve().parents[2]
PROTOCOL = 2
TEXT = ("game_folder", "mods_folder", "seed", "runtime", "goal", "boss_pool")
SWITCHES = ("include_dlc", "randomize_items", "randomize_enemies", "randomize_bosses")
# The bosses whose arenas are in The Old Hunters.
DLC_BOSSES = frozenset({"lady-maria", "laurence", "living-failures", "ludwig", "orphan-of-kos"})


def parse_request(value: Mapping[str, Any]) -> RandomizerRequest:
    unknown = set(value) - set(TEXT) - set(SWITCHES) - {"boss_selection", "rules"}
    if unknown:
        raise SetupError("Unknown settings: " + ", ".join(sorted(unknown)))
    for names, kind in ((TEXT, str), (SWITCHES, bool)):
        for name in names:
            if name in value and not isinstance(value[name], kind):
                raise SetupError(f"Setting {name} must be {kind.__name__}.")
    data = {name: value[name] for name in (*TEXT, *SWITCHES) if name in value}
    try:
        rules = Rules.from_mapping(value.get("rules", {}))
    except (TypeError, ValueError) as error:
        raise SetupError(f"Rules: {error}.") from error
    for name, default in (("seed", "check"), ("game_folder", ""), ("mods_folder", "")):
        data.setdefault(name, default)
    data["no_winter_lanterns"] = rules.no_winter_lanterns and data.get("randomize_enemies", False)
    return RandomizerRequest(**data, rules=rules,
                             boss_selection=tuple(value.get("boss_selection", ())))


def describe() -> dict[str, Any]:
    from tools.bb_enemizer.boss_selection import CHALICE_FAMILIES, PRESETS, SELECTABLE_FAMILIES

    # Names, and which of a model's parts to show when the app draws its picture.
    roster = json.loads((ROOT / "tools/bb_enhancements/roster.json").read_text(encoding="utf-8"))

    def picture(row: Mapping[str, Any]) -> dict[str, Any]:
        return {"model": row["model"], "parts": row["parts"]}

    def group(family: str) -> str:
        return ("chalice" if family in CHALICE_FAMILIES
                else "dlc" if family in DLC_BOSSES else "main")
    return {
        "protocol": PROTOCOL, "version": product_version(), "rules": Rules().record(),
        "goals": [{"id": key, "name": re.sub(r" \(.*", "", label)}
                  for key, label in GOAL_LABELS.items()],
        "enemies": sorted(({"id": model, "name": row["name"],
                            "picture": picture({"model": model, **row})}
                           for model, row in roster["enemies"].items()),
                          key=lambda row: row["name"]),
        "bosses": sorted(({"id": family, "name": BOSS_LABELS[family], "group": group(family),
                           "picture": picture(roster["bosses"][family])}
                          for family in SELECTABLE_FAMILIES), key=lambda row: row["name"]),
        "boss_presets": {name: list(families) for name, families in PRESETS.items()},
    }


def check(request: RandomizerRequest, package_root: Path) -> dict[str, Any]:
    """Report each folder separately, so the player sees which one needs attention."""
    result: dict[str, Any] = {}
    for name, test in (
            ("game", lambda: str(prepare_inputs(request, package_root=package_root).folders.base)),
            ("mods", lambda: str(describe_mods_folder(request.mods_folder, request.runtime)[0]))):
        try:
            result[name] = {"ok": True, "path": test()}
        except (SetupError, OSError, ValueError) as error:
            result[name] = {"ok": False, "message": str(error)}
    return result


def run(request: RandomizerRequest, package_root: Path, dirs: AppDirs) -> int:
    lock = threading.Lock()

    def emit(event: str, **fields: Any) -> None:
        with lock:
            sys.stdout.write(json.dumps({"event": event, **fields}, ensure_ascii=True) + "\n")
            sys.stdout.flush()

    cancel = CancelToken()

    def listen() -> None:
        for line in sys.stdin:
            if line.strip() == "cancel":
                break
        cancel.cancel()
    threading.Thread(target=listen, name="cancel", daemon=True).start()
    log = new_run_log(dirs, lambda line: emit("log", line=line))
    bbport = request.runtime == "bbport"
    try:
        if bbport:
            require_closed()
        result = RandomizerPipeline(package_root=package_root, dirs=dirs).run(request, log, cancel)
    except RunCancelled:
        emit("cancelled", message="Stopped. Nothing was added to your mods folder.")
        return 3
    except Exception as error:  # noqa: BLE001 - the front end must always hear the outcome
        log(f"FAILED: {type(error).__name__}: {error}")
        emit("failed", message=explain_failure(error), log=str(log.path))
        return 2
    # The seed just made is the one to play, so older ones make way for it.
    turned_off, warning = [], None
    if bbport:
        try:
            turned_off = Library(request.mods_folder).use(result.package_name)
        except (SetupError, OSError) as error:
            warning = f"Your older seeds couldn't be switched off. {error}"
            log(warning)
        # BBPort plays the copy in its mods folder, so the builder's copy of the game files would
        # only take up space. The lists beside it stay, for the spoilers and the tracker.
        if result.overlay_path.parent == dirs.overlays:
            shutil.rmtree(result.overlay_path / "dvdroot_ps4", ignore_errors=True)
    spoilers = result.overlay_path / "shops-and-quests.json"
    emit("done", seed=result.seed, package=result.package_name, path=str(result.package_path),
         reused=result.reused_existing, log=str(log.path), turned_off=turned_off, warning=warning,
         spoilers=str(spoilers) if spoilers.is_file() else None)
    return 0


def main(arguments: Sequence[str], package_root: Path) -> int:
    command, *rest = arguments
    if command == "describe" and not rest:
        print(json.dumps(describe(), ensure_ascii=True))
        return 0
    expected = {"check": 1, "run": 1, "seeds": 1, "use": 2, "remove": 2}
    if expected.get(command) != len(rest):
        print("usage: describe | check REQUEST.json | run REQUEST.json | seeds REQUEST.json | "
              "use REQUEST.json NAME (or - for the original game) | remove REQUEST.json NAME",
              file=sys.stderr)
        return 2
    value = json.loads(Path(rest[0]).read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise SetupError("The request must be a JSON object.")
    if command in ("seeds", "use", "remove"):
        library = Library(value.get("mods_folder", ""))
        if command == "use":
            library.use(None if rest[1] == "-" else rest[1])
        elif command == "remove":
            library.remove(rest[1])
        else:
            library.match_patch()       # a seed that is on gets this version's fixes as the app opens
        print(json.dumps(library.describe(), ensure_ascii=True))
        return 0
    if command == "run":
        try:
            request = parse_request(value)
        except SetupError as error:
            print(json.dumps({"event": "failed", "message": str(error), "log": None}), flush=True)
            return 2
        return run(request, package_root, default_app_dirs())
    print(json.dumps(check(parse_request(value), package_root), ensure_ascii=True))
    return 0
