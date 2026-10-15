"""The pytest gate must fail for absent execution and waived tests."""
import contextlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import uuid

from tools import run_pytest_checks as gate


class PytestChecksGateTests(unittest.TestCase):
    def fixture(self, source="def test_required():\n    assert True\n", *, tier="public"):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        repository = Path(temporary.name)
        (repository / "tests").mkdir()
        (repository / "tools").mkdir()
        (repository / "research").mkdir()
        module = "test_pytest_gate_" + uuid.uuid4().hex
        path = repository / "tests" / (module + ".py")
        path.write_text(source, encoding="utf-8")
        rows = [{"nodeid": "tests/" + path.name + "::test_required", "tier": tier,
                 "environment": "shared", "minimum": 1}]
        (repository / "tools/pytest_test_selection.json").write_text(
            json.dumps({"format": "bb-pytest-selection-v1", "tests": rows}), encoding="utf-8")
        (repository / "research/private-inputs-manifest.json").write_text(
            json.dumps({"format": "bb-private-research-inputs-v1", "files": []}), encoding="utf-8")
        return repository, path, rows

    def execute(self, repository, rows):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            status = gate.execute(repository, rows)
        return status, output.getvalue()

    def test_registry_covers_all_functions_and_reviewed_dependency_counts(self):
        rows = gate.read_registry(gate.ROOT)
        self.assertEqual(31, len(rows))
        self.assertEqual(24, len(gate.select(rows, "public", "shared", [])))
        self.assertEqual(1, len(gate.select(rows, "public", "ap", [])))
        self.assertEqual(6, len(gate.select(rows, "private", "all", [])))
        self.assertEqual(15, len(gate.select(rows, "public", "shared", ["test_standalone_compatibility"])))

    def test_unregistered_module_is_refused_before_narrow_selection(self):
        repository, _, _ = self.fixture()
        (repository / "tests/test_unregistered.py").write_text("def test_new(): pass\n")
        with self.assertRaisesRegex(ValueError, "unregistered=.*test_unregistered"):
            gate.read_registry(repository)

    def test_stale_registry_and_duplicate_source_definitions_are_refused(self):
        repository, path, _ = self.fixture()
        path.write_text("def helper(): pass\n")
        with self.assertRaisesRegex(ValueError, "stale=.*test_required"):
            gate.read_registry(repository)
        path.write_text("def test_required(): pass\ndef test_required(): pass\n")
        with self.assertRaisesRegex(ValueError, "duplicate pytest function"):
            gate.read_registry(repository)

    def test_selected_functions_execute_without_rerunning_unittest_classes(self):
        repository, _, rows = self.fixture(
            "import unittest\ndef test_required(): assert True\n"
            "class HiddenUnittest(unittest.TestCase):\n"
            "    def test_must_not_run(self): self.fail('duplicate unittest execution')\n")
        status, output = self.execute(repository, rows)
        self.assertEqual(0, status, output)
        self.assertIn("collected 1, executed 1", output)

    def test_skip_is_not_success(self):
        repository, _, rows = self.fixture(
            "import pytest\ndef test_required(): pytest.skip('missing mandatory input')\n")
        status, output = self.execute(repository, rows)
        self.assertEqual(1, status)
        self.assertIn("zero skips/xfails", output)
        self.assertIn("executed 0", output)

    def test_xfail_is_not_success(self):
        repository, _, rows = self.fixture(
            "import pytest\n@pytest.mark.xfail(reason='known failure')\n"
            "def test_required(): assert False\n")
        status, output = self.execute(repository, rows)
        self.assertEqual(1, status)
        self.assertIn("zero skips/xfails", output)
        self.assertIn("executed 0", output)

    def test_disappearing_collection_cannot_satisfy_the_gate(self):
        repository, path, rows = self.fixture()
        path.write_text("def helper(): pass\n")
        status, output = self.execute(repository, rows)
        self.assertEqual(1, status)
        self.assertIn("collected 0, executed 0", output)

    def test_missing_private_corpus_fails_before_pytest(self):
        repository, _, _ = self.fixture(tier="private")
        subprocess.run(["git", "init", "--quiet", str(repository)], check=True)
        (repository / ".gitignore").write_text("/research/bb_inputs.db\n")
        (repository / "research/private-inputs-manifest.json").write_text(
            json.dumps({"format": "bb-private-research-inputs-v1", "files": [
                {"path": "research/bb_inputs.db", "size": 1, "sha256": "0" * 64}]}), encoding="utf-8")
        with patch.object(gate, "execute") as execute, contextlib.redirect_stderr(io.StringIO()):
            status = gate.main(["--tier", "private"], repository=repository)
        self.assertEqual(2, status)
        execute.assert_not_called()

    def test_missing_archipelago_options_cannot_pass_return_only_test(self):
        with patch.object(gate.importlib, "import_module", return_value=SimpleNamespace()):
            with self.assertRaisesRegex(ValueError, "BloodborneOptions is required"):
                gate.require_archipelago()
