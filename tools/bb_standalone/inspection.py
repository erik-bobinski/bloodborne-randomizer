"""Read-only native item contract inspection for an observed installation."""
from __future__ import annotations

import json
import subprocess
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .catalog import CATALOG_PATH
from .compatibility import inspect_install, resolve_install
from .schema import GAMEPARAM_PATH, PARAMDEF_PATH


def inspect_with_native(root: Path, *, item_options: Any, enemy_options: Any,
                        writer: Path, dotnet: Path | None = None) -> dict:
    report = inspect_install(root, item_options=item_options, enemy_options=enemy_options)
    unavailable = {"status": "unavailable", "runtime_validated": False,
                   "award_routes_validated": False}
    report["native_item_contract"] = unavailable
    if not writer.is_file():
        unavailable["reason"] = "native inspection writer is unavailable"
        return report
    if GAMEPARAM_PATH not in report.get("sources", {}) or PARAMDEF_PATH not in report["sources"]:
        unavailable["reason"] = "required original archives are unavailable"
        return report
    try:
        install = resolve_install(root)
        command = ([str(dotnet or "dotnet"), "--roll-forward", "Major", str(writer)]
                   if writer.suffix.lower() == ".dll" else [str(writer)])
        options = asdict(item_options)
        predicates = {key: options.get(key, False) for key in (
            "include_dlc", "alternate_hypogean_gaol_routes", "one_time_enemy_checks")}
        command += ["--inspect-standalone", str(CATALOG_PATH),
                    str(install.resolve_file(GAMEPARAM_PATH)[1]),
                    str(install.resolve_file(PARAMDEF_PATH)[1]), json.dumps(predicates)]
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8",
                                timeout=120, check=False)
        if result.returncode:
            unavailable["reason"] = "native inspection failed"
            unavailable["exit_code"] = result.returncode
            return report
        native = json.loads(result.stdout)
        if native.get("format") != "bb-standalone-item-inspection-v1":
            raise ValueError("unexpected native report")
        from .catalog import catalog_sha256
        hashes_match = (native.get("source_sha256") == report["sources"][GAMEPARAM_PATH]["sha256"]
                        and native.get("paramdef_sha256") == report["sources"][PARAMDEF_PATH]["sha256"]
                        and native.get("catalog_sha256") == catalog_sha256())
        if not hashes_match:
            unavailable["reason"] = "native inspection inputs differ from the inspected sources or catalog"
            return report
        native["status"] = "compared"
        report["native_item_contract"] = native
    except (OSError, ValueError, subprocess.SubprocessError):
        # IO errors and process stderr can reveal absolute personal paths.
        unavailable["reason"] = "native inspection could not read or compare its inputs"
    return report
