"""Native diagnostics must cross the windowed Python subprocess boundary."""
import contextlib
import io
import subprocess
import sys
import unittest
from unittest.mock import patch
from tools.native_subprocess import run_native
import importlib.util
from pathlib import Path
spec = importlib.util.spec_from_file_location("native_regression_entry",
    Path(__file__).resolve().parents[1] / "packaging/standalone_entry.py")
entry = importlib.util.module_from_spec(spec)
spec.loader.exec_module(entry)
main = entry.main


class PackagedNativeRegressionTests(unittest.TestCase):
    def test_real_native_child_captures_and_replays_stdout_stderr(self):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            result = run_native([sys.executable, "-c",
                "import sys; print('native output'); print('native diagnostic', file=sys.stderr)"])
        self.assertEqual(result.returncode, 0)
        self.assertEqual(stdout.getvalue(), "native output\n")
        self.assertEqual(stderr.getvalue(), "native diagnostic\n")

    def test_real_refusal_replays_diagnostics_even_when_capture_requested(self):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), self.assertRaises(subprocess.CalledProcessError) as caught:
            run_native([sys.executable, "-c",
                "import sys; print('refusal', file=sys.stderr); sys.exit(23)"], capture_output=True)
        self.assertEqual(caught.exception.returncode, 23)
        self.assertIn("refusal", stderr.getvalue())
        self.assertIn("refusal", caught.exception.stderr)

    def test_frozen_hook_dispatches_production_probe(self):
        with patch("tools.packaged_native_probe.main", return_value=23) as probe:
            self.assertEqual(main(["--internal-gui-native-regression", "--refuse"]), 23)
        self.assertEqual(probe.call_args.args[0], ["--refuse"])


class PlayerBuildIdentityTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("native_regression_smoke",
            Path(__file__).resolve().parents[1] / "packaging/smoke_standalone_package.py")
        self.smoke = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.smoke)
        from tools.bb_enemizer.boss_selection import normalize_selection
        self.identity = {"seed": "Y9ETW-CXGXF", "options": {
            "items": {"include_dlc": True},
            "enemies": {"enabled": True, "rng_version": "slot-v2"},
            "bosses": {"enabled": True, "pool": "custom",
                       "bosses": list(normalize_selection(("preset:main",)))}}}

    def test_observed_matching_identity_passes(self):
        self.smoke.check_player_build_identity(self.identity)

    def test_wrong_seed_or_options_fail(self):
        import copy
        changes = [(None, "seed", "wrong-seed"), ("items", "enabled", False),
            ("items", "include_dlc", False), ("enemies", "enabled", False),
            ("enemies", "rng_version", "legacy-v1"), ("bosses", "enabled", False),
            ("bosses", "pool", "reviewed"), ("bosses", "bosses", ["cleric-beast"])]
        for category, key, value in changes:
            with self.subTest(category=category, key=key):
                identity = copy.deepcopy(self.identity)
                target = identity if category is None else identity["options"][category]
                target[key] = value
                with self.assertRaises(self.smoke.SmokeError):
                    self.smoke.check_player_build_identity(identity)

    def test_direct_script_helpers_import_from_outside_checkout(self):
        import json
        import tempfile
        script = Path(__file__).resolve().parents[1] / "packaging/smoke_standalone_package.py"
        code = ("import json,runpy,sys; namespace=runpy.run_path(sys.argv[1]); "
                "namespace['check_player_build_identity'](json.loads(sys.argv[2])); "
                "from tools.export_standalone_mod import validate_overlay")
        with tempfile.TemporaryDirectory() as cwd:
            result = subprocess.run([sys.executable, "-I", "-c", code, str(script),
                json.dumps(self.identity)], cwd=cwd, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
