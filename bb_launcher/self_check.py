"""Packaging self-check: the launcher consuming its own files, no game needed.

Run from the frozen package (``BloodborneAPLauncher.exe --self-check report.json``)
this proves what CI could not see before beta 2 shipped: that every apworld
table the launcher imports is bundled, that the seed contract can be built,
that every native tool the seed build calls is next to the executable, and
that the bloodborne.apworld the launcher installs for players ships with it,
and that the GUI itself actually constructs on the packaged build's bundled
Tcl/Tk -- caught after a packaged release crashed on launch (bb-archipelago:
"Slave index 2 out of bounds") with a bug no source-only or headless-Linux
check could see, because nothing had ever built a real ``LauncherApp`` on a
real Tk root. It never touches game files or the network.
"""

from __future__ import annotations

import json
import sys
import hashlib
from pathlib import Path
from typing import Any

from .local_session import bundled_apworld_path
from .resources import application_root, resource_root
from .workflow import EnemizerToolchain

BUNDLED_TOOLS = (
    "BBEnemizerWriter.exe",
    "BBSuppressionWriter.exe",
    "BBEventWriter.exe",
    "MSBBMiner.exe",
    "bb-ap-client.exe",
    "BBBossEncounterBuilder/BBBossEncounterBuilder.exe",
)


def _check_gui_boot() -> dict[str, Any]:
    """Construct the real window on a real Tk root, then tear it down.

    Never calls ``mainloop()``: reaching this point without an exception is
    the whole check. A widget-construction bug (a bad ``notebook.insert``
    index, a missing import) raises during ``LauncherApp.__init__`` -- the
    class of bug the source-text/AST contract tests in ``tests/`` cannot see,
    because none of them build a real widget tree.

    Headless CI (this repo's Linux unit-test job) has no display at all,
    which is an environment limitation, not a code defect: that failure mode
    is reported as ``skipped``, not a problem, so it can never fail this
    check or the tests that call it on Linux. The Windows packaging job's
    frozen-exe smoke test has a real desktop session and is where this check
    is actually load-bearing.
    """
    import tempfile
    import traceback

    try:
        import tkinter as tk

        from .ui import LauncherApp
    except Exception as error:  # noqa: BLE001 - the report is the point
        return {"ok": False, "skipped": False, "error": f"{error!r}", "traceback": traceback.format_exc()}
    root = None
    try:
        root = tk.Tk()
    except tk.TclError as error:
        if "no display" in str(error).lower():
            return {"ok": True, "skipped": True, "error": f"{error!r}", "traceback": None}
        return {"ok": False, "skipped": False, "error": f"{error!r}", "traceback": traceback.format_exc()}
    try:
        root.withdraw()
        settings_path = Path(tempfile.mkdtemp()) / "self-check-settings.json"
        LauncherApp(root, repo_root=resource_root(), settings_path=settings_path)
    except Exception as error:  # noqa: BLE001 - the report is the point
        return {"ok": False, "skipped": False, "error": f"{error!r}", "traceback": traceback.format_exc()}
    else:
        return {"ok": True, "skipped": False, "error": None, "traceback": None}
    finally:
        root.destroy()


def run_self_check(report: Path | None, *, require_bundled_tools: bool | None = None) -> int:
    """Return 0 when everything the packaged launcher needs is present.

    ``require_bundled_tools`` defaults to "am I frozen"; a source checkout has
    no native executables beside it and is not expected to.
    """
    frozen = bool(getattr(sys, "frozen", False))
    if require_bundled_tools is None:
        require_bundled_tools = frozen
    result: dict[str, Any] = {
        "format": "bb-launcher-self-check-v1",
        "frozen": frozen,
        "resource_root": str(resource_root()),
        "application_root": str(application_root()),
        "problems": [],
    }

    try:
        from worlds.bloodborne import (
            ALL_NETWORK_LOCATIONS, FULL_POOL_ITEM_KEYS, STARTING_TOOL_KEYS,
            build_runtime_slot_data,
        )
        from worlds.bloodborne.attire import ATTIRE_CATALOG
        from worlds.bloodborne.category8_awards import CATEGORY8_AWARDS
        from worlds.bloodborne.data import ATTIRE_ITEM_KEYS, UNCANNY_ITEM_KEYS
        from worlds.bloodborne.fixed_locations import FIXED_LOCATIONS
        from worlds.bloodborne.runtime_bindings import ITEM_BINDINGS

        widest = FULL_POOL_ITEM_KEYS | UNCANNY_ITEM_KEYS | ATTIRE_ITEM_KEYS | STARTING_TOOL_KEYS
        slot_data = build_runtime_slot_data(widest)
        result["world"] = {
            "fixed_locations": len(FIXED_LOCATIONS),
            "network_locations": len(ALL_NETWORK_LOCATIONS),
            "attire_catalog": len(ATTIRE_CATALOG),
            "category8_awards": len(CATEGORY8_AWARDS),
            "item_bindings": len(ITEM_BINDINGS),
            "runtime_items": len(slot_data["runtime_items"]),
            "runtime_locations": len(slot_data["runtime_locations"]),
            "sustain_item": slot_data.get("sustain_item") is not None,
            "sustain_items": len(slot_data.get("sustain_items", [])),
        }
        for name, count in result["world"].items():
            if count in (0, False):
                result["problems"].append(f"world table {name} is empty")
    except Exception as error:  # noqa: BLE001 - the report is the point
        result["problems"].append(f"apworld import failed: {error!r}")

    toolchain = EnemizerToolchain(resource_root(), app_root=application_root())
    tools_dir = toolchain.app_root / "tools"
    result["tools"] = {
        name: (tools_dir / name).is_file() for name in BUNDLED_TOOLS
    }
    result["tools"]["BBEnemizerPlanner/BBEnemizerPlanner.exe"] = toolchain.planner_executable.is_file()
    def bundle_record(path: Path) -> dict[str, Any]:
        return {
            "path": str(path),
            "present": path.is_file(),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None,
        }
    names = ('native_routes_base.json', 'native_routes_update.json', 'native_plan_templates.json')
    result["boss_patches"] = {
        name: bundle_record(resource_root() / 'tools/bb_enemizer' / name) for name in names}
    result["boss_builder_patches"] = {
        name: bundle_record(tools_dir / 'BBBossEncounterBuilder/_internal/tools/bb_enemizer' / name)
        for name in names}
    if require_bundled_tools:
        for name, present in result["tools"].items():
            if not present:
                result["problems"].append(f"bundled tool missing: {name}")
        for name in names:
            launcher = result['boss_patches'][name]
            builder = result['boss_builder_patches'][name]
            for label, record in (('launcher', launcher), ('builder', builder)):
                if not record['present']:
                    result['problems'].append(f"bundled boss {label} patch missing: {name}")
            if launcher['present'] and builder['present'] and launcher['sha256'] != builder['sha256']:
                result['problems'].append(f"bundled boss patches differ between launcher and builder: {name}")

    # The seed generator's half of the package: the launcher installs this file
    # into an Archipelago installation's custom_worlds on request, so a package
    # without it can only tell the player to go find one.
    apworld = bundled_apworld_path()
    result["apworld"] = {"path": str(apworld), "present": apworld.is_file()}
    if require_bundled_tools and not apworld.is_file():
        result["problems"].append(f"bundled bloodborne.apworld missing: {apworld}")

    result["gui"] = _check_gui_boot()
    if not result["gui"]["ok"]:
        result["problems"].append(f"GUI failed to construct: {result['gui']['error']}")

    result["ok"] = not result["problems"]
    text = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if report is not None:
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0 if result["ok"] else 1
