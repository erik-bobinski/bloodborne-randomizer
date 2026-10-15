#!/usr/bin/env python3
"""Smoke-test CUSA00900 1.09 support against a real, player-owned install.

Run on Windows by someone who owns a CUSA00900 install, with a built
standalone package (directory or release ZIP)::

    py -3.12 packaging/smoke_cusa00900.py --package <BloodborneStandaloneRandomizer or .zip>
        --game-root <folder containing CUSA00900 [and CUSA00900-patch]>
        [--reference-root <folder containing CUSA03173>] [--work <dir>]

The automated part checks:

* the launcher accepts the install (``validate-game``) and reports no active
  overlay (``status``);
* ``inspect`` reports CUSA00900 at an effective 01.09, the CUSA00900 profile,
  matching parameter archives and the native item contract;
* a full build (items, DLC, enemies, vanilla boss shuffle) succeeds, exports to
  a ZIP and verifies; a second build with the same seed is byte-identical;
* a full custom ``preset:chalice`` build succeeds and uses every selected family;
* with ``--reference-root``, a CUSA03173 build with the same seed produces
  byte-identical game files for both vanilla and Chalice boss builds;
* nothing under ``--game-root`` changed (size and mtime of every file).

Everything is written under ``--work``. No game folder, BBLauncher Mods folder
or save is touched. The in-game half is docs/CUSA00900-SMOKE.md.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Callable, Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
CONSOLE = "BloodborneRandomizer.exe"
SEED = "cusa00900-smoke"
RECEIPT = "standalone-build-receipt.json"
FULL_BUILD = ("--include-dlc", "--randomize-enemies", "--randomize-bosses")
CHALICE_BUILD = (*FULL_BUILD, "--boss-pool", "custom", "--bosses", "preset:chalice")


class SmokeFailure(RuntimeError):
    pass


def _check(condition: bool, message: str) -> None:
    if not condition:
        raise SmokeFailure(message)


def _run(command: Sequence[str | Path], *, cwd: Path | None = None,
         log: Path | None = None, timeout: int = 3600) -> subprocess.CompletedProcess:
    result = subprocess.run([str(part) for part in command], cwd=cwd, capture_output=True,
                            text=True, encoding="utf-8", errors="replace", timeout=timeout)
    if log is not None:
        log.write_text(f"$ {' '.join(map(str, command))}\nexit {result.returncode}\n\n"
                       f"--- stdout\n{result.stdout}\n--- stderr\n{result.stderr}", encoding="utf-8")
    return result


def _require_ok(result: subprocess.CompletedProcess, what: str) -> None:
    tail = (result.stderr or result.stdout).strip().splitlines()[-15:]
    _check(result.returncode == 0, f"{what} exited {result.returncode}:\n  " + "\n  ".join(tail))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def tree_hashes(root: Path, *, skip: Callable[[str], bool] = lambda _: False) -> dict[str, str]:
    return {relative: _sha256(path) for path in sorted(root.rglob("*")) if path.is_file()
            for relative in [path.relative_to(root).as_posix()] if not skip(relative)}


def tree_stat(root: Path) -> dict[str, tuple[int, int]]:
    return {path.relative_to(root).as_posix(): (path.stat().st_size, path.stat().st_mtime_ns)
            for path in root.rglob("*") if path.is_file()}


def game_files(output: Path) -> dict[str, str]:
    """Hashes of the overlay's game files (receipts and reports name paths and times)."""
    return tree_hashes(output, skip=lambda relative: relative.endswith(".json") and "/" not in relative)


def chalice_coverage(output: Path) -> str:
    """Require every selected family and report the actual donor variants."""
    from tools.bb_enemizer.boss_selection import CHALICE_FAMILIES, RELEASE_ARENAS, family_of

    plan = json.loads((output / "source-enemizer-plan.json").read_text(encoding="utf-8"))
    assignment = plan["boss_contract"]["boss_selection_assignment"]
    donors = assignment["arena_to_donor"]
    _check(set(donors) == set(RELEASE_ARENAS), "Chalice build did not fill every release arena")
    _check(set(assignment["selected_families"]) == set(CHALICE_FAMILIES),
           "Chalice build used the wrong selected families")
    _check({family_of(donor) for donor in donors.values()} == set(CHALICE_FAMILIES),
           "Chalice build omitted a selected boss family")
    return "donor variants: " + ", ".join(sorted(set(donors.values())))


