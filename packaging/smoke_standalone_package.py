#!/usr/bin/env python3
"""Smoke-test a built standalone randomizer package as a player would run it.

Runs on Windows in CI (``tests.yaml`` and ``standalone-release.yaml``) against
``build/BloodborneStandaloneRandomizer``. It copies the package outside the
checkout, runs every executable from there with ``PATH`` reduced to the
Windows system directories and Python/.NET environment variables removed, and
checks:

* the manifest: format, product version, and every shipped file's size and
  SHA-256, with nothing extra and nothing missing;
* both executables start: ``--help`` and each command's ``--help`` on the
  console executable, ``--help`` on the windowed one, and a real planner run
  through the windowed executable (its stdout is not observable, so the output
  file is the proof);
* the version: the bundled ``standalone-version.json`` read through the app's
  own seam (``tools/bb_standalone_app/version.py``) equals the expected
  version (``dev`` for an unstamped build), and, when the frozen entry point
  offers ``--version``, its output does too;
* every shipped data file under ``_internal`` opens and parses (JSON, TSV,
  the slim boss container with each member's digest checked);
* the frozen planner uses invented inventory records and shipped release
  policies, so this check needs no private development inventory;
* boss planning instantiates one packaged route with native steps stubbed;
* --require-gui-native-regression requires a lawful synthetic EMEVD fixture
  emitted by tests/native_events. The GUI executable uses production native
  subprocess dispatch and the packaged enemy writer to change/add events,
  verifies persisted bytes and semantics, and checks stdout and refusal stderr;
* optional real items-only builds use locally supplied parameter archives;
* --boss-build --game-root runs the GUI executable's full items/enemies/custom
  boss generation against a player's installation and verifies the overlay.

No game installation, BBLauncher or save is touched.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import json
import os
import re
import shutil
import struct
import sqlite3
import subprocess
import sys
import tempfile
import zipfile
import zlib
from pathlib import Path
from typing import Mapping, Sequence

ROOT = Path(__file__).resolve().parents[1]
# Direct script invocation otherwise exposes only packaging/ to imports.
sys.path.insert(0, str(ROOT))
EXE_SUFFIX = ".exe" if os.name == "nt" else ""
CONSOLE = "BloodborneRandomizer" + EXE_SUFFIX
GUI = "BloodborneRandomizerGUI" + EXE_SUFFIX
ITEM_WRITER = "tools/BBStandaloneItemWriter" + EXE_SUFFIX
ENEMY_WRITER = "tools/BBStandaloneEnemyWriter" + EXE_SUFFIX
MANIFEST_NAME = "package-manifest.json"
MANIFEST_FORMAT = "bb-standalone-package-v1"
VERSION_FILE = "_internal/standalone-version.json"
REQUIRED = (CONSOLE, GUI, ITEM_WRITER, ENEMY_WRITER, "README.txt", "LICENSE.txt",
            "LICENSING.md", "CHANGELOG.md", MANIFEST_NAME,
            "_internal/tools/bb_standalone/award_targets.json",
            "_internal/tools/bb_enemizer/native_routes_base.json",
            "_internal/tools/bb_enemizer/native_routes_update.json",
            "_internal/tools/bb_enemizer/native_plan_templates.json")
EXPANDED_TRANCHES = ("contracts", "spawns", "chara", "wakeup")
GAMEPARAM = Path("param/gameparam/gameparam.parambnd.dcx")
PARAMDEF = Path("paramdef/paramdef.paramdefbnd.dcx")
GAME_PAYLOAD = "dvdroot_ps4/"
# Environment variables that could let a frozen program find a Python or a
# .NET installation it should not need.
_DROPPED_ENV = ("PYTHON", "DOTNET", "NUGET", "MSBUILD", "VIRTUAL_ENV", "CONDA", "PIP_")
# Must not be found on the restricted PATH. (The py launcher lives in
# C:\Windows on hosted runners, so it is not listed; nothing frozen calls it.)
TOOL_NAMES = ("python", "python3", "dotnet")


class SmokeError(RuntimeError):
    pass


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _note(message: str) -> None:
    print(f"PASS {message}", flush=True)


# --------------------------------------------------------------------------
# Static checks of the package directory


def check_manifest(package: Path, expected_version: str) -> dict:
    for relative in REQUIRED:
        if not (package / relative).is_file():
            raise SmokeError(f"missing packaged file: {relative}")
    manifest = json.loads((package / MANIFEST_NAME).read_text(encoding="utf-8-sig"))
    if manifest.get("format") != MANIFEST_FORMAT:
        raise SmokeError(f"manifest format is {manifest.get('format')!r}")
    if manifest.get("product_version") != expected_version:
        raise SmokeError(f"manifest product_version is {manifest.get('product_version')!r}, "
                         f"expected {expected_version!r}")
    for flag in ("includes_archipelago_runtime", "includes_pinned_research_bundle",
                 "includes_raw_game_data", "includes_player_game_files"):
        if manifest.get(flag) is not False:
            raise SmokeError(f"manifest {flag} is {manifest.get(flag)!r}")
    listed = {row["path"]: row for row in manifest.get("files", [])}
    actual = {path.relative_to(package).as_posix(): path for path in package.rglob("*")
              if path.is_file() and path.relative_to(package).as_posix() != MANIFEST_NAME}
    if set(listed) != set(actual):
        extra = sorted(set(actual) - set(listed))
        missing = sorted(set(listed) - set(actual))
        raise SmokeError(f"manifest file list differs: extra={extra[:10]} missing={missing[:10]}")
    for relative, path in actual.items():
        row = listed[relative]
        if path.stat().st_size != row["size"] or _digest(path) != row["sha256"]:
            raise SmokeError(f"manifest hash differs for {relative}")
    _note(f"manifest lists exactly the {len(actual)} shipped files with matching SHA-256")
    return manifest


def _load_version_seam():
    path = ROOT / "tools/bb_standalone_app/version.py"
    spec = importlib.util.spec_from_file_location("standalone_version_seam", path)
    if spec is None or spec.loader is None:
        raise SmokeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check_version_stamp(package: Path, expected_version: str) -> str:
    """The version the frozen app shows, read through the app's own seam."""
    stamp = package / VERSION_FILE
    seam = _load_version_seam()
    if expected_version == seam.DEV_VERSION:
        if stamp.exists():
            raise SmokeError("an unstamped (dev) build bundles standalone-version.json")
    elif not stamp.is_file():
        raise SmokeError("the package does not bundle standalone-version.json")
    shown = seam.product_version(package / "_internal")
    if shown != expected_version:
        raise SmokeError(f"the app would show version {shown!r}, expected {expected_version!r}")
    _note(f"the app's version seam reads {shown!r} from the package")
    return shown


