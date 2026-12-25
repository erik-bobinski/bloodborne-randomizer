"""Machine-readable commands for a separate front end (``describe``, ``check`` and ``run``).

``run`` writes one JSON event per line: any number of ``log`` events, then exactly one
``done``, ``failed`` or ``cancelled``. Writing ``cancel`` to its input, or closing it,
stops the run and removes what it had written.
"""
from __future__ import annotations

import json
import re
import sys
import threading
from pathlib import Path
from typing import Any, Mapping, Sequence

from tools.bb_enhancements.rules import Rules

from .pipeline import (
    GOAL_LABELS, BOSS_LABELS, CancelToken, RandomizerPipeline, RandomizerRequest, RunCancelled,
    SetupError, describe_mods_folder, explain_failure, new_run_log, prepare_inputs,
)
from .settings import AppDirs, default_app_dirs
from .version import product_version

ROOT = Path(__file__).resolve().parents[2]
PROTOCOL = 1
TEXT = ("game_folder", "mods_folder", "seed", "runtime", "goal", "boss_pool")
SWITCHES = ("include_dlc", "randomize_items", "randomize_enemies", "randomize_bosses",
            "no_winter_lanterns")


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
    data["no_winter_lanterns"] = (data.get("no_winter_lanterns", False)
                                  and data.get("randomize_enemies", False)
                                  and data.get("randomize_bosses", False))
    return RandomizerRequest(**data, rules=rules,
                             boss_selection=tuple(value.get("boss_selection", ())))


def describe() -> dict[str, Any]:
    from tools.bb_enemizer.boss_selection import CHALICE_FAMILIES, PRESETS, SELECTABLE_FAMILIES

    names = json.loads((ROOT / "tools/bb_enhancements/enemies.json").read_text(encoding="utf-8"))
    tags = json.loads((ROOT / "research/enemizer/enemy_tags.json").read_text(encoding="utf-8"))
    rules = Rules()
    models = sorted({key.split(":")[0] for key, tag in tags.items()
                     if tag["target"] and rules.allows_enemy(key)})
    enemies = [{"id": model, "name": names.get(model, f"Unnamed enemy {model}")}
               for model in models]
    return {
        "protocol": PROTOCOL, "version": product_version(), "rules": rules.record(),
        "goals": [{"id": key, "name": re.sub(r" \(.*", "", label)}
                  for key, label in GOAL_LABELS.items()],
        "enemies": sorted(enemies, key=lambda row: (row["name"].startswith("Unnamed"), row["name"])),
        "bosses": [{"id": family, "name": BOSS_LABELS[family],
                    "chalice": family in CHALICE_FAMILIES} for family in SELECTABLE_FAMILIES],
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
    try:
        result = RandomizerPipeline(package_root=package_root, dirs=dirs).run(request, log, cancel)
    except RunCancelled:
        emit("cancelled", message="Stopped. Nothing was added to your mods folder.")
        return 3
    except Exception as error:  # noqa: BLE001 - the front end must always hear the outcome
        log(f"FAILED: {type(error).__name__}: {error}")
        emit("failed", message=explain_failure(error), log=str(log.path))
        return 2
    spoilers = result.overlay_path / "shops-and-quests.json"
    emit("done", seed=result.seed, package=result.package_name, path=str(result.package_path),
         reused=result.reused_existing, log=str(log.path),
         spoilers=str(spoilers) if spoilers.is_file() else None)
    return 0


def main(arguments: Sequence[str], package_root: Path) -> int:
    command, *rest = arguments
    if command == "describe" and not rest:
        print(json.dumps(describe(), ensure_ascii=True))
        return 0
    if command not in ("check", "run") or len(rest) != 1:
        print("usage: describe | check REQUEST.json | run REQUEST.json", file=sys.stderr)
        return 2
    value = json.loads(Path(rest[0]).read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise SetupError("The request must be a JSON object.")
    if command == "run":
        try:
            request = parse_request(value)
        except SetupError as error:
            print(json.dumps({"event": "failed", "message": str(error), "log": None}), flush=True)
            return 2
        return run(request, package_root, default_app_dirs())
    print(json.dumps(check(parse_request(value), package_root), ensure_ascii=True))
    return 0
