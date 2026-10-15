"""Validate the exact release ZIP with a local CUSA00900 GUI generation.

The report contains identities and counts only. Generated game files and logs
stay in the private work directory and must never be uploaded.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
FORMAT = "bb-standalone-candidate-validation-v1"


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_manifest(archive: Path, revision: str, version: str) -> dict:
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("expected revision must be a full commit SHA")
    with zipfile.ZipFile(archive) as source:
        seen = set()
        for entry in source.infolist():
            name = entry.filename
            path = PurePosixPath(name)
            if ("\\" in name or ":" in name or path.is_absolute()
                    or ".." in path.parts or not path.parts
                    or path.parts[0] != "BloodborneStandaloneRandomizer"
                    or name.casefold() in seen
                    or (entry.external_attr >> 16) & 0o170000 == 0o120000):
                raise ValueError("unsafe or duplicate candidate ZIP member")
            seen.add(name.casefold())
        manifest = json.loads(source.read("BloodborneStandaloneRandomizer/package-manifest.json"))
    if manifest.get("revision") != revision or manifest.get("product_version") != version:
        raise ValueError("candidate manifest does not match the requested commit and version")
    if manifest.get("dirty_worktree") is not False:
        raise ValueError("release candidate must come from a clean commit")
    return manifest


def verify_report(archive: Path, report: Path, revision: str, version: str) -> dict:
    check_manifest(archive, revision, version)
    data = json.loads(report.read_text(encoding="utf-8"))
    expected = {"format": FORMAT, "passed": True, "archive_sha256": digest(archive),
                "revision": revision, "version": version, "serial": "CUSA00900",
                "app_version": "01.09", "executable": "BloodborneRandomizerGUI.exe",
                "gui_native_regression": True, "full_generation": True,
                "seed": "Y9ETW-CXGXF", "runtime_validated": False}
    for name, value in expected.items():
        if type(data.get(name)) is not type(value) or data[name] != value:
            raise ValueError(f"candidate validation mismatch: {name}")
    if type(data.get("verified_game_files")) is not int or data["verified_game_files"] <= 0:
        raise ValueError("candidate validation did not witness any generated game files")
    return data


def validate(archive: Path, report: Path, revision: str, version: str,
             game_root: Path, fixture: Path, work: Path) -> dict:
    # Invalidate an older success before any operation that can fail.
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps({"format": FORMAT, "passed": False}) + "\n")
    archive = archive.resolve()
    initial_digest = digest(archive)
    check_manifest(archive, revision, version)
    if work.exists():
        raise ValueError("candidate work directory must not already exist")
    if not game_root.is_dir() or not fixture.is_dir():
        raise ValueError("local game installation and synthetic fixture are required")
    work.mkdir(parents=True)
    with zipfile.ZipFile(archive) as source:
        source.extractall(work / "extracted")
    package = work / "extracted/BloodborneStandaloneRandomizer"
    # Inspect with the same packaged executable; folder naming is not identity.
    inspection = subprocess.run(
        [str(package / "BloodborneRandomizer.exe"), "inspect", "--game-root", str(game_root),
         "--include-dlc", "--randomize-enemies"], capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=300, check=True)
    observed = json.loads(inspection.stdout)
    identity = observed["observed_identity"]
    if (identity.get("serial") != "CUSA00900" or identity.get("effective_app_version") != "01.09"
            or observed.get("failures")):
        raise ValueError("candidate validation requires compatible CUSA00900 01.09 inputs")
    raw_report = work / "smoke.json"
    command = [sys.executable, str(ROOT / "packaging/smoke_standalone_package.py"), str(package),
               "--expected-version", version, "--require-version-command", "--require-boss-planning",
               "--skip-items-build", "--require-gui-native-regression", "--native-fixture", str(fixture),
               "--boss-build", "--game-root", str(game_root), "--work", str(work / "smoke"),
               "--report", str(raw_report)]
    with (work / "generation.log").open("w", encoding="utf-8") as log:
        subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=3600, check=True)
    smoke = json.loads(raw_report.read_text(encoding="utf-8"))
    native = smoke.get("gui_native_regression")
    boss = smoke.get("boss_build")
    if (smoke.get("ok") is not True or not isinstance(native, dict) or native.get("passed") is not True
            or not isinstance(boss, dict) or boss.get("executable") != "BloodborneRandomizerGUI.exe"
            or boss.get("seed") != "Y9ETW-CXGXF" or not boss.get("game_files")):
        raise ValueError("candidate smoke omitted mandatory GUI generation evidence")
    if digest(archive) != initial_digest:
        raise ValueError("candidate ZIP changed during validation")
    data = {"format": FORMAT, "passed": True, "archive_sha256": initial_digest,
            "revision": revision, "version": version, "serial": "CUSA00900", "app_version": "01.09",
            "executable": "BloodborneRandomizerGUI.exe", "gui_native_regression": True,
            "full_generation": True, "seed": "Y9ETW-CXGXF",
            "verified_game_files": len(boss["game_files"]), "runtime_validated": False}
    report.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return verify_report(archive, report, revision, version)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--verify-only", action="store_true")
    parser.add_argument("--game-root", type=Path)
    parser.add_argument("--native-fixture", type=Path)
    parser.add_argument("--work", type=Path)
    args = parser.parse_args(argv)
    if not args.verify_only and not all((args.game_root, args.native_fixture, args.work)):
        parser.error("generation requires --game-root, --native-fixture and --work")
    if args.verify_only:
        result = verify_report(args.archive, args.report, args.revision, args.version)
    else:
        result = validate(args.archive, args.report, args.revision, args.version,
                          args.game_root.resolve(), args.native_fixture.resolve(), args.work.resolve())
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