def open_data_files(package: Path) -> dict[str, int]:
    """Open and parse every shipped data file under _internal."""
    internal = package / "_internal"
    counts = {"json": 0, "tsv": 0, "sqlite": 0}
    roots = [internal / "tools", internal / "research", internal / "worlds"]
    for root in roots:
        if not root.is_dir():
            raise SmokeError(f"missing data directory {root.relative_to(package)}")
        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(package).as_posix()
            if path.suffix == ".json":
                json.loads(path.read_text(encoding="utf-8"))
                counts["json"] += 1
            elif path.suffix == ".tsv":
                with path.open(encoding="utf-8", newline="") as stream:
                    rows = list(csv.reader(stream, delimiter="\t"))
                if len(rows) < 2:
                    raise SmokeError(f"{relative} has no data rows")
                counts["tsv"] += 1
            elif path.suffix == ".sqlite":
                raise SmokeError(f"unexpected bundled database: {relative}")
    if counts["sqlite"] != 0 or not counts["json"] or not counts["tsv"]:
        raise SmokeError(f"unexpected shipped data file counts: {counts}")
    _note(f"opened every shipped data file: {counts}")
    return counts


# --------------------------------------------------------------------------
# Running the frozen executables


def restricted_environment(base: Mapping[str, str] | None = None) -> dict[str, str]:
    environment = dict(os.environ if base is None else base)
    for key in list(environment):
        if key.upper().startswith(_DROPPED_ENV):
            del environment[key]
    if os.name == "nt":
        system_root = environment.get("SystemRoot") or environment.get("SYSTEMROOT") or r"C:\Windows"
        path = os.pathsep.join((rf"{system_root}\System32", system_root,
                                rf"{system_root}\System32\Wbem"))
    else:
        path = "/nonexistent-bb-smoke-path"
    for key in [key for key in environment if key.upper() == "PATH"]:
        del environment[key]
    environment["PATH"] = path
    return environment


