from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

PACKAGING = Path(__file__).resolve().parents[1] / 'packaging'
sys.path.insert(0, str(PACKAGING))
from source_audit import require_clean, violations


class SourceAuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        subprocess.run(['git', 'init', '-q', str(self.root)], check=True)

    def git(self, *args):
        subprocess.run(['git', '-C', str(self.root), *args], check=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def test_staged_database_cannot_be_disguised_by_worktree_edit(self):
        path = self.root / 'renamed.dat'
        path.write_bytes(b'SQLite format 3\x00private payload')
        self.git('add', '--', path.name)
        path.write_bytes(b'now harmless')
        self.assertTrue(any('SQLite' in issue for issue in violations(self.root)))

    def test_removal_keeps_private_copy_without_publishing_it(self):
        path = self.root / 'inputs.db'
        path.write_bytes(b'SQLite format 3\x00private payload')
        self.git('add', '--', path.name)
        with self.assertRaisesRegex(ValueError, 'SQLite'):
            require_clean(self.root)
        self.git('rm', '--cached', '--', path.name)
        self.assertEqual(b'SQLite format 3\x00private payload', path.read_bytes())
        require_clean(self.root)

    def test_authored_input_tool_is_not_a_database(self):
        (self.root / 'bb_inputs.py').write_text('# authored extraction tool\n')
        self.git('add', '--', 'bb_inputs.py')
        self.assertEqual(b'bb_inputs.py\0', subprocess.check_output(
            ['git', '-C', str(self.root), 'ls-files', '-z']))
        require_clean(self.root)

    def test_staged_event_source_is_rejected(self):
        (self.root / 'renamed.js').write_text('$Event(123, Default, function() {});')
        self.git('add', '--', 'renamed.js')
        self.assertTrue(any('event source' in issue for issue in violations(self.root)))
