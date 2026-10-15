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
import sys
import unittest
import os
import json
import time
from pathlib import Path
from collections import defaultdict


def module_of(test: unittest.TestCase) -> str:
    return type(test).__module__.rsplit(".", 1)[-1]


class CountingResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.ran_by_module: dict[str, int] = defaultdict(int)
        self.skipped_by_module: dict[str, int] = defaultdict(int)
        self.test_ids: set[str] = set()
        self.skipped_tests: dict[str, str] = {}
        self.test_durations: dict[str, float] = {}
        self.module_durations: dict[str, float] = defaultdict(float)

    def startTest(self, test):
        self._started = time.perf_counter()
        self.ran_by_module[module_of(test)] += 1
        self.test_ids.add(test.id())
        super().startTest(test)

    def stopTest(self, test):
        duration = time.perf_counter() - self._started
        self.test_durations[test.id()] = duration
        self.module_durations[module_of(test)] += duration
        super().stopTest(test)

    def addSkip(self, test, reason):
        self.skipped_by_module[module_of(test)] += 1
        self.skipped_tests[test.id()] = reason
        super().addSkip(test, reason)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--environment", choices=("all", "shared", "ap"), default="all",
                        help="Public execution partition; shared and ap are disjoint")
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
    args = parser.parse_args(argv)

    if args.environment != "all" and args.tier != "public":
        parser.error("--environment shared/ap requires --tier public")

    if args.summary_json:
        args.summary_json.parent.mkdir(parents=True, exist_ok=True)
        # Invalidate a prior success before any input check or collection can fail.
        args.summary_json.write_text(json.dumps({"format": "bb-test-summary-v1",
                                                "passed": False, "phase": "preflight"}) + "\n",
                                     encoding="utf-8")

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

    from tools.test_tiers import preflight, select, select_environment
    try:
        preflight(Path(__file__).resolve().parents[1], args.tier)
    except (ValueError, OSError) as error:
        print(f"TEST INPUT PREFLIGHT: {error}", file=sys.stderr)
        return 2

    collection_started = time.perf_counter()
    loader = unittest.TestLoader()
    suite = loader.discover(args.start_dir, pattern=args.pattern, top_level_dir=args.top_level)
    if loader.errors:
        for error in loader.errors:
            print(error, file=sys.stderr)
        print("COLLECTION ERROR: a test module failed to import", file=sys.stderr)
        return 2

    try:
        suite, excluded = select(suite, args.tier)
        suite, environment_excluded = select_environment(suite, args.environment)
        collection_seconds = time.perf_counter() - collection_started
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    print(f"Selected {args.tier} tier; {len(excluded)} tests belong to the other tier")
    for test_id in excluded:
        print(f"  other-tier: {test_id}")
    print(f"Environment {args.environment}: {len(environment_excluded)} tests excluded; collection {collection_seconds:.3f}s")
    runner = unittest.TextTestRunner(verbosity=args.verbose, resultclass=CountingResult)
    result = runner.run(suite)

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

    print("  slowest tests:")
    for test_id, duration in sorted(result.test_durations.items(), key=lambda row: row[1], reverse=True)[:10]:
        print(f"    {duration:.3f}s {test_id}")

    if args.summary_json:
        summary = {
            "format": "bb-test-summary-v1", "phase": "completed",
            "passed": not problems, "tier": args.tier, "environment": args.environment,
            "collection_seconds": collection_seconds,
            "test_seconds": dict(sorted(result.test_durations.items())),
            "module_seconds": dict(sorted(result.module_durations.items())),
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
