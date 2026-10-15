import contextlib
import io
import importlib.util
import subprocess
import sys
import unittest
from unittest.mock import patch
from pathlib import Path

from tools.native_subprocess import run_native

spec = importlib.util.spec_from_file_location(
    'standalone_entry_diagnostics', Path(__file__).resolve().parents[1] / 'packaging/standalone_entry.py')
standalone_entry = importlib.util.module_from_spec(spec)
spec.loader.exec_module(standalone_entry)


class NativeSubprocessTests(unittest.TestCase):
    def test_failed_nested_writer_reaches_entrypoint_output(self):
        command = [sys.executable, '-c',
                   "import sys; print('writer progress'); "
                   "print('writer failure details', file=sys.stderr); sys.exit(7)"]
        for capture in (False, True):
            with self.subTest(capture=capture):
                stdout, stderr = io.StringIO(), io.StringIO()
                # StringIO has no OS handle, as with redirected frozen streams.
                with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                    with patch.object(standalone_entry, 'main',
                                      side_effect=lambda _argv: run_native(command, capture_output=capture)):
                        self.assertEqual(2, standalone_entry.entrypoint([]))
                self.assertIn('writer progress', stdout.getvalue())
                self.assertIn('writer failure details', stderr.getvalue())
                self.assertIn('exit status 7', stderr.getvalue())

    def test_successful_pin_report_stays_available_for_json_parser(self):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            result = run_native([sys.executable, '-c', 'print("{\\"pins\\": []}")'],
                                capture_output=True)
        self.assertEqual('{"pins": []}\n', result.stdout)
        self.assertEqual('', stdout.getvalue())
        self.assertEqual('', stderr.getvalue())

    def test_successful_writer_output_is_replayed(self):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            run_native([sys.executable, '-c',
                        "import sys; print('done'); print('warning', file=sys.stderr)"])
        self.assertEqual('done\n', stdout.getvalue())
        self.assertEqual('warning\n', stderr.getvalue())


if __name__ == '__main__':
    unittest.main()
