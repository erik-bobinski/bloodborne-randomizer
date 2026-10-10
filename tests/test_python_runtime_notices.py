import hashlib
import json
import importlib.util
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest


spec = importlib.util.spec_from_file_location("python_runtime_notices", Path(__file__).resolve().parents[1]
                                            / "packaging/python_runtime_notices.py")
notices = importlib.util.module_from_spec(spec)
spec.loader.exec_module(notices)


class PythonRuntimeNoticesTests(unittest.TestCase):
    def test_pinned_notices_reject_version_drift_tampering_and_missing_notices(self):
        for problem in ("version", "bytes", "empty", "missing-component"):
            with self.subTest(problem=problem), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                raw = b"authored fixture notice\r\n"
                (root / "LICENSE").write_bytes(raw)
                component = {"component": "OpenSSL", "version": "test", "notices": [
                    {"path": "LICENSE", "sha256": hashlib.sha256(raw).hexdigest()}]}
                versions = {"OpenSSL": "test"}
                if problem == "version":
                    versions["OpenSSL"] = "changed"
                elif problem == "bytes":
                    (root / "LICENSE").write_bytes(b"altered notice")
                elif problem == "empty":
                    component["notices"] = []
                else:
                    versions["Tcl"] = "test"
                (root / "provenance.json").write_text(json.dumps({
                    "format": "bb-pinned-runtime-notices-v1", "components": [component]}), encoding="utf-8")
                with self.assertRaises(ValueError):
                    notices.collect_pinned(root / "package", root, versions)
                self.assertFalse((root / "package").exists())

    def fixture(self, root):
        prefix = root / "python"
        tk = prefix / "tcl/tk8.6/license.terms"
        tk.parent.mkdir(parents=True)
        tk.write_bytes(b"Tk fixture\r\n")
        (prefix / "LICENSE.txt").write_bytes(b"Python fixture\r\n")
        copying = root / "pyinstaller.dist-info/licenses/COPYING.txt"
        copying.parent.mkdir(parents=True)
        copying.write_bytes(b"PyInstaller fixture with exception\r\n")
        distribution = SimpleNamespace(files=[Path("pyinstaller.dist-info/licenses/COPYING.txt")],
                                       locate_file=lambda path: root / path, version="test-version")
        return prefix, distribution, copying

    def test_copies_verbatim_notice_bytes_and_records_hashes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            prefix, distribution, copying = self.fixture(root)
            result = notices.collect(root / "package", prefix, distribution)
            expected = [(prefix / "LICENSE.txt").read_bytes(), copying.read_bytes(),
                        (prefix / "tcl/tk8.6/license.terms").read_bytes()]
            for row, raw in zip(result["notices"], expected):
                self.assertEqual(raw, (root / "package/licenses/python-runtime" / row["path"]).read_bytes())
                self.assertEqual(hashlib.sha256(raw).hexdigest(), row["sha256"])
            self.assertEqual("test-version", result["pyinstaller_version"])

    def test_missing_tk_notice_fails_before_writing_package(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            prefix, distribution, _ = self.fixture(root)
            (prefix / "tcl/tk8.6/license.terms").unlink()
            with self.assertRaisesRegex(ValueError, "Tk"):
                notices.collect(root / "package", prefix, distribution)
            self.assertFalse((root / "package").exists())

    def test_missing_distribution_exception_fails_before_writing_package(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            prefix, distribution, copying = self.fixture(root)
            copying.write_bytes(b"incomplete license fixture")
            with self.assertRaisesRegex(ValueError, "exception"):
                notices.collect(root / "package", prefix, distribution)
            self.assertFalse((root / "package").exists())
