"""Reject stale or altered data at the native extraction boundary."""
import json
from pathlib import Path
import tempfile
import unittest

from tests.player_inputs_fixture import write_player_inputs
from tools.bb_enemizer.player_inputs import verify_player_inputs


class PlayerInputsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.maps = self.root / 'maps'
        self.maps.mkdir()
        (self.maps / 'arena.msb.dcx').write_bytes(b'original map')
        self.gameparam = self.root / 'parameters'
        self.paramdef = self.root / 'definitions'
        self.gameparam.write_bytes(b'original parameters')
        self.paramdef.write_bytes(b'original definitions')
        self.output = self.root / 'extracted'
        write_player_inputs(self.output, self.maps, self.gameparam, self.paramdef)

    def verify(self):
        verify_player_inputs(self.output, maps=self.maps,
                             gameparam=self.gameparam, paramdef=self.paramdef)

    def test_accepts_exact_native_inputs(self):
        self.verify()

    def test_rejects_changed_original_or_extracted_file(self):
        for path in (self.gameparam, self.paramdef, self.maps / 'arena.msb.dcx',
                     *(self.output / name for name in
                       ('enemy-inventory.tsv', 'scaling-params.json', 'archetype-facts.json'))):
            with self.subTest(file=path.name):
                original = path.read_bytes()
                path.write_bytes(original + b'changed')
                with self.assertRaises(ValueError):
                    self.verify()
                path.write_bytes(original)

    def test_rejects_added_or_removed_map(self):
        extra = self.maps / 'other.msb'
        extra.write_bytes(b'new map')
        with self.assertRaises(ValueError):
            self.verify()
        extra.unlink()
        (self.maps / 'arena.msb.dcx').unlink()
        with self.assertRaises(ValueError):
            self.verify()

    def test_rejects_incomplete_receipt(self):
        path = self.output / 'player-inputs.json'
        receipt = json.loads(path.read_text())
        del receipt['files']['scaling-params.json']
        path.write_text(json.dumps(receipt))
        with self.assertRaises(ValueError):
            self.verify()
