"""Security and execution boundaries for the manually dispatched private tier."""
from pathlib import Path
import shlex
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]


class PrivateWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # BaseLoader keeps the GitHub Actions `on` key as text (YAML 1.1's
        # SafeLoader otherwise treats it as a boolean).
        cls.workflow = yaml.load(
            (ROOT / ".github/workflows/private-validation.yaml").read_text(encoding="utf-8"),
            Loader=yaml.BaseLoader,
        )
        cls.jobs = cls.workflow["jobs"]

    def test_only_explicit_dispatch_and_read_only_token(self):
        self.assertEqual({"workflow_dispatch"}, set(self.workflow["on"]))
        self.assertEqual({"contents": "read"}, self.workflow["permissions"])
        for job in self.jobs.values():
            self.assertNotIn("if", job)  # Missing corpus must fail, never skip.
            self.assertNotIn("continue-on-error", job)
            for step in job["steps"]:
                self.assertNotIn("continue-on-error", step)

    def test_only_trusted_provisioned_runners(self):
        self.assertEqual(
            ["self-hosted", "linux", "bloodborne-research"], self.jobs["research"]["runs-on"])
        self.assertEqual(
            ["self-hosted", "Windows", "X64", "bloodborne-validation"],
            self.jobs["suppression-binder"]["runs-on"])
        for job in self.jobs.values():
            self.assertTrue(job["environment"].startswith("bloodborne-private-"))
            self.assertEqual("${{ vars.BB_PRIVATE_INPUTS_ROOT }}", job["env"]["BB_PRIVATE_INPUTS_ROOT"])

    def test_each_job_verifies_corpus_before_reading_it(self):
        for job in self.jobs.values():
            commands = [step.get("run", "") for step in job["steps"]]
            restore = next(i for i, command in enumerate(commands)
                           if "tools/restore_private_inputs.py --source" in command)
            first_read = next(i for i, command in enumerate(commands)
                              if "tools/bb_inputs.py" in command)
            self.assertLess(restore, first_read)
            self.assertIn("BB_PRIVATE_INPUTS_ROOT is required", commands[restore])

    def test_private_test_gate_and_regeneration_are_required(self):
        steps = self.jobs["research"]["steps"]
        gate = next(step for step in steps if "tools/run_tests.py" in step.get("run", ""))
        self.assertEqual("_ap", gate["working-directory"])
        self.assertEqual(
            ["python", "tools/run_tests.py", "--tier", "private", "--expect-file",
             "tests/expected_counts_private.tsv"], shlex.split(gate["run"]))
        self.assertIn("BB_STANDALONE_WRITER_INPUTS", gate["env"])
        commands = "\n".join(step.get("run", "") for step in steps)
        for required in (
            "python tools/bb_inputs.py --verify", "python tools/bb_inputs.py --check-coverage",
            "python tools/apply_vanilla_suppression.py --check",
            "python tools/audit_slice3_witnesses.py --check",
            "python tools/mine_param_joins.py", "git diff --exit-code -- research/joined",
            "python tools/build_standalone_enemy_data.py --check",
            "python _ap/tools/restore_private_inputs.py --source",
            "python tools/run_pytest_checks.py --tier private",
        ):
            self.assertIn(required, commands)

    def test_no_private_artifacts_or_caches_leave_runner(self):
        # Only setup and checkout actions are allowed. New publishing/caching
        # actions require an explicit review of this regression boundary.
        allowed_actions = {"actions/checkout@v4", "actions/setup-python@v5", "actions/setup-dotnet@v4"}
        for job in self.jobs.values():
            for step in job["steps"]:
                if "uses" in step:
                    self.assertIn(step["uses"], allowed_actions)
                command = step.get("run", "")
                self.assertNotIn("gh release", command)
                self.assertNotIn("gh api", command)