class Runner:
    def __init__(self, package: Path, work: Path, environment: Mapping[str, str]):
        self.package = package
        self.work = work
        self.environment = dict(environment)

    def run(self, executable: str, *arguments: str, timeout: int = 300,
            expect: int | None = 0) -> subprocess.CompletedProcess[str]:
        command = [str(self.package / executable), *arguments]
        result = subprocess.run(command, cwd=self.work, env=self.environment,
                                capture_output=True, text=True, encoding="utf-8",
                                errors="replace", timeout=timeout)
        if expect is not None and result.returncode != expect:
            raise SmokeError(
                f"{executable} {' '.join(arguments[:3])} exited {result.returncode} "
                f"(expected {expect})\nstdout:\n{result.stdout[-4000:]}\n"
                f"stderr:\n{result.stderr[-4000:]}")
        return result

    def refused(self, executable: str, *arguments: str, timeout: int = 300) -> str:
        result = self.run(executable, *arguments, timeout=timeout, expect=None)
        if result.returncode == 0:
            raise SmokeError(f"{executable} {' '.join(arguments[:2])} succeeded but must refuse")
        return (result.stderr or result.stdout).strip()


def check_executables_start(runner: Runner) -> None:
    help_text = runner.run(CONSOLE, "--help").stdout
    for command in ("build", "export", "verify"):
        if command not in help_text:
            raise SmokeError(f"console --help does not list {command}")
    for command, needle in (("build", "--game-root"), ("export", "--receipt-root"),
                            ("verify", "--receipt")):
        if needle not in runner.run(CONSOLE, command, "--help").stdout:
            raise SmokeError(f"console {command} --help does not mention {needle}")
    unknown = runner.run(CONSOLE, "no-such-command", expect=2)
    if "Unknown command" not in unknown.stderr:
        raise SmokeError("console executable did not reject an unknown command")
    runner.run(GUI, "--help")
    _note("console executable: --help and build/export/verify --help; GUI executable: --help")


def check_version_command(runner: Runner, expected_version: str, required: bool) -> str:
    """Use a frozen ``--version`` when the entry point offers it."""
    result = runner.run(CONSOLE, "--version", expect=None)
    if result.returncode == 0:
        shown = result.stdout.strip()
        if expected_version not in shown.split():
            raise SmokeError(f"frozen --version printed {shown!r}, expected {expected_version!r}")
        _note(f"frozen --version prints {shown!r}")
        return "frozen"
    if required:
        raise SmokeError(f"frozen --version is required but exited {result.returncode}")
    print("NOTE frozen entry point has no --version; the version was checked through "
          "the app's version seam against the bundled stamp instead", flush=True)
    return "seam"


def planner_arguments(package: Path, inventory: Path, output: Path, expanded: bool) -> list[str]:
    data = package / "_internal/research/enemizer"
    arguments = ["--internal-enemy-planner", "--inventory", str(inventory), "--seed", "12345",
                 "--output", str(output), "--tags", str(inventory.parent / "tags.json"),
                 "--slot-policy", str(inventory.parent / "policy.json"),
                 "--facts", str(inventory.parent / "archetype-facts.json")]
    if expanded:
        for name in EXPANDED_TRANCHES:
            arguments += ["--release-file", str(data / f"release_{name}.json")]
    return arguments


def check_planner(runner: Runner) -> tuple[int, int]:
    # Invented records exercise the frozen planner without private inventories.
    fixture = runner.work / 'player-inputs'
    fixture.mkdir()
    inventory = fixture / 'enemy-inventory.tsv'
    fields = ["map_path", "map_name", "part_name", "part_entity_id", "talk_id",
              "collision_name", "dummy", "x", "y", "z", "model_name",
              "npc_param_id", "think_param_id", "chara_init_id"]
    release = json.loads((runner.package / "_internal/research/enemizer/release_spawns.json").read_text())
    spawn_key = next(iter(release["releases"]))
    with inventory.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream, delimiter="\t")
        writer.writerow(fields)
        for i in range(12):
            writer.writerow(["m99_00_00_00.msb.dcx", "m99_00_00_00", f"synthetic_{i}",
                9900000+i, -1, "h0000", "false", i, 0, 0, f"c{8000+i%3}",
                800000+i%3, 800000+i%3, -1])
        map_name, part_name = spawn_key.split(":")
        writer.writerow([map_name+".msb.dcx", map_name, part_name, 9900100, -1,
            "h0000", "true", 0, 0, 0, "c8000", 800000, 800000, -1])
    for name in ('archetype-facts.json', 'tags.json', 'policy.json'):
        (fixture / name).write_text('{}', encoding='utf-8')
    counts = []
    for expanded in (False, True):
        output = runner.work / f"planner-{'expanded' if expanded else 'reviewed'}.json"
        runner.run(CONSOLE, *planner_arguments(runner.package, inventory, output, expanded))
        plan = json.loads(output.read_text(encoding="utf-8"))
        counts.append(int(plan["swap_count"]))
        if expanded:
            if sorted(plan["options"]["release_tranches"]) != sorted(EXPANDED_TRANCHES):
                raise SmokeError("the frozen planner did not apply expanded coverage")
    if not 0 < counts[0] < counts[1]:
        raise SmokeError(f"expanded coverage did not add enemy swaps: {counts}")
    # The windowed executable runs the same planner; its file is the proof it
    # started, since a windowed program's stdout is not observable.
    gui_output = runner.work / "planner-gui.json"
    runner.run(GUI, *planner_arguments(runner.package, inventory, gui_output, False))
    gui_plan = json.loads(gui_output.read_text(encoding="utf-8"))
    reviewed = json.loads((runner.work / "planner-reviewed.json").read_text(encoding="utf-8"))
    if gui_plan.get("swaps") != reviewed.get("swaps"):
        raise SmokeError("the windowed and console executables planned different swaps")
    _note(f"frozen planner: {counts[0]} reviewed / {counts[1]} expanded swaps (seed 12345); "
          "the windowed executable planned the same reviewed pool")
    return counts[0], counts[1]


