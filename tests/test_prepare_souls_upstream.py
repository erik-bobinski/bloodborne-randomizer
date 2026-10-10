import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location('prepare_souls_upstream', Path(__file__).resolve().parents[1]/'packaging/prepare_souls_upstream.py')
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)

class UpstreamInputChecks(unittest.TestCase):
    def test_wrong_revision_dirty_tree_and_license_refused_before_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            source=Path(tmp)/'source'; source.mkdir()
            output=Path(tmp)/'output'
            for responses, message in [(['wrong'], 'clean, pinned'),
                                       ([module.PIN, b' M reader.cs'], 'clean, pinned'),
                                       ([module.PIN, b'', b'changed license'], 'license differs')]:
                with patch.object(module.subprocess, 'check_output', side_effect=responses):
                    with self.assertRaisesRegex(ValueError, message): module.prepare(source, output)
                self.assertFalse(output.exists())
    def test_output_cannot_modify_upstream(self):
        with tempfile.TemporaryDirectory() as tmp:
            source=Path(tmp)
            with self.assertRaisesRegex(ValueError, 'outside'): module.prepare(source, source/'nested')
    def test_source_edits_require_exact_match(self):
        for text in ('missing', 'needle needle'):
            with self.assertRaises(ValueError): module.replace_once(text, 'needle', 'replacement')

if __name__=='__main__': unittest.main()
