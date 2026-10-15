"""Private regression output must never become a downloadable CI artifact."""
from pathlib import Path
import unittest

import yaml


ROOT = next(path for path in Path(__file__).resolve().parents
            if (path / ".github/workflows/tests.yaml").is_file())


class PrivateArtifactBoundaryTests(unittest.TestCase):
    def test_binder_regression_retained_without_artifact_publication(self):
        jobs = yaml.safe_load((ROOT / ".github/workflows/tests.yaml").read_text(
            encoding="utf-8"))["jobs"]
        private = yaml.safe_load((ROOT / ".github/workflows/private-validation.yaml").read_text(encoding="utf-8"))["jobs"]
        steps = private["suppression-binder"]["steps"]
        commands = "\n".join(step.get("run", "") for step in steps)
        self.assertIn("foreach ($n in 1, 2)", commands)
        self.assertIn("binder output is not reproducible", commands)
        self.assertIn("check_suppression_plan_pin.py", commands)
        self.assertGreater(len(steps), 0)
        for step in steps:
            self.assertNotIn("upload-artifact", step.get("uses", ""))
        for job_name in ("launcher-package", "standalone-package"):
            self.assertIn("source-compliance", jobs[job_name]["needs"])
        self.assertNotIn("suppression-binder", jobs)
        self.assertIn("self-hosted", private["suppression-binder"]["runs-on"])

    def test_player_package_does_not_consume_a_regression_binder(self):
        jobs = yaml.safe_load((ROOT / ".github/workflows/tests.yaml").read_text(
            encoding="utf-8"))["jobs"]
        steps = jobs["launcher-package"]["steps"]
        commands = "\n".join(step.get("run", "") for step in steps)
        self.assertIn("./packaging/build_launcher.ps1", commands)
        self.assertNotIn("-SuppressionBuild", commands)
        self.assertGreater(len(steps), 0)
        for step in steps:
            self.assertNotIn("download-artifact", step.get("uses", ""))


if __name__ == "__main__":
    unittest.main()
