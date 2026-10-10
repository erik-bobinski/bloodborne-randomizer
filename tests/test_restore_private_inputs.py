import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from tools.restore_private_inputs import restore


class PrivateInputsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo, self.source = self.root / 'repo', self.root / 'private'
        self.repo.mkdir()
        self.source.mkdir()
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True)
        (self.repo / '.gitignore').write_text('/research/\n')
        self.raw = b'synthetic private fixture'
        (self.source / 'research').mkdir()
        (self.source / 'research/inputs.db').write_bytes(self.raw)
        self.data = {'format': 'bb-private-research-inputs-v1', 'files': [
            {'path': 'research/inputs.db', 'size': len(self.raw),
             'sha256': hashlib.sha256(self.raw).hexdigest()}]}
        self.manifest = self.root / 'manifest.json'

    def run_restore(self):
        self.manifest.write_text(json.dumps(self.data))
        return restore(self.repo, self.source, self.manifest)

    def test_verified_copy_is_ignored_and_repeat_is_noop(self):
        self.assertEqual(1, self.run_restore())
        self.assertEqual(self.raw, (self.repo / 'research/inputs.db').read_bytes())
        self.assertEqual(0, self.run_restore())
        self.assertEqual(b'', subprocess.check_output(['git', '-C', str(self.repo), 'ls-files']))

    def test_corrupt_backup_does_not_write(self):
        (self.source / 'research/inputs.db').write_bytes(b'corrupt')
        with self.assertRaisesRegex(ValueError, 'digest'):
            self.run_restore()
        self.assertFalse((self.repo / 'research').exists())

    def test_existing_different_input_is_preserved(self):
        target = self.repo / 'research/inputs.db'
        target.parent.mkdir()
        target.write_bytes(b'keep mine')
        with self.assertRaisesRegex(ValueError, 'refusing overwrite'):
            self.run_restore()
        self.assertEqual(b'keep mine', target.read_bytes())

    def test_tracked_or_unignored_destination_is_rejected(self):
        self.run_restore()
        subprocess.run(['git', '-C', str(self.repo), 'add', '-f', 'research/inputs.db'], check=True)
        with self.assertRaisesRegex(ValueError, 'untracked and ignored'):
            self.run_restore()
        subprocess.run(['git', '-C', str(self.repo), 'rm', '--cached', 'research/inputs.db'],
                       check=True, stdout=subprocess.PIPE)
        (self.repo / '.gitignore').write_text('')
        with self.assertRaisesRegex(ValueError, 'untracked and ignored'):
            self.run_restore()

    def test_path_escape_is_rejected(self):
        self.data['files'][0]['path'] = '../outside'
        with self.assertRaisesRegex(ValueError, 'unsafe'):
            self.run_restore()