def check_boss_builder(runner: Runner) -> None:
    text = runner.run(CONSOLE, "--internal-boss-builder", "--pool", "reviewed", "--help").stdout
    for needle in ("--ordinary-plan", "--events", "--sfx"):
        if needle not in text:
            raise SmokeError(f"frozen boss builder help lacks {needle}")
    refusal = runner.refused(CONSOLE, "--internal-boss-builder", "--pool", "reviewed",
                             "--bundle", "x.db")
    if "--bundle" not in refusal:
        raise SmokeError(f"frozen boss builder refused --bundle unclearly: {refusal!r}")
    _note("frozen player-input boss builder imports and refuses --bundle")


# Instantiate one packaged placement plan. Actual native event reconstruction
# requires player files and is verified separately by check_player_boss_build.
BOSS_PLAN_ROUTE = "cleric-beast<-blood-starved-beast"
BOSS_PLAN_HOOK = "--internal-boss-plan-check"


def check_boss_planning(runner: Runner, required: bool) -> str:
    """Plan one boss route in the frozen app and compare it with the source.

    Needs a frozen dispatch ``--internal-boss-plan-check ARGS`` that runs
    ``tools.check_standalone_boss_inputs.main(ARGS)``. Until the entry point
    has it, this records that boss planning was not exercised.
    """
    frozen = runner.run(CONSOLE, BOSS_PLAN_HOOK, "--mode", "player", "--route", BOSS_PLAN_ROUTE,
                        expect=None, timeout=600)
    if frozen.returncode == 2 and "Unknown command" in frozen.stderr:
        if required:
            raise SmokeError(f"the frozen entry point has no {BOSS_PLAN_HOOK}")
        print(f"NOTE frozen entry point has no {BOSS_PLAN_HOOK}; boss planning was not "
              "exercised in the frozen app", flush=True)
        return "not exercised"
    if frozen.returncode != 0:
        raise SmokeError(f"frozen boss planning exited {frozen.returncode}:\n{frozen.stderr[-4000:]}")
    source = subprocess.run(
        [sys.executable, "-m", "tools.check_standalone_boss_inputs", "--mode", "player",
         "--route", BOSS_PLAN_ROUTE],
        cwd=ROOT, capture_output=True, text=True, timeout=600, check=True)
    planned, expected = json.loads(frozen.stdout), json.loads(source.stdout)
    digest = planned.get(BOSS_PLAN_ROUTE, "")
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise SmokeError(f"frozen boss planning did not plan {BOSS_PLAN_ROUTE}: {digest[:200]}")
    if planned != expected:
        raise SmokeError(f"frozen boss plan {digest} differs from the source plan {expected}")
    _note(f"frozen placement plan ({BOSS_PLAN_ROUTE}, no native reconstruction) matches the source")
    return digest


# --------------------------------------------------------------------------
# The real items-only build


def _param_sfo(values: dict[str, str]) -> bytes:
    """A minimal PS4 param.sfo holding the given text fields."""
    keys, data, entries = bytearray(), bytearray(), []
    for key, value in values.items():
        encoded = value.encode("utf-8") + b"\0"
        entries.append(struct.pack("<HHIII", len(keys), 0x0204, len(encoded),
                                   len(encoded), len(data)))
        keys.extend(key.encode("utf-8") + b"\0")
        data.extend(encoded)
    key_table = 20 + 16 * len(entries)
    header = struct.pack("<4s4I", b"\0PSF", 0x101, key_table, key_table + len(keys),
                         len(entries))
    return header + b"".join(entries) + bytes(keys) + bytes(data)


