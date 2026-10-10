from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools import run_private_validation as validation


def completed():
    return dict(format="bb-test-summary-v1", phase="completed", tier="private",
                passed=True, collected=784, skipped=38, failures=0, errors=0,
                gate_problem_count=0, unaccounted_skip_count=0)


class PrivateValidationTests(unittest.TestCase):
    def test_report_excludes_failure_text_paths_and_module_names(self):
        raw = dict(completed(), private_path="private/path", failure="original game text",
                   modules={"sensitive name": {"collected": 1}})
        result = validation.public_summary(raw, 0)
        self.assertTrue(result["passed"])
        self.assertEqual(set(result), set(validation.COUNTS) | {"format", "passed"})
        self.assertNotIn("original game text", json.dumps(result))

    def test_incomplete_malformed_and_failed_reports_cannot_pass(self):
        cases = [None, [], "private content", {}, dict(completed(), phase="preflight"), dict(completed(), tier="public"),
                 dict(completed(), collected=0), dict(completed(), failures=1),
                 dict(completed(), gate_problem_count=1), dict(completed(), passed="true"),
                 dict(completed(), collected="game content"), dict(completed(), errors=True)]
        for raw in cases:
            with self.subTest(raw=raw):
                self.assertFalse(validation.public_summary(raw, 0)["passed"])
        self.assertFalse(validation.public_summary(completed(), 1)["passed"])

    def test_private_directory_refuses_source_checkout(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaisesRegex(ValueError, "outside"):
                validation.private_directory(root / "build/evidence", root)
            self.assertFalse((root / "build").exists())

    def test_private_directory_refuses_other_git_checkout(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            subprocess.run(["git", "init", str(root)], check=True, capture_output=True)
            with self.assertRaisesRegex(ValueError, "Git repository"):
                validation.private_directory(root / "evidence", root / "different-source")
            self.assertFalse((root / "evidence").exists())

    def test_child_output_stays_private_and_changed_original_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            destination = root / "evidence"
            destination.mkdir()
            paths = {}
            for key in ("writer", "gameparam", "paramdef"):
                paths[key] = str(root / key)
                Path(paths[key]).write_bytes(b"authored test fixture")
            manifest = root / "inputs.json"
            manifest.write_text(json.dumps(paths), encoding="utf-8")

            def child(command, **kwargs):
                self.assertEqual(subprocess.STDOUT, kwargs["stderr"])
                kwargs["stdout"].write("PRIVATE GAME TEXT")
                summary = Path(command[command.index("--summary-json") + 1])
                summary.write_text(json.dumps(completed()), encoding="utf-8")
                Path(paths["gameparam"]).write_bytes(b"unexpected modification")
                return subprocess.CompletedProcess(command, 0)

            output = io.StringIO()
            with patch.object(validation, "private_directory", return_value=destination), \
                    patch.object(validation.subprocess, "run", side_effect=child), \
                    contextlib.redirect_stdout(output):
                self.assertFalse(validation.run(root, destination, manifest))
            self.assertNotIn("PRIVATE GAME TEXT", output.getvalue())
            self.assertIn("PRIVATE GAME TEXT", (destination / "private-tests.log").read_text())
            self.assertFalse(json.loads(output.getvalue())["originals_unchanged"])


if __name__ == "__main__":
    unittest.main()
