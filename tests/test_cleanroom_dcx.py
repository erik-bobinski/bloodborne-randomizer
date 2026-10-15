"""Synthetic DCX integrity controls; no game files are needed."""
import importlib.util
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib


PROBE = Path(__file__).resolve().parents[1] / "tools/cleanroom/dcx/dcx_probe.py"
spec = importlib.util.spec_from_file_location("dcx_probe", PROBE)
dcx = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dcx)


def wrapped(payload, usize, template=dcx.COMMON):
    return template + struct.pack(">II", usize, len(payload)) + dcx.TAIL + payload


def run_probe(folder):
    return subprocess.run([sys.executable, "-I", str(PROBE), "--dir", str(folder)],
                          capture_output=True, text=True)


class CleanroomDcxTests(unittest.TestCase):
    def test_valid_stream(self):
        for name, template in [("common", dcx.COMMON), ("alt", dcx.ALT)]:
            for body_name, body in [("empty", b""), ("small", b"synthetic body"),
                                    ("large", b"x" * 2000000)]:
                with self.subTest(template=name, body=body_name), tempfile.TemporaryDirectory() as folder:
                    path = Path(folder)
                    (path / "valid.dcx").write_bytes(wrapped(zlib.compress(body, 9), len(body), template))
                    result = run_probe(path)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertIn("ok one complete zlib stream", result.stdout)

    def test_malformed_stream(self):
        cases = ["prefix_only", "truncated", "checksum", "wrong_size", "too_small",
                 "extra_stream", "extra_bytes", "outside_payload", "short_header", "unsupported"]
        for case in cases:
            with self.subTest(case=case), tempfile.TemporaryDirectory() as folder:
                body = b"synthetic body" * 100
                payload = zlib.compress(body, 9)
                usize = len(body)
                if case == "prefix_only":
                    payload, usize = b"\x78\xda", 999
                elif case == "truncated":
                    payload = payload[:-1]
                elif case == "checksum":
                    payload = payload[:-1] + bytes([payload[-1] ^ 1])
                elif case == "wrong_size":
                    usize += 1
                elif case == "too_small":
                    usize -= 1
                elif case == "extra_stream":
                    payload += zlib.compress(b"another stream", 9)
                elif case == "extra_bytes":
                    payload += b"junk"
                data = wrapped(payload, usize)
                if case == "outside_payload":
                    data += b"junk"
                elif case == "short_header":
                    data = b"DCX\0"
                elif case == "unsupported":
                    data = b"unsupported compression format"
                path = Path(folder)
                (path / "bad.dcx").write_bytes(data)
                result = run_probe(path)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn("FAIL", result.stdout)
                self.assertNotIn("Traceback", result.stderr)

    def test_empty_or_missing_input(self):
        for missing in [False, True]:
            with self.subTest(missing=missing), tempfile.TemporaryDirectory() as folder:
                path = Path(folder)
                result = run_probe(path / "missing" if missing else path)
                self.assertEqual(result.returncode, 1)
                self.assertIn("FAIL", result.stdout)


if __name__ == "__main__":
    unittest.main()