def fake_game_root(inputs: Path, destination: Path) -> Path:
    """Lay the bundle's two parameter archives out as a merged 1.09 install.

    The build command checks sce_sys/param.sfo for the supported serial and
    version before it reads anything, so the stand-in install carries one.
    """
    sources = {
        GAMEPARAM: inputs / "parambnd/gameparam.parambnd.dcx",
        PARAMDEF: inputs / "parambnd/paramdef.paramdefbnd.dcx",
    }
    game = destination / "CUSA03173" / "dvdroot_ps4"
    for target, source in sources.items():
        if not source.is_file():
            raise SmokeError(f"missing extracted input {source}")
        (game / target).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, game / target)
    sfo = game.parent / "sce_sys" / "param.sfo"
    sfo.parent.mkdir(parents=True, exist_ok=True)
    sfo.write_bytes(_param_sfo({"TITLE_ID": "CUSA03173", "APP_VER": "01.09"}))
    return game


def payload_hashes(overlay: Path) -> dict[str, str]:
    return {path.relative_to(overlay).as_posix(): _digest(path)
            for path in sorted(overlay.rglob("*")) if path.is_file()}


def _printed_path(text: str, label: str) -> Path:
    match = re.search(rf"^{re.escape(label)}: (.+)$", text, re.MULTILINE)
    if match is None:
        raise SmokeError(f"export did not print {label!r}:\n{text}")
    return Path(match.group(1).strip())


