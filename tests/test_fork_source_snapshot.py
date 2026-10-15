"""Source recovery must bind every compiled file and the resulting binary."""
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile


_spec = importlib.util.spec_from_file_location('fork_source', Path(__file__).parents[1] / 'packaging/fork_source.py')
fork_source = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fork_source)


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'source'
        self.source.mkdir()
        (self.source / 'main.cpp').write_text('int main() { return 0; }\n')
        self.archive = self.root / 'source.zip'
        with zipfile.ZipFile(self.archive, 'w') as archive:
            archive.write(self.source / 'main.cpp', 'main.cpp')
        self.lock = {'revision': 'a' * 40, 'sha256': fork_source.sha(self.archive),
                     'bytes': self.archive.stat().st_size, 'repositories': []}
        self.mock = patch.object(fork_source, 'snapshot_lock', return_value=self.lock)
        self.mock.start()
        self.addCleanup(self.mock.stop)

    def test_changed_archive_and_changed_or_added_source_are_rejected(self):
        self.assertEqual(self.lock, fork_source.verify_snapshot(self.source, self.archive))
        (self.source / 'main.cpp').write_text('modified')
        with self.assertRaisesRegex(ValueError, 'source changed'):
            fork_source.verify_snapshot(self.source, self.archive)
        with zipfile.ZipFile(self.archive) as archive:
            (self.source / 'main.cpp').write_bytes(archive.read('main.cpp'))
        (self.source / 'injected.cpp').write_text('injected')
        with self.assertRaisesRegex(ValueError, 'unexpected source files'):
            fork_source.verify_snapshot(self.source, self.archive)
        self.archive.write_bytes(self.archive.read_bytes() + b'extra')
        with self.assertRaisesRegex(ValueError, 'hash/size mismatch'):
            fork_source.verify_snapshot(self.source, self.archive)

    def test_export_rejects_a_different_binary_and_preserves_the_reviewed_archive(self):
        binary = self.root / 'launcher.exe'
        binary.write_bytes(b'compiled launcher')
        fork_source.record_snapshot_build(self.source, self.archive, binary)
        binary.write_bytes(b'replaced launcher')
        with self.assertRaisesRegex(ValueError, 'binary/build receipt mismatch'):
            fork_source.export_snapshot(self.source, self.archive, binary, self.root / 'bad')
        binary.write_bytes(b'compiled launcher')
        receipt = fork_source.export_snapshot(self.source, self.archive, binary, self.root / 'package')
        self.assertEqual(self.archive.read_bytes(), (self.root / 'package/bblauncher-source.zip').read_bytes())
        self.assertEqual('reviewed-source-snapshot', receipt['source_origin'])
        fork_source.verify(self.root / 'package', binary)


if __name__ == '__main__':
    unittest.main()
