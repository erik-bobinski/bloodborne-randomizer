"""The isolated runner must keep the existing suite's coverage guarantees."""

import contextlib
import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools import run_tests


class IsolatedRunnerTests(unittest.TestCase):
    def _run(self, modules, ledger, pytest_modules=(), tier="all"):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, source in modules.items():
                (root / f"test_{name}.py").write_text(source, encoding="utf-8")
            ledger_path = root / "ledger.tsv"
            ledger_path.write_text(ledger, encoding="utf-8")
            output, error = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(error):
                status = run_tests.main([
                    "--isolate-modules", "--start-dir", str(root),
                    "--top-level", str(root), "--expect-file", str(ledger_path),
                    "--tier", tier,
                    *(argument for name in pytest_modules
                      for argument in ("--pytest-module", name)),
                ])
            pids = [int(p.read_text()) for p in sorted(root.glob("*.pid"))]
            return status, output.getvalue(), error.getvalue(), pids

    def test_combines_modules_but_each_uses_a_fresh_process(self):
        source = (
            "import os\nfrom pathlib import Path\nimport unittest\n"
            "Path(__file__).with_suffix('.pid').write_text(str(os.getpid()))\n"
            "class Check(unittest.TestCase):\n"
            "    def test_ok(self): pass\n"
        )
        status, output, error, pids = self._run(
            {"first": source, "second": source},
            "total 2\nmodule test_first 1\nmodule test_second 1\nmax_skips 0\n",
        )
        self.assertEqual(0, status, error)
        self.assertEqual(2, len(set(pids)))
        self.assertIn("collected 2 tests", output)

    def test_missing_module_fails_original_ledger(self):
        status, _, error, _ = self._run(
            {"first": "import unittest\nclass Check(unittest.TestCase):\n    def test_ok(self): pass\n"},
            "total 2\nmodule test_first 1\nmodule test_missing 1\n",
        )
        self.assertEqual(1, status)
        self.assertIn("test_missing contributed 0 executed tests", error)

    def test_public_isolation_counts_only_public_tests_and_named_private_exclusions(self):
        mixed = (
            "import unittest\nfrom tools.test_tiers import private_inputs\n"
            "class Check(unittest.TestCase):\n"
            "    def test_public(self): pass\n"
            "    @private_inputs\n"
            "    def test_private(self): pass\n"
        )
        private = (
            "import unittest\nfrom tools.test_tiers import private_inputs\n"
            "@private_inputs\nclass Check(unittest.TestCase):\n"
            "    def test_private(self): pass\n"
        )
        status, output, error, _ = self._run(
            {"mixed": mixed, "private": private},
            "total 1\nno_skip_module test_mixed 1\nmax_skips 0\n", tier="public",
        )
        self.assertEqual(0, status, error)
        self.assertIn("collected 1 tests, 0 skipped", output)

    def test_failure_and_unaccounted_skip_both_fail(self):
        source = (
            "import unittest\nclass Check(unittest.TestCase):\n"
            "    def test_bad(self): self.fail('synthetic failure')\n"
            "    @unittest.skip('synthetic skip')\n"
            "    def test_skip(self): pass\n"
        )
        status, _, error, _ = self._run(
            {"bad": source}, "total 2\nmax_skips 0\n",
        )
        self.assertEqual(1, status)
        self.assertIn("tests failed", error)
        self.assertIn("1 unaccounted skipped", error)

    def test_empty_module_fails_even_if_total_floor_has_slack(self):
        status, _, error, _ = self._run(
            {
                "first": "import unittest\nclass Check(unittest.TestCase):\n    def test_ok(self): pass\n",
                "empty": "# A test file accidentally lost all its tests.\n",
            },
            "total 1\nmodule test_first 1\n",
        )
        self.assertEqual(1, status)
        self.assertIn("test_empty.py: test count does not equal", error)

    def test_rejects_partial_or_wrong_module_report(self):
        report = {
            "testsRun": 2,
            "test_ids": ["test_first.Check.test_ok"],
            "ran_by_module": {"test_first": 2},
            "skipped_tests": {},
            "skipped_by_module": {},
        }
        self.assertIsNotNone(run_tests.check_child_report(report, "test_first"))
        report["testsRun"] = 1
        self.assertIsNotNone(run_tests.check_child_report(report, "test_second"))

    def test_imported_testcase_counts_are_preserved(self):
        report = {
            "testsRun": 2,
            "test_ids": [
                "test_second.Check.test_own",
                "tests.test_first.Check.test_imported",
            ],
            "ran_by_module": {"test_second": 1, "test_first": 1},
            "skipped_tests": {},
            "skipped_by_module": {},
        }
        self.assertIsNone(run_tests.check_child_report(report, "test_second"))

    def test_imported_testcase_runs_twice_like_original_discovery(self):
        first = (
            "import unittest\nclass First(unittest.TestCase):\n"
            "    def test_first(self): pass\n"
        )
        second = (
            "from test_first import First\nimport unittest\n"
            "class Second(unittest.TestCase):\n"
            "    def test_second(self): pass\n"
        )
        status, output, error, _ = self._run(
            {"first": first, "second": second},
            "total 3\nmodule test_first 2\nmodule test_second 1\n",
        )
        self.assertEqual(0, status, error)
        self.assertIn("collected 3 tests", output)

    def test_package_top_level_keeps_qualified_test_ids(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            tests_dir = root / "tests"
            tests_dir.mkdir()
            (tests_dir / "__init__.py").write_text("", encoding="utf-8")
            (tests_dir / "test_first.py").write_text(
                "import unittest\nclass Check(unittest.TestCase):\n    def test_ok(self): pass\n",
                encoding="utf-8",
            )
            ledger = root / "ledger.tsv"
            ledger.write_text("total 1\nmodule test_first 1\n", encoding="utf-8")
            output, error = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(error):
                status = run_tests.main([
                    "--isolate-modules", "--start-dir", str(tests_dir),
                    "--top-level", str(root), "--expect-file", str(ledger),
                ])
            self.assertEqual(0, status, error.getvalue())
            self.assertIn("collected 1 tests", output.getvalue())

    def test_timeout_is_a_failed_module(self):
        with mock.patch.object(
            run_tests.subprocess, "run",
            side_effect=subprocess.TimeoutExpired(["python"], 900),
        ):
            status, _, error, _ = self._run(
                {"first": "import unittest\nclass Check(unittest.TestCase):\n    def test_ok(self): pass\n"},
                "total 1\n",
            )
        self.assertEqual(1, status)
        self.assertIn("test_first.py exceeded", error)

    def test_killed_child_without_report_fails(self):
        with mock.patch.object(
            run_tests.subprocess, "run",
            return_value=subprocess.CompletedProcess(["python"], 137),
        ):
            status, _, error, _ = self._run(
                {"first": "import unittest\nclass Check(unittest.TestCase):\n    def test_ok(self): pass\n"},
                "total 1\n",
            )
        self.assertEqual(1, status)
        self.assertIn("test_first.py produced no result (exit 137)", error)

    def test_allowed_skip_still_fails_no_skip_module(self):
        source = (
            "import unittest\nclass Check(unittest.TestCase):\n"
            "    @unittest.skip('optional fixture')\n"
            "    def test_optional(self): pass\n"
            "    def test_ok(self): pass\n"
        )
        status, _, error, _ = self._run(
            {"first": source},
            "total 2\nmax_skips 0\n"
            "allow_skip test_first.Check.test_optional\n"
            "no_skip_module test_first 1\n",
        )
        self.assertEqual(1, status)
        self.assertIn("test_first is AP-required but skipped 1 test", error)

    def test_explicit_pytest_module_is_outside_unittest_ledger(self):
        status, output, error, _ = self._run(
            {
                "first": "import unittest\nclass Check(unittest.TestCase):\n    def test_ok(self): pass\n",
                "enemy_drops": "def test_pytest_case(): assert True\n",
            },
            "total 1\nmodule test_first 1\nmax_skips 0\n",
            pytest_modules=("test_enemy_drops.py",),
        )
        self.assertEqual(0, status, error)
        self.assertIn("collected 1 tests", output)

    def test_required_pytest_module_cannot_disappear(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "test_first.py").write_text(
                "import unittest\nclass Check(unittest.TestCase):\n    def test_ok(self): pass\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "required pytest modules missing"):
                run_tests.run_isolated(str(root), None, 1, {"test_enemy_drops.py"})

    def test_unrelated_module_cannot_be_excluded(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as error:
                run_tests.main([
                    "--isolate-modules", "--pytest-module", "test_first.py",
                ])
        self.assertEqual(2, error.exception.code)

    def test_pytest_module_requires_isolated_mode(self):
        error = io.StringIO()
        with contextlib.redirect_stderr(error):
            status = run_tests.main(["--pytest-module", "test_enemy_drops.py"])
        self.assertEqual(2, status)
        self.assertIn("requires --isolate-modules", error.getvalue())


if __name__ == "__main__":
    unittest.main()
