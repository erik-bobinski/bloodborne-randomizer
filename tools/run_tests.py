#!/usr/bin/env python3
"""Run the test suite and assert what it actually examined.

A green exit is not evidence. A gate that collects zero tests, or that silently
skips a whole tier because an import failed, passes exactly as loudly as one
that ran everything — and then the question is retired, because CI is green.

So this asserts the shape of the run, not just its result:

  --min-tests N        fail if fewer than N tests were collected
  --max-skips N        fail if more than N unaccounted tests were skipped
  --allow-skip TEST_ID permit one exact environment-dependent test to skip;
                       every other skip still counts against --max-skips
  --require MODULE=N   fail unless MODULE contributed at least N tests and
                       skipped none of them

The last is the one that matters. tests/test_bloodborne_client.py skips itself
when Archipelago is not importable, which is correct locally and a silent hole
in CI. `--require test_bloodborne_client=12` turns that hole into a red.
"""

from __future__ import annotations

import argparse
import json
import sys
import unittest
import os
import subprocess
import tempfile
from collections import Counter, defaultdict
from pathlib import Path


def module_of(test: unittest.TestCase) -> str:
    return type(test).__module__.rsplit(".", 1)[-1]


class CountingResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.ran_by_module: dict[str, int] = defaultdict(int)
        self.skipped_by_module: dict[str, int] = defaultdict(int)
        self.test_ids: set[str] = set()
        self.skipped_tests: dict[str, str] = {}

    def startTest(self, test):
        self.ran_by_module[module_of(test)] += 1
        self.test_ids.add(test.id())
        super().startTest(test)

    def addSkip(self, test, reason):
        self.skipped_by_module[module_of(test)] += 1
        self.skipped_tests[test.id()] = reason
        super().addSkip(test, reason)


class CombinedResult:
    """The same result interface, assembled from short-lived module processes."""

    def __init__(self):
        self.testsRun = 0
        self.skipped: list[str] = []
        self.ran_by_module: dict[str, int] = defaultdict(int)
        self.skipped_by_module: dict[str, int] = defaultdict(int)
        self.test_ids: set[str] = set()
        self.skipped_tests: dict[str, str] = {}
        self.success = True
        self.failure_count = 0
        self.error_count = 0

    def wasSuccessful(self) -> bool:
        return self.success


MODULE_TIMEOUT_SECONDS = 900


def check_child_report(child: dict, expected_module: str) -> str | None:
    """Reject partial or mismatched reports before they affect the ledger."""

    ids = child["test_ids"]
    ran = child["ran_by_module"]
    skipped = child["skipped_tests"]
    skipped_by_module = child["skipped_by_module"]
    discovered = child.get("discovered_count", child["testsRun"])
    excluded = child.get("excluded_count", 0)
    if (discovered < 1 or excluded < 0 or child["testsRun"] + excluded != discovered
            or child["testsRun"] != len(ids) or len(ids) != len(set(ids))):
        return "test count does not equal discovery, exclusions, and unique collected IDs"
    # A module may import another TestCase class; unittest collects that class
    # again. Require tests defined here, then account for every imported ID.
    counts = Counter(test_id.rsplit(".", 2)[0].rsplit(".", 1)[-1] for test_id in ids)
    if child.get("selected_module_discovered", counts.get(expected_module, 0)) < 1:
        return f"no collected tests are attributed to {expected_module}"
    if child["testsRun"] == 0 and excluded != discovered:
        return "empty selected module without complete explicit tier exclusion"
    if dict(counts) != ran:
        return "test IDs disagree with per-module run counts"
    # unittest can report setUpClass skips through _ErrorHolder without
    # startTest, so such skip IDs need not be in test_ids.
    if sum(skipped_by_module.values()) != len(skipped):
        return "skipped test accounting disagrees with collected IDs"
    return None