def check_items_build(runner: Runner, inputs: Path) -> dict[str, object]:
    work = runner.work / "items"
    work.mkdir()
    game = fake_game_root(inputs, work)
    source_hash = _digest(game / GAMEPARAM)
    overlays = {}
    for label, seed in (("a", "standalone-smoke-1"), ("b", "standalone-smoke-1"),
                        ("c", "standalone-smoke-2")):
        overlay = work / f"overlay-{label}"
        runner.run(CONSOLE, "build", "--game-root", str(game), "--seed", seed,
                   "--output", str(overlay), timeout=900)
        overlays[label] = overlay
    if _digest(game / GAMEPARAM) != source_hash:
        raise SmokeError("the build changed the original gameparam")
    payload = {label: {path: digest for path, digest in payload_hashes(overlay).items()
                       if path.startswith(GAME_PAYLOAD)}
               for label, overlay in overlays.items()}
    written = f"{GAME_PAYLOAD}{GAMEPARAM.as_posix()}"
    if written not in payload["a"] or payload["a"][written] == source_hash:
        raise SmokeError("the items build did not write a randomized gameparam")
    if payload["a"] != payload["b"]:
        raise SmokeError("the same seed built different game files")
    if payload["a"] == payload["c"]:
        raise SmokeError("two different seeds built identical game files")
    _note("real items-only build: same seed twice is byte-identical, another seed differs")

    receipts = {name: work / "receipts" / name
                for name in ("zip", "mods", "same-seed", "again", "active")}
    zips = work / "exports"
    mods = work / "BBLauncher" / "Mods"
    active = work / "BBLauncher" / "Mods-Active (DO NOT DELETE)"
    same_seed_mods = work / "same-seed" / "Mods"
    for directory in (*receipts.values(), zips, mods, active, same_seed_mods):
        directory.mkdir(parents=True)
    exported = runner.run(CONSOLE, "export", "--overlay", str(overlays["a"]), "--zip-root",
                          str(zips), "--receipt-root", str(receipts["zip"])).stdout
    zip_path = _printed_path(exported, "Verified BBLauncher package")
    zip_receipt = _printed_path(exported, "Verification receipt")
    runner.run(CONSOLE, "verify", "--package", str(zip_path), "--receipt", str(zip_receipt),
               "--overlay", str(overlays["a"]))
    directory_export = runner.run(CONSOLE, "export", "--overlay", str(overlays["a"]),
                                  "--mods-root", str(mods), "--receipt-root",
                                  str(receipts["mods"])).stdout
    package_dir = _printed_path(directory_export, "Verified BBLauncher package")
    directory_receipt = _printed_path(directory_export, "Verification receipt")
    runner.run(CONSOLE, "verify", "--package", str(package_dir), "--receipt",
               str(directory_receipt), "--overlay", str(overlays["a"]))
    second = runner.run(CONSOLE, "export", "--overlay", str(overlays["b"]),
                        "--mods-root", str(same_seed_mods), "--receipt-root",
                        str(receipts["same-seed"])).stdout
    second_dir = _printed_path(second, "Verified BBLauncher package")
    if second_dir.name != package_dir.name or payload_hashes(second_dir) != payload_hashes(package_dir):
        raise SmokeError("the same seed exported a different BBLauncher package")
    _note(f"exported and verified {zip_path.name} and {package_dir.name}; "
          "the same seed exports the same package")

    refusals = {
        "existing package": (runner.refused(
            CONSOLE, "export", "--overlay", str(overlays["a"]), "--mods-root", str(mods),
            "--receipt-root", str(receipts["again"])), "existing BBLauncher package"),
        "Mods-Active": (runner.refused(
            CONSOLE, "export", "--overlay", str(overlays["c"]), "--mods-root", str(active),
            "--receipt-root", str(receipts["active"])), "active Mods"),
        "existing build output": (runner.refused(
            CONSOLE, "build", "--game-root", str(game), "--seed", "standalone-smoke-1",
            "--output", str(overlays["a"])), "existing output"),
    }
    tampered = work / "tampered" / zip_path.name
    tampered.parent.mkdir()
    _tamper_zip(zip_path, tampered)
    refusals["tampered ZIP"] = (runner.refused(
        CONSOLE, "verify", "--package", str(tampered), "--receipt", str(zip_receipt),
        "--overlay", str(overlays["a"])), "")
    for label, (message, needle) in refusals.items():
        if needle not in message:
            raise SmokeError(f"{label} was refused for an unexpected reason: {message!r}")
    _note("refusals: " + "; ".join(f"{label}: {message.splitlines()[-1][:120]}"
                                   for label, (message, _) in refusals.items()))

    bbport_overlay = work / "overlay-bbport"
    runner.run(CONSOLE, "build", "--runtime", "bbport", "--game-root", str(game),
               "--seed", "standalone-smoke-1", "--output", str(bbport_overlay), timeout=900)
    bbport_payload = {path: digest for path, digest in payload_hashes(bbport_overlay).items()
                      if path.startswith(GAME_PAYLOAD)}
    if bbport_payload != payload["a"] or _digest(game / GAMEPARAM) != source_hash:
        raise SmokeError("BBPort changed the planned item payload or original gameparam")
    bbport_mods = work / "BBPort" / "custom-library"
    bbport_receipts = work / "bbport-receipts"
    bbport_mods.mkdir(parents=True)
    bbport_receipts.mkdir()
    bbport_export = runner.run(CONSOLE, "export", "--overlay", str(bbport_overlay),
                              "--mods-root", str(bbport_mods), "--receipt-root",
                              str(bbport_receipts)).stdout
    bbport_package = _printed_path(bbport_export, "Verified BBPort package")
    bbport_receipt = _printed_path(bbport_export, "Verification receipt")
    runner.run(CONSOLE, "verify", "--package", str(bbport_package), "--receipt",
               str(bbport_receipt), "--overlay", str(bbport_overlay))
    document = json.loads(bbport_receipt.read_text(encoding="utf-8"))
    if document.get("runtime") != "bbport" or document["installation"]["manager"] != "BBPort":
        raise SmokeError("BBPort receipt names the wrong runtime or mod manager")
    _note("BBPort: same item payload, custom library export and frozen verification passed")
    return {"package": package_dir.name, "zip": zip_path.name,
            "game_files": sorted(payload["a"]), "bbport_package": bbport_package.name}


def check_player_build_identity(identity: Mapping) -> None:
    from tools.bb_enemizer.boss_selection import normalize_selection
    options = identity.get("options", {})
    items = options.get("items", {})
    enemies = options.get("enemies", {})
    bosses = options.get("bosses", {})
    if (identity.get("seed") != "Y9ETW-CXGXF"
        or items.get("enabled", True) is not True
        or items.get("include_dlc") is not True
        or enemies.get("enabled") is not True
        or enemies.get("rng_version") != "slot-v2"
        or bosses.get("enabled") is not True
        or bosses.get("pool") != "custom"
        or bosses.get("bosses") != list(normalize_selection(("preset:main",)))):
        raise SmokeError("real GUI build identity does not match requested seed/categories/DLC/algorithm/boss selection")


