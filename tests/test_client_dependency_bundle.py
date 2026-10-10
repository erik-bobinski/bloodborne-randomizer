import importlib.util
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location('client_bundle', Path(__file__).resolve().parents[1]/'packaging/client_dependency_bundle.py')
bundle = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bundle)


class ClientDependencyBundleTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.repository = self.root/'repo'
        self.repository.mkdir()
        self.cache = self.root/'registry/src/index/demo-1.0.0'
        self.cache.mkdir(parents=True)
        self.archive = self.root/'registry/cache/index/demo-1.0.0.crate'
        self.archive.parent.mkdir(parents=True)
        with tarfile.open(self.archive, 'w:gz') as archive:
            for name, data in [('LICENSE', b'original notice'), ('src/lib.rs', b'pub fn example() {}')]:
                entry = tarfile.TarInfo('demo-1.0.0/'+name)
                entry.size = len(data)
                archive.addfile(entry, io.BytesIO(data))
                path = self.cache/name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
        self.source = 'registry+https://github.com/rust-lang/crates.io-index'
        (self.repository/'Cargo.lock').write_text(
            'version = 4\n[[package]]\nname = "demo"\nversion = "1.0.0"\n'
            f'source = "{self.source}"\nchecksum = "{bundle.digest(self.archive)}"\n')
        self.metadata = self.root/'metadata.json'
        self.metadata.write_text(json.dumps({'packages': [{'id': 'demo-id', 'name': 'demo',
            'version': '1.0.0', 'source': self.source, 'license': 'MIT',
            'manifest_path': str(self.cache/'Cargo.toml')}]}))
        self.messages = self.root/'messages.jsonl'
        self.messages.write_text(json.dumps({'reason': 'compiler-artifact', 'package_id': 'demo-id', 'target': {'name': 'bb-ap-client'}, 'executable': str(self.root/'client.exe')})+'\n'+
                                 json.dumps({'reason': 'build-finished', 'success': True})+'\n')
        self.binary = self.root/'client.exe'
        self.binary.write_bytes(b'built client')
        self.receipt = self.root/'build-receipt.json'
        self.receipt.write_text(json.dumps({'client_revision': 'revision', 'compiled_package_ids': ['demo-id'],
                                           'binary': str(self.binary), 'sha256': bundle.digest(self.binary)}))
        self.materials = self.root/'materials'
        self.materials.mkdir()

    def collect(self):
        with patch.object(bundle, 'MATERIALS', self.materials), \
                patch.object(bundle.subprocess, 'check_output', return_value='revision\n'), \
                patch.object(bundle.subprocess, 'run'):
            return bundle.collect(self.repository, self.metadata, self.messages, self.receipt, self.root/'output')

    def test_original_sources_and_notices_are_preserved(self):
        result = self.collect()
        self.assertEqual(len(result['packages']), 1)
        self.assertEqual((self.root/'output/notices/demo-1.0.0/LICENSE').read_bytes(), b'original notice')
        self.assertEqual(bundle.digest(self.root/'output/sources/registry/demo-1.0.0.crate'), bundle.digest(self.archive))

    def test_mismatched_rust_notices_are_refused(self):
        directory = self.materials/'rust-standard-library'
        directory.mkdir()
        (directory/'provenance.json').write_text(json.dumps({
            'rustc_verbose': 'a different compiler', 'notice_files': {}}))
        with self.assertRaisesRegex(ValueError, 'compiler differs'):
            self.collect()

    def test_changed_rust_notices_are_refused(self):
        directory = self.materials/'rust-standard-library'
        directory.mkdir()
        receipt = json.loads(self.receipt.read_text())
        receipt['rustc_verbose'] = 'pinned compiler'
        self.receipt.write_text(json.dumps(receipt))
        notice = directory/'COPYRIGHT-library.html'
        notice.write_bytes(b'original copyright')
        (directory/'provenance.json').write_text(json.dumps({
            'rustc_verbose': 'pinned compiler',
            'notice_files': {notice.name: bundle.digest(notice)}}))
        notice.write_bytes(b'changed copyright')
        with self.assertRaisesRegex(ValueError, 'notice changed'):
            self.collect()

    def test_changed_binary_is_refused(self):
        self.collect()
        self.binary.write_bytes(b'different client')
        with self.assertRaisesRegex(ValueError, 'Client binary differs'):
            bundle.verify(self.root/'output', self.binary)

    def test_changed_notice_and_added_material_are_refused(self):
        self.collect()
        notice = self.root/'output/notices/demo-1.0.0/LICENSE'
        notice.write_bytes(b'changed notice')
        with self.assertRaisesRegex(ValueError, 'material changed'):
            bundle.verify(self.root/'output', self.binary)
        notice.write_bytes(b'original notice')
        (self.root/'output/extra.txt').write_bytes(b'new file')
        with self.assertRaisesRegex(ValueError, 'inventory changed'):
            bundle.verify(self.root/'output', self.binary)

    def test_changed_cached_source_is_refused(self):
        (self.cache/'src/lib.rs').write_text('unreviewed source')
        with self.assertRaisesRegex(ValueError, 'Extracted build input differs'):
            self.collect()

    def test_changed_archive_is_refused(self):
        self.archive.write_bytes(self.archive.read_bytes()+b'changed')
        with self.assertRaisesRegex(ValueError, 'Registry archive differs'):
            self.collect()

    def test_archive_paths_cannot_escape_package(self):
        for name in ('demo-1.0.0/../outside', '/demo-1.0.0/LICENSE', 'other/LICENSE', 'demo-1.0.0/C:escape'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                bundle.member_relative(name, 'demo-1.0.0')


if __name__ == '__main__':
    unittest.main()
