"""Refusal checks for published fork source and its extraction boundary."""
import hashlib
import importlib.util
import json
import tempfile
import sys
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'packaging'))


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'packaging' / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fork_source = load('fork_source')
unpacker = load('unpack_fork_source')
finalizer = load('finalize_fork_candidate')


class ForkSourceBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.source = self.root / 'source'
        self.source.mkdir()
        self.binary = self.root / 'launcher.exe'
        self.binary.write_bytes(b'fixture binary')

    def archive(self, name='main.cpp', body=b'int main() {}'):
        archive = self.source / 'bblauncher-source.zip'
        info = zipfile.ZipInfo(name)
        info.external_attr = 0o100644 << 16
        with zipfile.ZipFile(archive, 'w') as output:
            output.writestr(info, body)
        receipt = {'binary_sha256': fork_source.sha(self.binary),
                   'source_archive_sha256': fork_source.sha(archive), 'helpers': {},
                   'files': [{'path': name, 'sha256': hashlib.sha256(body).hexdigest(), 'mode': oct(0o100644)}]}
        (self.source / 'SOURCE-RECEIPT.json').write_text(json.dumps(receipt))

    def test_binary_substitution_is_refused(self):
        self.archive()
        fork_source.verify(self.source, self.binary)
        self.binary.write_bytes(b'a different build')
        with self.assertRaisesRegex(ValueError, 'mismatch'):
            fork_source.verify(self.source, self.binary)

    def test_archive_substitution_is_refused(self):
        self.archive()
        with (self.source / 'bblauncher-source.zip').open('ab') as stream:
            stream.write(b'changed')
        with self.assertRaisesRegex(ValueError, 'mismatch'):
            fork_source.verify(self.source, self.binary)

    def test_extraction_refuses_parent_escape_even_with_matching_receipt(self):
        self.archive('../outside.txt')
        with self.assertRaisesRegex(ValueError, 'Unsafe'):
            unpacker.unpack(self.source, self.root / 'extracted')
        self.assertFalse((self.root / 'outside.txt').exists())

    def test_extraction_refuses_existing_destination(self):
        self.archive()
        destination = self.root / 'existing'
        destination.mkdir()
        marker = destination / 'keep.txt'
        marker.write_text('keep')
        with self.assertRaisesRegex(ValueError, 'new destination'):
            unpacker.unpack(self.source, destination)
        self.assertEqual('keep', marker.read_text())

    def test_finalizer_requires_explicit_unsigned_mode(self):
        with self.assertRaisesRegex(ValueError, 'explicit --unsigned'):
            finalizer.finalize(self.root, self.root / 'output')

    def test_finalizer_refuses_added_unreviewed_files(self):
        manifest = {'format': 'bb-ap-fork-candidate-v1', 'release_version': '0.2.0-test', 'files': []}
        (self.source / 'candidate-manifest.json').write_text(json.dumps(manifest))
        (self.source / 'unexpected.txt').write_text('unreviewed contents')
        with self.assertRaisesRegex(ValueError, 'Package files changed'):
            finalizer.finalize(self.source, self.root / 'output', unsigned=True)
        self.assertFalse((self.root / 'output').exists())


if __name__ == '__main__':
    unittest.main()