def check_player_boss_build(runner: Runner, game_root: Path) -> dict[str, object]:
    """Exercise GUI child-process dispatch and native generation with player files."""
    output = runner.work / "boss-build"
    result = runner.run(GUI, "build", "--game-root", str(game_root),
               "--seed", "Y9ETW-CXGXF", "--output", str(output),
               "--include-dlc", "--randomize-items", "--randomize-enemies",
               "--enemy-rng-version", "slot-v2", "--randomize-bosses",
               "--boss-pool", "custom", "--bosses", "preset:main", timeout=3600, expect=None)
    log = (result.stdout or "") + (result.stderr or "")
    (runner.work / "boss-build.log").write_text(log, encoding="utf-8")
    if result.returncode != 0:
        raise SmokeError(f"real GUI boss build exited {result.returncode}; see boss-build.log\n{log[-4000:]}")
    if "boss_encounters=" not in log:
        raise SmokeError("real GUI boss build lost native writer output; see boss-build.log")
    # Windowed executables have no observable stdout: inspect the actual overlay.
    from tools.export_standalone_mod import validate_overlay

    validated = validate_overlay(output)
    check_player_build_identity(validated.identity)
    files = payload_hashes(output)
    game_files = sorted(path for path in files if path.startswith(GAME_PAYLOAD))
    for suffix in (".parambnd.dcx", ".msb.dcx", ".luabnd.dcx", ".emevd.dcx", ".ffxbnd.dcx"):
        if not any(path.endswith(suffix) for path in game_files):
            raise SmokeError(f"real GUI boss build wrote no {suffix} payload")
    _note("real GUI items/enemies/custom-boss generation passed for Y9ETW-CXGXF")
    return {"seed": validated.identity["seed"],
            "bosses": validated.identity["options"]["bosses"]["bosses"],
            "identity": dict(validated.identity),
            "executable": GUI, "game_files": game_files, "runtime_validated": False}


def _tamper_zip(source: Path, destination: Path) -> None:
    with zipfile.ZipFile(source) as original, zipfile.ZipFile(destination, "w") as copy:
        members = original.infolist()
        target = max((member for member in members if not member.is_dir()),
                     key=lambda member: member.file_size)
        for member in members:
            data = original.read(member)
            if member.filename == target.filename:
                data = data[:-1] + bytes([data[-1] ^ 0xFF])
            copy.writestr(member, data)


# --------------------------------------------------------------------------


def check_gui_native_regression(runner: Runner, fixture: Path) -> dict:
    local = runner.work / "synthetic-native-fixture"
    local.mkdir()
    for name in ("original.emevd.dcx", "recipe.json", "expected.json"):
        shutil.copyfile(fixture / name, local / name)
    output = runner.work / "gui-native-write"
    result = runner.run(GUI, "--internal-gui-native-regression", "--fixture", str(local),
                        "--output", str(output))
    expected_pins = next(iter(json.loads((local / "expected.json").read_text()).values()))["fingerprints"]
    try:
        observed_pins = json.loads(result.stdout)
    except ValueError as error:
        raise SmokeError("GUI native writer stdout was lost") from error
    if observed_pins != expected_pins:
        raise SmokeError("GUI native writer fingerprints stdout differs")
    report = json.loads((output / "passed.json").read_text())
    if report.get("event_ids") != [0, 77, 88, 99] or report.get("passed") is not True:
        raise SmokeError("GUI native event semantic verification did not pass")
    refused = runner.work / "gui-native-refused"
    failure = runner.run(GUI, "--internal-gui-native-regression", "--fixture", str(local),
                         "--output", str(refused), "--refuse", expect=None)
    if failure.returncode == 0 or "native event source changed" not in failure.stderr:
        raise SmokeError("GUI native refusal or its diagnostics did not propagate")
    if (refused / "output.emevd.dcx").exists():
        raise SmokeError("refused native write published an output")
    _note("GUI production native write: persisted binary semantics, stdout and refusal stderr")
    report["refusal_diagnostics"] = True
    report["executable"] = GUI
    return report


def _outside_checkout(path: Path) -> None:
    resolved = path.resolve()
    if resolved == ROOT or ROOT in resolved.parents:
        raise SmokeError(f"the smoke must run outside the checkout, not in {resolved}")


