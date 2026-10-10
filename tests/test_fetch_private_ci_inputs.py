import hashlib
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from tools import fetch_private_ci_inputs as fetcher


class PrivateCiFetchTests(unittest.TestCase):
    def test_missing_configuration_fails_before_network(self):
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaisesRegex(ValueError, "must be configured"):
                fetcher.fetch()

    def test_verified_archive_restores_only_manifested_file(self):
        payload = b"synthetic private fixture"
        with tempfile.TemporaryDirectory() as directory:
            manifest = Path(directory) / "manifest.json"
            manifest.write_text(json.dumps({"files": [{
                "path": "research/sample.bin", "size": len(payload),
                "sha256": hashlib.sha256(payload).hexdigest(),
            }]}), encoding="utf-8")
            stream = BytesIO()
            with zipfile.ZipFile(stream, "w") as archive:
                archive.writestr("research/sample.bin", payload)
            raw = stream.getvalue()
            config = {
                "BB_PRIVATE_INPUTS_ZIP_URL": "https://private.example.invalid/fixture.zip",
                "BB_PRIVATE_INPUTS_ZIP_SHA256": hashlib.sha256(raw).hexdigest(),
            }
            observed = []
            def observe(repository, source, path):
                observed.append((source / "research/sample.bin").read_bytes())
                return 1
            with (patch.dict("os.environ", config, clear=True),
                  patch.object(fetcher, "MANIFEST", manifest),
                  patch.object(fetcher, "ROOT", Path(directory)),
                  patch.object(fetcher, "build_opener") as opener,
                  patch.object(fetcher, "restore", side_effect=observe) as restore):
                opener.return_value.open.return_value = BytesIO(raw)
                self.assertEqual(fetcher.fetch(), 1)
                self.assertEqual(observed, [payload])
                restore.assert_called_once()

    def test_extra_archive_member_is_rejected(self):
        payload = b"synthetic private fixture"
        with tempfile.TemporaryDirectory() as directory:
            manifest = Path(directory) / "manifest.json"
            manifest.write_text(json.dumps({"files": [{
                "path": "research/sample.bin", "size": len(payload),
                "sha256": hashlib.sha256(payload).hexdigest(),
            }]}), encoding="utf-8")
            stream = BytesIO()
            with zipfile.ZipFile(stream, "w") as archive:
                archive.writestr("research/sample.bin", payload)
                archive.writestr("research/unreviewed.bin", b"other")
            raw = stream.getvalue()
            config = {
                "BB_PRIVATE_INPUTS_ZIP_URL": "https://private.example.invalid/fixture.zip",
                "BB_PRIVATE_INPUTS_ZIP_SHA256": hashlib.sha256(raw).hexdigest(),
            }
            with (patch.dict("os.environ", config, clear=True),
                  patch.object(fetcher, "MANIFEST", manifest),
                  patch.object(fetcher, "build_opener") as opener,
                  patch.object(fetcher, "restore") as restore):
                opener.return_value.open.return_value = BytesIO(raw)
                with self.assertRaisesRegex(ValueError, "manifest paths"):
                    fetcher.fetch()
                restore.assert_not_called()


if __name__ == "__main__":
    unittest.main()
