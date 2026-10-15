"""Run registered pytest functions with explicit dependency and execution gates.

Unittest cannot collect module-level functions. This gate scans their AST before
importing any tests, refuses unregistered/stale entries and runs only selected
function nodes. It never reruns the unittest suite under pytest.
"""
from __future__ import annotations

import argparse
import ast
from collections import Counter
import importlib
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


def function_inventory(repository: Path) -> set[str]:
    found = set()
    for path in sorted((repository / "tests").rglob("test*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
                nodeid = path.relative_to(repository).as_posix() + "::" + node.name
                if nodeid in found:
                    raise ValueError("duplicate pytest function definition: " + nodeid)
                found.add(nodeid)
    return found


def read_registry(repository: Path, manifest: Path | None = None) -> list[dict]:
    manifest = manifest or repository / "tools/pytest_test_selection.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    if data.get("format") != "bb-pytest-selection-v1" or not isinstance(data.get("tests"), list):
        raise ValueError("unsupported pytest selection registry")
    seen = set()
    for row in data["tests"]:
        if (not isinstance(row, dict) or set(row) != {"nodeid", "tier", "environment", "minimum"}
                or not isinstance(row["nodeid"], str)
                or row["tier"] not in ("public", "private")
                or row["environment"] not in ("shared", "ap")
                or type(row["minimum"]) is not int or row["minimum"] < 1
                or row["nodeid"] in seen):
            raise ValueError("invalid or duplicate pytest selection entry")
        seen.add(row["nodeid"])
    actual = function_inventory(repository)
    if actual != seen:
        raise ValueError("pytest selection differs from source: unregistered="
                         + repr(sorted(actual - seen)) + "; stale=" + repr(sorted(seen - actual)))
    return data["tests"]


def select(rows: list[dict], tier: str, environment: str, modules: list[str]) -> list[dict]:
    if tier not in ("public", "private") or environment not in ("all", "shared", "ap"):
        raise ValueError("unknown pytest dependency selection")
    registered = {Path(row["nodeid"].split("::")[0]).stem for row in rows}
    if set(modules) - registered:
        raise ValueError("unknown pytest module selection: " + repr(sorted(set(modules) - registered)))
    chosen = [row for row in rows if row["tier"] == tier
              and (environment == "all" or row["environment"] == environment)
              and (not modules or Path(row["nodeid"].split("::")[0]).stem in modules)]
    if not chosen:
        raise ValueError("no registered pytest checks selected")
    return chosen


def require_archipelago() -> None:
    # The legacy enemy-drop option test catches ImportError and returns. Check
    # the dependency here so that return can never masquerade as AP execution.
    importlib.import_module("BaseClasses")
    world = importlib.import_module("worlds.bloodborne")
    options = getattr(world, "BloodborneOptions", None)
    if options is None or "randomize_enemy_drops" not in options.type_hints:
        raise ValueError("Archipelago BloodborneOptions is required for AP pytest checks")


class ExecutionGate:
    def __init__(self, rows: list[dict], repository: Path):
        self.expected = {row["nodeid"]: row["minimum"] for row in rows}
        self.repository = repository
        self.collected = Counter()
        self.executed = Counter()
        self.skipped = set()
        self.waived = set()
        self.unexpected = set()

    def key(self, nodeid: str) -> str:
        # pytest may use absolute paths when invoked in a fixture repository.
        raw, _, tail = nodeid.partition("::")
        path = Path(raw)
        if path.is_absolute():
            raw = path.relative_to(self.repository).as_posix()
        return raw.replace("\\", "/") + "::" + tail.split("[", 1)[0]

    def pytest_collection_finish(self, session):
        for item in session.items:
            key = self.key(item.nodeid)
            self.collected[key] += 1
            if key not in self.expected:
                self.unexpected.add(key)

    def pytest_runtest_logreport(self, report):
        key = self.key(report.nodeid)
        if report.skipped:
            self.skipped.add(report.nodeid)
        if getattr(report, "wasxfail", None) is not None:
            self.waived.add(report.nodeid)
        if report.when == "call" and report.passed and not getattr(report, "wasxfail", None):
            self.executed[key] += 1

    def problems(self) -> list[str]:
        problems = []
        if self.unexpected:
            problems.append("unselected pytest nodes collected: " + repr(sorted(self.unexpected)))
        if self.skipped or self.waived:
            problems.append("pytest checks require zero skips/xfails: "
                            + repr(sorted(self.skipped | self.waived)))
        for nodeid, minimum in self.expected.items():
            if self.collected[nodeid] < minimum or self.executed[nodeid] < minimum:
                problems.append(f"{nodeid}: collected {self.collected[nodeid]}, "
                                f"executed {self.executed[nodeid]}, required >= {minimum}")
        return problems


def execute(repository: Path, rows: list[dict]) -> int:
    import pytest
    gate = ExecutionGate(rows, repository)
    # Ambient pytest configuration/plugins must not deselect or silently waive
    # required checks. The execution gate still catches any missing execution.
    saved = {key: os.environ.get(key) for key in ("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "PYTEST_ADDOPTS")}
    os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    os.environ.pop("PYTEST_ADDOPTS", None)
    try:
        status = pytest.main([
            "-q", "-o", "addopts=", "--import-mode=importlib",
            "--rootdir", str(repository), "--confcutdir", str(repository),
            *[str(repository / row["nodeid"].split("::")[0]) + "::" + row["nodeid"].split("::")[1]
              for row in rows],
        ], plugins=[gate])
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    problems = gate.problems()
    for problem in problems:
        print("PYTEST GATE FAILED: " + problem, file=sys.stderr)
    print(f"pytest gate: collected {sum(gate.collected.values())}, "
          f"executed {sum(gate.executed.values())}, skips/xfails {len(gate.skipped | gate.waived)}")
    return 0 if int(status) == 0 and not problems else 1


def main(argv=None, *, repository: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tier", choices=("public", "private"), required=True)
    parser.add_argument("--environment", choices=("all", "shared", "ap"), default="all")
    parser.add_argument("--module", action="append", default=[])
    args = parser.parse_args(argv)
    repository = repository.resolve()
    if str(repository) not in sys.path:
        sys.path.insert(0, str(repository))
    try:
        rows = read_registry(repository)
        chosen = select(rows, args.tier, args.environment, args.module)
        from tools.test_tiers import preflight
        preflight(repository, args.tier)
        if any(row["environment"] == "ap" for row in chosen):
            require_archipelago()
        return execute(repository, chosen)
    except (ValueError, OSError, ImportError, SyntaxError) as error:
        print("PYTEST INPUT PREFLIGHT: " + str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
