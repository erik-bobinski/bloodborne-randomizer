import importlib.util
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
import zipfile
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location('distribution_audit', Path(__file__).resolve().parents[1] / 'packaging/distribution_audit.py')
audit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(audit)


class DistributionAuditTests(unittest.TestCase):
    def test_reviewed_source_archive_requires_exact_bytes(self):
        name = 'dotnet-runtime-9.0.20-source.zip'
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = root/name
            with zipfile.ZipFile(target, 'w') as archive:
                archive.writestr('upstream-test.db', b'SQLite format 3\x00fixture')
            with self.assertRaisesRegex(ValueError, 'source archive bytes changed'):
                audit.require_clean(root)
            expected = audit.hashlib.sha256(target.read_bytes()).hexdigest()
            with patch.dict(audit.REVIEWED_SOURCE_ARCHIVES, {name: expected}):
                audit.require_clean(root)
                with zipfile.ZipFile(target, 'a') as archive:
                    archive.writestr('extra.txt', 'unreviewed')
                with self.assertRaisesRegex(ValueError, 'source archive bytes changed'):
                    audit.require_clean(root)

    def test_nested_apworld_cannot_hide_renamed_game_database(self):
        nested = io.BytesIO()
        with zipfile.ZipFile(nested, 'w') as archive:
            archive.writestr('inputs.dat', b'SQLite format 3\x00payload')
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with zipfile.ZipFile(root / 'bloodborne.apworld', 'w') as archive:
                archive.writestr('resources.dat', nested.getvalue())
            with self.assertRaisesRegex(ValueError, r'bloodborne.apworld!/resources.dat!/inputs.dat: SQLite'):
                audit.require_clean(root)

    def test_authored_apworld_passes_but_event_script_fails(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive_path = root / 'bloodborne.apworld'
            with zipfile.ZipFile(archive_path, 'w') as archive:
                archive.writestr('bloodborne/__init__.py', '# authored world logic')
                archive.writestr('bloodborne/data.json', '{"item_id": 123}')
            audit.require_clean(root)
            with zipfile.ZipFile(archive_path, 'a') as archive:
                archive.writestr('renamed.js', '$Event(1234, Default, function() { EndEvent(); });')
            with self.assertRaisesRegex(ValueError, 'event source'):
                audit.require_clean(root)

    def test_uninspectable_archives_fail_closed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = root / 'broken.apworld'
            target.write_bytes(b'not a zip')
            with self.assertRaisesRegex(ValueError, 'unreadable archive'):
                audit.require_clean(root)
            with zipfile.ZipFile(target, 'w') as archive:
                archive.writestr('../outside.txt', 'bad path')
            with self.assertRaisesRegex(ValueError, 'unsafe archive path'):
                audit.require_clean(root)
            with zipfile.ZipFile(target, 'w') as archive:
                archive.writestr('inside.txt', 'payload')
            with patch.object(audit, 'MAX_ARCHIVE_BYTES', 2):
                with self.assertRaisesRegex(ValueError, 'size budget'):
                    audit.require_clean(root)

    def test_missing_package_cannot_pass(self):
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaisesRegex(ValueError, 'does not exist'):
                audit.require_clean(Path(temporary) / 'missing')

    def test_renamed_sqlite_is_not_an_exemption(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with sqlite3.connect(root / 'looks-harmless.dat') as db:
                db.execute('create table files(path, blob)')
            db.close()
            with self.assertRaisesRegex(ValueError, 'SQLite payload'):
                audit.require_clean(root)

    def test_renamed_native_catalog_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'recipes.json').write_text(json.dumps({'format':'bb-native-event-catalog-v1'}))
            with self.assertRaisesRegex(ValueError, 'original event bodies'):
                audit.require_clean(root)

    def test_reference_only_patch_can_pass(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'patch.json').write_text(json.dumps({'format':'bb-native-event-deltas-v1',
                'instructions':[{'copy':['map.emevd.dcx',1,0], 'bytes':[[4,0]]}]}))
            audit.require_clean(root)

    def test_event_id_citation_is_not_an_event_body(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / 'targets.json'
            path.write_text(json.dumps({'evidence': 'Event reference $Event(1234) awards this item.'}))
            audit.require_clean(root)
            path.write_text(json.dumps({'renamed': '$Event(1234, Default, function() {\n    EndEvent();\n});'}))
            with self.assertRaisesRegex(ValueError, 'event source'):
                audit.require_clean(root)


if __name__ == '__main__':
    unittest.main()
