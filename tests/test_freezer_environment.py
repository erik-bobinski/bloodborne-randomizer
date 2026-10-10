import importlib.util
import os
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("run_pyinstaller", Path(__file__).resolve().parents[1]
                                            / "packaging/run_pyinstaller.py")
freezer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(freezer)


class FreezerEnvironmentTests(unittest.TestCase):
    def test_windows_case_insensitivity_cannot_retain_ambient_overrides(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            env = {"SYSTEMROOT": str(root / "Windows"), "Path": "unrelated-native-tools",
                   "PATH": "other-tools", "PythonPath": "foreign-modules",
                   "pythonhome": "foreign-interpreter", "TEMP": "preserved"}
            result = freezer.build_environment(env, root / "python", root / "python")
            self.assertEqual("preserved", result["TEMP"])
            self.assertEqual(["PATH"], [k for k in result if k.upper() == "PATH"])
            self.assertFalse(any(k.upper() in ("PYTHONPATH", "PYTHONHOME") for k in result))
            paths = result["PATH"].split(os.pathsep)
            self.assertEqual(5, len(paths))
            self.assertEqual(str((root / "Windows/System32").resolve()), paths[-2])
            self.assertNotIn("unrelated-native-tools", result["PATH"])
            self.assertEqual("unrelated-native-tools", env["Path"])

    def test_virtual_environment_retains_both_selected_python_roots(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            result = freezer.build_environment({"SystemRoot": str(root / "Windows")},
                                               root / "venv", root / "base")
            self.assertEqual([str((root / path).resolve()) for path in
                              ("venv", "venv/DLLs", "venv/Scripts", "base", "base/DLLs",
                               "base/Scripts", "Windows/System32", "Windows")],
                             result["PATH"].split(os.pathsep))