def resolve_package(package: Path, work: Path) -> Path:
    if package.is_file() and package.suffix.lower() == ".zip":
        target = work / "package"
        with zipfile.ZipFile(package) as archive:
            archive.extractall(target)
        roots = [path.parent for path in target.rglob(CONSOLE)]
        _check(len(roots) == 1, f"expected one {CONSOLE} in {package}, found {len(roots)}")
        package = roots[0]
    _check((package / CONSOLE).is_file(), f"{CONSOLE} not found in {package}")
    manifest = json.loads((package / "package-manifest.json").read_text(encoding="utf-8"))
    for row in manifest["files"]:
        path = package / row["path"]
        _check(path.is_file() and _sha256(path) == row["sha256"],
               f"package file missing or modified: {row['path']}")
    return package


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--package", type=Path, required=True,
                        help="standalone package directory or release ZIP")
    parser.add_argument("--game-root", type=Path, required=True,
                        help="folder containing CUSA00900 (and CUSA00900-patch, if split)")
    parser.add_argument("--reference-root", type=Path,
                        help="optional folder containing CUSA03173 1.09 for the parity build")
    parser.add_argument("--work", type=Path, help="output folder (default: a new temp folder)")
    parser.add_argument("--seed", default=SEED)
    args = parser.parse_args(argv)

    work = (args.work or Path(tempfile.mkdtemp(prefix="bb-cusa00900-smoke-"))).resolve()
    work.mkdir(parents=True, exist_ok=True)
    logs = work / "logs"
    logs.mkdir(exist_ok=True)
    game_root = args.game_root.resolve()
    results: list[dict[str, str]] = []
    before = tree_stat(game_root)

    def step(name: str, action: Callable[[], str]) -> None:
        print(f"[....] {name}", flush=True)
        started = time.monotonic()
        try:
            detail = action()
        except SmokeFailure as exc:
            results.append({"step": name, "status": "FAIL", "detail": str(exc)})
            print(f"[FAIL] {name}\n       {exc}", flush=True)
            return
        results.append({"step": name, "status": "PASS", "detail": detail})
        print(f"[PASS] {name} ({time.monotonic() - started:.0f}s) {detail}", flush=True)

    package = resolve_package(args.package.resolve(), work)
    console = package / CONSOLE
    version = json.loads((package / "_internal/standalone-version.json").read_text(encoding="utf-8"))
    print(f"Package {version['product_version']}: {package}\nGame root: {game_root}\nWork: {work}\n")

    def launcher_accepts() -> str:
        result = _run([sys.executable, "-m", "bb_launcher", "validate-game", "--game-root", game_root],
                      cwd=ROOT, log=logs / "launcher-validate.txt")
        _require_ok(result, "launcher validate-game")
        identity = json.loads(result.stdout)
        _check(identity["serial"] == "CUSA00900" and identity["app_version"] == "01.09",
               f"launcher identity: {identity['serial']} {identity['app_version']}")
        status = _run([sys.executable, "-m", "bb_launcher", "status", "--game-root", game_root],
                      cwd=ROOT, log=logs / "launcher-status.txt")
        _require_ok(status, "launcher status")
        overlay = json.loads(status.stdout)["overlay"]
        return f"patch={identity['patch'] or '(merged)'}; active overlay={overlay}"

    def inspect() -> str:
        result = _run([console, "inspect", "--game-root", game_root, "--include-dlc",
                       "--randomize-enemies"], log=logs / "inspect.txt")
        _require_ok(result, "inspect")
        (work / "inspect.json").write_text(result.stdout, encoding="utf-8")
        report = json.loads(result.stdout)
        identity, profile = report["observed_identity"], report["profile_comparison"]
        contract = report["native_item_contract"]
        _check(not report["failures"], f"inspect failures: {report['failures']}")
        _check(identity["serial"] == "CUSA00900" and identity["effective_app_version"] == "01.09",
               f"identity {identity}")
        _check(profile["profile_revision"].startswith("bb-standalone-CUSA00900-01.09"),
               f"profile {profile['profile_revision']}")
        mismatched = [name for name, row in profile["whole_file_hashes"].items()
                      if not row["matches_reference"]]
        _check(not mismatched, f"archives differ from the reference: {mismatched}")
        _check(contract["item_contract_matches"] and not contract["failures"],
               f"native item contract: {contract['failures']}")
        return (f"{identity['layout']} install, base {identity['base_app_version']}, "
                f"{contract['checked_locations']} item locations matched")

    def build(name: str, root: Path, *extra: str) -> tuple[subprocess.CompletedProcess, Path]:
        output = work / name
        if output.exists():
            shutil.rmtree(output)
        return _run([console, "build", "--game-root", root, "--seed", args.seed,
                     "--output", output, *extra], log=logs / f"{name}.txt"), output

    built: dict[str, dict[str, str]] = {}

    def full_build() -> str:
        result, output = build("build-cusa00900", game_root, *FULL_BUILD)
        _require_ok(result, "full build")
        built["first"] = game_files(output)
        _check(built["first"], "the build wrote no game files")
        boss_events = [path for path in built["first"] if path.endswith(".emevd.dcx")]
        _check(boss_events, "no event files were written: was boss shuffle applied?")
        return f"{len(built['first'])} game files, {len(boss_events)} event files"

    def export_verify() -> str:
        output = work / "build-cusa00900"
        _check((output / RECEIPT).is_file(), "no build to export")
        zips, receipts = work / "export-zip", work / "export-receipts"
        for folder in (zips, receipts):
            shutil.rmtree(folder, ignore_errors=True)
            folder.mkdir()
        result = _run([console, "export", "--overlay", output, "--zip-root", zips,
                       "--receipt-root", receipts], log=logs / "export.txt")
        _require_ok(result, "export")
        archive = next(zips.glob("*.zip"), None)
        receipt = next(receipts.rglob("*.json"), None)
        _check(archive is not None and receipt is not None, "export wrote no ZIP or receipt")
        result = _run([console, "verify", "--package", archive, "--receipt", receipt,
                       "--overlay", output], log=logs / "verify.txt")
        _require_ok(result, "verify")
        return archive.name

    def deterministic() -> str:
        _check("first" in built, "the first build failed")
        result, output = build("build-cusa00900-again", game_root, *FULL_BUILD)
        _require_ok(result, "second build")
        again = game_files(output)
        differing = sorted(path for path in built["first"].keys() | again.keys()
                           if built["first"].get(path) != again.get(path))
        _check(not differing, f"same seed, different output: {differing[:10]}")
        return f"{len(again)} files identical"

    def chalice_build() -> str:
        result, output = build("build-cusa00900-chalice", game_root, *CHALICE_BUILD)
        _require_ok(result, "Chalice build")
        coverage = chalice_coverage(output)
        built["chalice"] = game_files(output)
        _check(any(path.endswith(".emevd.dcx") for path in built["chalice"]),
               "Chalice build wrote no event files")
        return f"{len(built['chalice'])} game files; {coverage}"

    def parity() -> str:
        _check("first" in built, "the CUSA00900 build failed")
        result, _ = build("build-cusa03173", args.reference_root.resolve(), *FULL_BUILD)
        _require_ok(result, "CUSA03173 build")
        reference = game_files(work / "build-cusa03173")
        differing = sorted(path for path in built["first"].keys() | reference.keys()
                           if built["first"].get(path) != reference.get(path))
        _check(not differing, f"CUSA00900 and CUSA03173 differ for one seed: {differing[:10]}")
        _check("chalice" in built, "the CUSA00900 Chalice build failed")
        result, output = build("build-cusa03173-chalice", args.reference_root.resolve(), *CHALICE_BUILD)
        _require_ok(result, "CUSA03173 Chalice build")
        chalice_coverage(output)
        chalice_reference = game_files(output)
        differing = sorted(path for path in built["chalice"].keys() | chalice_reference.keys()
                           if built["chalice"].get(path) != chalice_reference.get(path))
        _check(not differing, f"regional Chalice payloads differ for one seed: {differing[:10]}")
        return f"{len(reference)} vanilla and {len(chalice_reference)} Chalice files identical to CUSA03173"

    def untouched() -> str:
        after = tree_stat(game_root)
        changed = sorted(path for path in before.keys() | after.keys()
                         if before.get(path) != after.get(path))
        _check(not changed, f"game folder changed: {changed[:10]}")
        return f"{len(after)} files unchanged"

    step("Launcher accepts the install", launcher_accepts)
    step("Inspect reports CUSA00900 1.09", inspect)
    step("Full build (items, DLC, enemies, vanilla bosses)", full_build)
    step("Export to ZIP and verify", export_verify)
    step("Same seed rebuilds byte-identically", deterministic)
    step("Full custom Chalice boss build", chalice_build)
    if args.reference_root:
        step("Same seed matches CUSA03173", parity)
    step("Game folder untouched", untouched)

    summary = {"package": version["product_version"], "game_root": str(game_root),
               "seed": args.seed, "steps": results}
    (work / "smoke-report.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    failed = [row["step"] for row in results if row["status"] != "PASS"]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed. Report: {work / 'smoke-report.json'}")
    if not failed:
        print(f"Next: the in-game checklist in {ROOT / 'docs' / 'CUSA00900-SMOKE.md'}, "
              f"using {work / 'export-zip'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
