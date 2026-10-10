from __future__ import annotations
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from bb_launcher.core import ValidationError
from bb_launcher.player_suppression import build_player_suppression, restore_plan


class PlayerSuppressionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.original = {'format': 'bb-vanilla-suppression-plan-v2',
                         'placeholder': {'goods_id': '1000', 'name': 'replacement', 'quantity': 1},
                         'edits': [{'item_lot_id': '123', 'lot_name': 'fixture row \u3042',
                                    'item_category': '4', 'goods_id': '2', 'acquisition_flag': '456'}],
                         'refusals': []}
        self.raw = (json.dumps(self.original, indent=2) + '\n').encode()
        self.template = {'format': 'bb-player-suppression-template-v1',
                         'plan_sha256': hashlib.sha256(self.raw).hexdigest(),
                         'plan': copy.deepcopy(self.original)}
        self.template['plan']['edits'][0]['lot_name'] = None
        self.names = {'123': ['fixture row \u3042']}
        self.calls = []
        for name, payload in [('gameparam', b'original'), ('paramdef', b'definitions'), ('writer.exe', b'writer')]:
            (self.root / name).write_bytes(payload)
        self.template_path = self.root / 'template.json'
        self.template_path.write_text(json.dumps(self.template))

    def runner(self, command, _cwd, _progress):
        self.calls.append(command)
        if command[1] == '--suppression-lot-names':
            Path(command[-1]).write_text(json.dumps(self.names))
        else:
            self.assertEqual(self.raw, Path(command[1]).read_bytes())
            Path(command[-2]).write_bytes(b'patched parameters')

    def build(self, **kwargs):
        options = dict(gameparam=self.root / 'gameparam', paramdef=self.root / 'paramdef',
                       template_path=self.template_path, cache_root=self.root / 'cache',
                       writer=[str(self.root / 'writer.exe')], runner=self.runner,
                       cwd=self.root, progress=lambda _: None)
        options.update(kwargs)
        return build_player_suppression(**options)

    def test_restoration_preserves_exact_historical_bytes(self):
        self.assertEqual(self.raw, restore_plan(self.template, self.names))
        self.assertIsNone(self.template['plan']['edits'][0]['lot_name'])

    def test_changed_or_ambiguous_names_cannot_change_the_plan(self):
        for labels in ([], ['other'], ['fixture row \u3042', 'other'], [None]):
            with self.subTest(labels=labels), self.assertRaises(ValidationError):
                restore_plan(self.template, {'123': labels})

    def test_cache_reuses_verified_result_without_touching_sources(self):
        binder, manifest = self.build()
        self.assertEqual((binder, manifest), self.build())
        self.assertEqual(2, len(self.calls))
        self.assertEqual(b'original', (self.root / 'gameparam').read_bytes())
        self.assertEqual(b'definitions', (self.root / 'paramdef').read_bytes())
        self.assertEqual(self.template['plan_sha256'], json.loads(manifest.read_text())['plan_sha256'])

    def test_tampered_cache_is_refused(self):
        binder, _ = self.build()
        binder.write_bytes(b'changed')
        with self.assertRaisesRegex(ValidationError, 'cache file changed'):
            self.build()
        self.assertEqual(2, len(self.calls))

    def test_changed_writer_invalidates_cache(self):
        first, _ = self.build()
        (self.root / 'writer.exe').write_bytes(b'new writer')
        second, _ = self.build()
        self.assertNotEqual(first, second)
        self.assertEqual(4, len(self.calls))

    def test_failure_does_not_publish_partial_cache(self):
        def failing(command, cwd, progress):
            self.runner(command, cwd, progress)
            if command[1] != '--suppression-lot-names':
                raise RuntimeError('writer failed')
        with self.assertRaisesRegex(RuntimeError, 'writer failed'):
            self.build(runner=failing)
        self.assertEqual(2, len(self.calls), 'both native stages were reached before cleanup')
        self.assertEqual(0, len(list((self.root / 'cache').iterdir())))

    def test_game_directory_is_never_used_as_cache(self):
        runner = Mock(side_effect=AssertionError('must reject before invoking native tools'))
        with self.assertRaisesRegex(ValidationError, 'outside the game'):
            self.build(protected_roots=[self.root], runner=runner)
        runner.assert_not_called()

    def test_writer_replaced_during_build_cannot_publish_cache(self):
        def changing(command, cwd, progress):
            self.runner(command, cwd, progress)
            if command[1] != '--suppression-lot-names':
                (self.root / 'writer.exe').write_bytes(b'replaced during build')
        with self.assertRaisesRegex(ValidationError, 'writer changed during'):
            self.build(runner=changing)
        self.assertEqual(2, len(self.calls), 'the writer replacement happened during a real fake build')
        self.assertEqual(b'replaced during build', (self.root / 'writer.exe').read_bytes())
        self.assertEqual(0, len(list((self.root / 'cache').iterdir())))


if __name__ == '__main__':
    unittest.main()