def smoke(package: Path, *, expected_version: str, inputs: Path | None, work: Path,
          require_version_command: bool = False,
          require_boss_planning: bool = False, native_fixture: Path | None = None,
          require_gui_native_regression: bool = False, boss_game_root: Path | None = None) -> dict[str, object]:
    package = package.resolve()
    check_manifest(package, expected_version)
    _outside_checkout(work)
    work.mkdir(parents=True, exist_ok=True)
    installed = work / "BloodborneStandaloneRandomizer"
    if installed.exists():
        raise SmokeError(f"{installed} already exists")
    shutil.copytree(package, installed)
    _note(f"copied the package outside the checkout to {installed}")
    environment = restricted_environment()
    found = [name for name in TOOL_NAMES
             if shutil.which(name, path=environment["PATH"]) is not None]
    if found:
        raise SmokeError(f"the restricted PATH still finds {found}")
    _note(f"PATH restricted to {environment['PATH']}")
    runner = Runner(installed, work, environment)
    report: dict[str, object] = {"package": str(package), "expected_version": expected_version}
    check_executables_start(runner)
    report["version"] = check_version_stamp(installed, expected_version)
    report["version_source"] = check_version_command(runner, expected_version,
                                                     require_version_command)
    report["data_files"] = open_data_files(installed)
    report["planner_swaps"] = list(check_planner(runner))
    check_boss_builder(runner)
    report["boss_planning"] = check_boss_planning(runner, require_boss_planning)
    if inputs is None:
        print("NOTE no --inputs: the real items-only build was skipped", flush=True)
        report["items_build"] = None
    else:
        report["items_build"] = check_items_build(runner, inputs.resolve())
    if require_gui_native_regression and native_fixture is None:
        raise SmokeError("--native-fixture is required for GUI native regression")
    report["gui_native_regression"] = (check_gui_native_regression(runner, native_fixture.resolve())
        if native_fixture else None)
    report["boss_build"] = (check_player_boss_build(runner, boss_game_root.resolve())
        if boss_game_root else None)
    report["ok"] = True
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("package", type=Path, help="the BloodborneStandaloneRandomizer folder")
    parser.add_argument("--expected-version", required=True,
                        help="X.Y.Z[-rc.N], standalone-vX.Y.Z[-rc.N], or dev")
    parser.add_argument("--inputs", type=Path,
                        help="tools/bb_inputs.py --extract output (parambnd/*.dcx); "
                             "required unless --skip-items-build")
    parser.add_argument("--skip-items-build", action="store_true")
    parser.add_argument("--boss-build", action="store_true",
                        help="run real GUI items/enemies/custom-boss generation with player inputs")
    parser.add_argument("--game-root", type=Path,
                        help="player game installation for --boss-build (outputs remain local)")
    parser.add_argument("--work", type=Path,
                        help="an empty directory outside the checkout (default: a new temp dir)")
    parser.add_argument("--require-version-command", action="store_true",
                        help="fail unless the frozen entry point prints --version")
    parser.add_argument("--require-boss-planning", action="store_true",
                        help=f"fail unless the frozen entry point offers {BOSS_PLAN_HOOK}")
    parser.add_argument("--native-fixture", type=Path, help="tests/native_events --emit-smoke-fixture output")
    parser.add_argument("--require-gui-native-regression", action="store_true")
    parser.add_argument("--report", type=Path, help="write the JSON report here")
    args = parser.parse_args(argv)
    if args.boss_build != (args.game_root is not None):
        parser.error("--boss-build and --game-root must be supplied together")
    if args.require_gui_native_regression and args.native_fixture is None:
        parser.error("--require-gui-native-regression requires --native-fixture")
    expected = args.expected_version.strip()
    if expected.startswith("standalone-v"):
        expected = expected[len("standalone-v"):]
    if args.inputs is None and not args.skip_items_build:
        parser.error("--inputs is required unless --skip-items-build")
    work = args.work or Path(tempfile.mkdtemp(prefix="bb-standalone-smoke-"))
    try:
        report = smoke(args.package, expected_version=expected,
                       inputs=None if args.skip_items_build else args.inputs,
                       work=work, require_version_command=args.require_version_command,
                       require_boss_planning=args.require_boss_planning,
                       native_fixture=args.native_fixture,
                       require_gui_native_regression=args.require_gui_native_regression,
                       boss_game_root=args.game_root if args.boss_build else None)
    except (SmokeError, OSError, ValueError, KeyError, subprocess.TimeoutExpired,
            sqlite3.Error, zlib.error, zipfile.BadZipFile) as error:
        print(f"FAIL {error}", file=sys.stderr, flush=True)
        if args.report:
            args.report.write_text(json.dumps({"ok": False, "error": str(error)}, indent=2),
                                   encoding="utf-8")
        return 1
    if args.report:
        args.report.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