def run_isolated(
    start_dir: str, top_level: str | None, verbose: int,
    pytest_modules: set[str] | None = None,
    tier: str = "all",
) -> CombinedResult:
    """Run each discoverable module once, releasing its memory on process exit."""

    start = Path(start_dir).resolve()
    if not start.is_dir():
        raise ValueError(f"test start directory does not exist: {start}")
    # unittest discovery enters only package subdirectories. This suite has no
    # nested test packages; refuse an unexpected layout rather than silently
    # dropping tests from a future nested package.
    nested = [p for p in start.rglob("__init__.py") if p.parent != start]
    if nested:
        raise ValueError(f"isolated discovery needs nested-package support: {nested}")
    modules = sorted(start.glob("test*.py"))
    if not modules:
        raise ValueError(f"no test modules found in {start}")
    pytest_modules = pytest_modules or set()
    missing_pytest_modules = pytest_modules - {module.name for module in modules}
    if missing_pytest_modules:
        raise ValueError(f"required pytest modules missing: {sorted(missing_pytest_modules)}")

    combined = CombinedResult()
    with tempfile.TemporaryDirectory(prefix="bb-test-results-") as tmp:
        report = Path(tmp) / "result.json"
        for module in modules:
            print(f"\n=== {module.name} ===", flush=True)
            if module.name in pytest_modules:
                print(f"  pytest module excluded from unittest ledger: {module.name}", flush=True)
                continue
            report.unlink(missing_ok=True)
            command = [
                sys.executable, str(Path(__file__).resolve()),
                "--start-dir", str(start),
                "--_child-pattern", module.name,
                "--_result-json", str(report),
                "--tier", tier,
            ]
            if top_level:
                command.extend(["--top-level", str(Path(top_level).resolve())])
            if verbose > 1:
                command.extend(["-v"] * (verbose - 1))
            try:
                completed = subprocess.run(
                    command, check=False, timeout=MODULE_TIMEOUT_SECONDS,
                )
            except subprocess.TimeoutExpired:
                print(f"GATE FAILED: {module.name} exceeded {MODULE_TIMEOUT_SECONDS}s", file=sys.stderr)
                combined.success = False
                continue
            if not report.is_file():
                print(f"GATE FAILED: {module.name} produced no result (exit {completed.returncode})", file=sys.stderr)
                combined.success = False
                continue
            try:
                child = json.loads(report.read_text(encoding="utf-8"))
                issue = check_child_report(child, module.stem)
            except (ValueError, KeyError, TypeError) as exc:
                issue = f"invalid result report: {exc}"
            if issue:
                print(f"GATE FAILED: {module.name}: {issue}", file=sys.stderr)
                combined.success = False
                continue
            combined.testsRun += child["testsRun"]
            combined.failure_count += child.get("failure_count", 0)
            combined.error_count += child.get("error_count", 0)
            combined.skipped.extend(child["skipped_tests"])
            for name, count in child["ran_by_module"].items():
                combined.ran_by_module[name] += count
            for name, count in child["skipped_by_module"].items():
                combined.skipped_by_module[name] += count
            ids = set(child["test_ids"])
            # Discovery may run an imported TestCase in both its defining
            # module and the importing module. The original suite counts both
            # executions, while test_ids is a set for skip-allowance checks.
            combined.test_ids.update(ids)
            combined.skipped_tests.update(child["skipped_tests"])
            if completed.returncode or not child["success"]:
                combined.success = False
    return combined


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--start-dir", default="tests")
    parser.add_argument("--pattern", default="test*.py",
                        help="unittest discovery filename pattern")
    parser.add_argument("--summary-json", type=Path,
                        help="Write counts and gate status without failure text or fixture contents")
    parser.add_argument("--tier", choices=("all", "public", "private"), default="all",
                        help="Explicit dependency tier; count/skip ledgers still apply unchanged")
    parser.add_argument(
        "--top-level",
        default=None,
        help="defaults to the start dir, matching `python -m unittest discover`",
    )
    parser.add_argument("--min-tests", type=int, default=0)
    parser.add_argument("--max-skips", type=int, default=None)
    parser.add_argument(
        "--allow-skip",
        action="append",
        default=[],
        metavar="TEST_ID",
        help="one exact collected test may skip without counting against --max-skips",
    )
    parser.add_argument(
        "--require",
        action="append",
        default=[],
        metavar="MODULE=N",
        help="MODULE must contribute >= N tests and skip none",
    )
    parser.set_defaults(module_floor=[])
    parser.add_argument(
        "--expect-file",
        default=None,
        help="TSV ledger of expected counts: 'total N', 'module NAME N', "
        "'no_skip_module NAME N', and 'allow_skip TEST_ID' rows. "
        "Keeping it in the repo means raising the bar is a one-line data "
        "edit in the commit that earns it, not a workflow rewrite.",
    )
    parser.add_argument("-v", "--verbose", action="count", default=1)
    parser.add_argument(
        "--isolate-modules", action="store_true",
        help="run each test module in a fresh process, then apply the same ledger to their combined results",
    )
    parser.add_argument(
        "--pytest-module", action="append", default=[],
        choices=["test_enemy_drops.py"], metavar="FILENAME",
        help="exclude this file from the unittest ledger; caller must run it with pytest separately",
    )
    parser.add_argument("--_child-pattern", help=argparse.SUPPRESS)
    parser.add_argument("--_result-json", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.pytest_module and not args.isolate_modules:
        print("--pytest-module requires --isolate-modules", file=sys.stderr)
        return 2
    if args.summary_json:
        args.summary_json.parent.mkdir(parents=True, exist_ok=True)
        args.summary_json.write_text(json.dumps({
            "format": "bb-test-summary-v1", "passed": False, "phase": "preflight"
        }) + "\n", encoding="utf-8")

    if args.expect_file:
        for number, line in enumerate(open(args.expect_file, encoding="utf-8"), 1):
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            fields = line.split()
            try:
                if fields[0] == "total" and len(fields) == 2:
                    args.min_tests = max(args.min_tests, int(fields[1]))
                elif fields[0] == "max_skips" and len(fields) == 2:
                    args.max_skips = (
                        int(fields[1]) if args.max_skips is None else args.max_skips
                    )
                elif fields[0] == "allow_skip" and len(fields) == 2:
                    args.allow_skip.append(fields[1])
                elif fields[0] == "module" and len(fields) == 3:
                    minimum = int(fields[2])
                    args.module_floor.append((fields[1], minimum))
                elif fields[0] == "no_skip_module" and len(fields) == 3:
                    int(fields[2])
                    args.require.append(f"{fields[1]}={fields[2]}")
                else:
                    raise ValueError("unknown row shape")
            except (ValueError, IndexError) as exc:
                print(
                    f"{args.expect_file}:{number}: malformed row {line!r}: {exc}",
                    file=sys.stderr,
                )
                return 2

    if len(set(args.allow_skip)) != len(args.allow_skip):
        print("duplicate --allow-skip/allow_skip test ID", file=sys.stderr)
        return 2

    # The suite imports `worlds.bloodborne`, so the repo root has to be importable
    # regardless of where this was invoked from.
    root = os.path.abspath(args.top_level or os.getcwd())
    if root not in sys.path:
        sys.path.insert(0, root)
    source_root = str(Path(__file__).resolve().parents[1])
    if source_root not in sys.path:
        sys.path.insert(0, source_root)

    from tools.test_tiers import preflight, select, flatten
    try:
        preflight(Path(__file__).resolve().parents[1], args.tier)
    except (ValueError, OSError) as error:
        print(f"TEST INPUT PREFLIGHT: {error}", file=sys.stderr)
        return 2

    if args.isolate_modules:
        try:
            result = run_isolated(
                args.start_dir, args.top_level, args.verbose,
                set(args.pytest_module), args.tier,
            )
        except ValueError as exc:
            print(f"COLLECTION ERROR: {exc}", file=sys.stderr)
            return 2
    else:
        loader = unittest.TestLoader()
        suite = loader.discover(
            args.start_dir, pattern=args._child_pattern or args.pattern,
            top_level_dir=args.top_level,
        )
        if loader.errors:
            for error in loader.errors:
                print(error, file=sys.stderr)
            print("COLLECTION ERROR: a test module failed to import", file=sys.stderr)
            return 2

        discovered = list(flatten(suite))
        selected_module_discovered = sum(
            module_of(test) == Path(args._child_pattern).stem
            for test in discovered
        ) if args._child_pattern else 0
        try:
            suite, excluded = select(suite, args.tier)
        except ValueError as error:
            # An explicitly private-only file can select zero public tests.
            if not args._child_pattern or "No tests selected" not in str(error):
                print(error, file=sys.stderr)
                return 2
            suite = unittest.TestSuite()
            excluded = [test.id() for test in discovered]
        if not args._child_pattern:
            print(f"Selected {args.tier} tier; {len(excluded)} tests belong to the other tier")

        runner = unittest.TextTestRunner(verbosity=args.verbose, resultclass=CountingResult)
        result = runner.run(suite)
        if args._result_json:
            Path(args._result_json).write_text(json.dumps({
                "testsRun": result.testsRun,
                "ran_by_module": result.ran_by_module,
                "skipped_by_module": result.skipped_by_module,
                "test_ids": sorted(result.test_ids),
                "skipped_tests": result.skipped_tests,
                "success": result.wasSuccessful(),
                "discovered_count": len(discovered),
                "excluded_count": len(excluded),
                "selected_module_discovered": selected_module_discovered,
                "failure_count": len(result.failures),
                "error_count": len(result.errors),
            }), encoding="utf-8")
        if args._child_pattern:
            return 0 if result.wasSuccessful() else 1

    print()
    print(f"collected {result.testsRun} tests, {len(result.skipped)} skipped")
    for module in sorted(result.ran_by_module):
        ran = result.ran_by_module[module]
        skipped = result.skipped_by_module.get(module, 0)
        print(f"  {module:<34} ran {ran - skipped:>3}  skipped {skipped:>3}")

    allowed = set(args.allow_skip)
    missing_allowances = sorted(allowed - result.test_ids)
    accounted_skips = sorted(allowed & result.skipped_tests.keys())
    unaccounted_skips = sorted(result.skipped_tests.keys() - allowed)
    if accounted_skips:
        print("  accounted environment-dependent skips:")
        for test_id in accounted_skips:
            print(f"    {test_id}: {result.skipped_tests[test_id]}")

    problems: list[str] = []
    if not result.wasSuccessful():
        problems.append("tests failed")
    if result.testsRun < args.min_tests:
        problems.append(
            f"collected {result.testsRun} tests, expected at least {args.min_tests}. "
            "If tests were deliberately removed, lower --min-tests in the same commit."
        )
    if missing_allowances:
        problems.append(
            "allow_skip entries did not name collected tests: "
            + ", ".join(missing_allowances)
        )
    if args.max_skips is not None and len(unaccounted_skips) > args.max_skips:
        details = ", ".join(unaccounted_skips)
        problems.append(
            f"{len(unaccounted_skips)} unaccounted skipped, at most "
            f"{args.max_skips} allowed" + (f": {details}" if details else "")
        )
    for module, minimum in args.module_floor:
        ran = result.ran_by_module.get(module, 0)
        skipped = result.skipped_by_module.get(module, 0)
        effective = ran - skipped
        if effective < minimum:
            problems.append(
                f"{module} contributed {effective} executed tests ({skipped} skipped), "
                f"expected at least {minimum}. This tier is not running enough of "
                "the module to satisfy its execution floor."
            )
    for requirement in args.require:
        module, _, raw = requirement.partition("=")
        minimum = int(raw or 1)
        ran = result.ran_by_module.get(module, 0)
        skipped = result.skipped_by_module.get(module, 0)
        effective = ran - skipped
        if skipped:
            problems.append(
                f"{module} is AP-required but skipped {skipped} test(s); "
                "required modules must execute every collected test"
            )
        if effective < minimum:
            problems.append(
                f"{module} contributed {effective} executed tests ({skipped} skipped), "
                f"expected at least {minimum}. This tier is not running — a skipped "
                f"test proves nothing, and CI is the only place it was going to run."
            )

    if args.summary_json:
        summary = {
            "format": "bb-test-summary-v1", "phase": "completed",
            "passed": not problems, "tier": args.tier,
            "collected": result.testsRun, "skipped": len(result.skipped),
            "failures": getattr(result, "failure_count", len(getattr(result, "failures", []))),
            "errors": getattr(result, "error_count", len(getattr(result, "errors", []))),
            "gate_problem_count": len(problems),
            "unaccounted_skip_count": len(unaccounted_skips),
            "modules": {name: {"collected": count,
                               "skipped": result.skipped_by_module.get(name, 0)}
                        for name, count in sorted(result.ran_by_module.items())},
        }
        args.summary_json.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    if args.summary_json:
        summary = {
            "format": "bb-test-summary-v1", "phase": "completed",
            "passed": not problems, "tier": args.tier,
            "collected": result.testsRun, "skipped": len(result.skipped),
            "failures": len(result.failures), "errors": len(result.errors),
            "gate_problem_count": len(problems),
            "unaccounted_skip_count": len(unaccounted_skips),
            "modules": {name: {"collected": count,
                               "skipped": result.skipped_by_module.get(name, 0)}
                        for name, count in sorted(result.ran_by_module.items())},
        }
        args.summary_json.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    if problems:
        print()
        for problem in problems:
            print(f"GATE FAILED: {problem}", file=sys.stderr)
        return 1

    print("\nall gates passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
