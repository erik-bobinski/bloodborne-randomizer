"""The release proof must authenticate the actual candidate, not another run."""
import importlib.util
import json
import subprocess
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import yaml

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("candidate_validation", ROOT / "packaging/validate_standalone_candidate.py")
candidate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(candidate)
tag_spec = importlib.util.spec_from_file_location("check_release_tag", ROOT / "packaging/check_release_tag.py")
tag_check = importlib.util.module_from_spec(tag_spec)
tag_spec.loader.exec_module(tag_check)


class CandidateProofTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.archive = self.root / "candidate.zip"
        self.report = self.root / "proof.json"
        self.revision = "a" * 40
        self.manifest = {"revision": self.revision, "product_version": "1.2.3", "dirty_worktree": False}
        self.write_archive()
        self.proof = {"format": candidate.FORMAT, "passed": True,
                      "archive_sha256": candidate.digest(self.archive), "revision": self.revision,
                      "version": "1.2.3", "serial": "CUSA00900", "app_version": "01.09",
                      "executable": "BloodborneRandomizerGUI.exe", "gui_native_regression": True,
                      "full_generation": True, "seed": "Y9ETW-CXGXF", "runtime_validated": False,
                      "verified_game_files": 2}
        self.write_report()

    def write_archive(self):
        with zipfile.ZipFile(self.archive, "w") as target:
            target.writestr("BloodborneStandaloneRandomizer/package-manifest.json", json.dumps(self.manifest))

    def write_report(self):
        self.report.write_text(json.dumps(self.proof))

    def verify(self):
        return candidate.verify_report(self.archive, self.report, self.revision, "1.2.3")

    def test_exact_archive_proof_passes_and_changed_archive_fails(self):
        self.assertTrue(self.verify()["passed"])
        with zipfile.ZipFile(self.archive, "a") as target:
            target.writestr("BloodborneStandaloneRandomizer/changed.txt", "different bytes")
        with self.assertRaisesRegex(ValueError, "archive_sha256"):
            self.verify()

    def test_missing_failed_or_incomplete_evidence_cannot_publish(self):
        for field, invalid in (("passed", False), ("revision", "b" * 40),
                               ("executable", "BloodborneRandomizer.exe"),
                               ("full_generation", False), ("gui_native_regression", False),
                               ("verified_game_files", 0), ("serial", "CUSA03173"),
                               ("seed", "another-seed"), ("passed", 1)):
            with self.subTest(field=field, invalid=invalid):
                original = self.proof[field]
                self.proof[field] = invalid
                self.write_report()
                with self.assertRaises(ValueError):
                    self.verify()
                self.proof[field] = original
        self.report.unlink()
        with self.assertRaises(FileNotFoundError):
            self.verify()

    def test_dirty_or_wrong_revision_manifest_is_rejected(self):
        for field, invalid in (("dirty_worktree", True), ("revision", "b" * 40),
                               ("product_version", "1.2.4")):
            with self.subTest(field=field):
                original = self.manifest[field]
                self.manifest[field] = invalid
                self.write_archive()
                with self.assertRaises(ValueError):
                    self.verify()
                self.manifest[field] = original

    def test_new_validation_invalidates_old_success_before_failure(self):
        with self.assertRaises(ValueError):
            candidate.validate(self.archive, self.report, self.revision, "1.2.3",
                               self.root / "missing-game", self.root / "missing-fixture", self.root / "work")
        self.assertIs(json.loads(self.report.read_text())["passed"], False)

    def test_zip_traversal_and_duplicates_are_rejected(self):
        for name in ("../outside", "BloodborneStandaloneRandomizer/../../outside",
                     "BloodborneStandaloneRandomizer/PACKAGE-MANIFEST.JSON"):
            self.write_archive()
            with zipfile.ZipFile(self.archive, "a") as target:
                target.writestr(name, "bad")
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "unsafe or duplicate"):
                candidate.check_manifest(self.archive, self.revision, "1.2.3")


class ReleaseGateTests(unittest.TestCase):
    def test_tag_check_distinguishes_absence_movement_and_network_failure(self):
        ref, sha = "refs/tags/standalone-v1.2.3", "a" * 40
        for code, output, allowed in ((0, f"{sha}\t{ref}\n", True),
                                      (0, f"{'b' * 40}\t{ref}\n{sha}\t{ref}^{{}}\n", True),
                                      (2, "", True), (128, "", False),
                                      (0, f"{'b' * 40}\t{ref}\n", False), (0, "", False)):
            with self.subTest(code=code, output=output), patch.object(tag_check.subprocess, "run",
                    return_value=subprocess.CompletedProcess(["git"], code, output, "error")):
                if allowed:
                    tag_check.check_tag("origin", "standalone-v1.2.3", sha)
                else:
                    with self.assertRaises((ValueError, subprocess.CalledProcessError)):
                        tag_check.check_tag("origin", "standalone-v1.2.3", sha)

    def test_publication_requires_generation_and_rechecks_exact_archive(self):
        workflow = yaml.load((ROOT / ".github/workflows/standalone-release.yaml").read_text(), Loader=yaml.BaseLoader)
        jobs = workflow["jobs"]
        publisher = jobs["publish"]
        self.assertEqual(["package", "validate-gui-generation"], publisher["needs"])
        self.assertNotIn("if", publisher)
        validation = jobs["validate-gui-generation"]
        self.assertEqual("package", validation["needs"])
        self.assertNotIn("if", validation)
        self.assertNotIn("continue-on-error", validation)
        steps = publisher["steps"]
        verify = next(i for i, step in enumerate(steps) if "--verify-only" in step.get("run", ""))
        for name, job in jobs.items():
            for i, step in enumerate(job["steps"]):
                command = step.get("run", "")
                if "gh release create" in command or "gh release upload" in command or "gh release edit" in command:
                    self.assertEqual("publish", name)
                    self.assertGreater(i, verify)
        full = next(step for step in validation["steps"] if "--game-root" in step.get("run", ""))
        self.assertNotIn("if", full)
        self.assertNotIn("continue-on-error", full)
        uploads = [step["with"]["path"] for step in validation["steps"]
                   if step.get("uses", "").startswith("actions/upload-artifact@")]
        self.assertEqual(["work/candidate-validation.json"], uploads)
