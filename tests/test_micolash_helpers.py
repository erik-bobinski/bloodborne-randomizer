import re
from tools.test_tiers import private_inputs
import unittest

from tools.bb_enemizer.stable_arena_adapter import _text
from tools.bb_enemizer.boss_canary import event_blocks
from tools.bb_enemizer.micolash_helpers import retire_chase_puppets


@private_inputs
class PuppetRetirementTests(unittest.TestCase):
    def test_retires_only_original_chase_puppets(self):
        original = _text('m26_00_00_00.emevd.dcx.js')
        result = retire_chase_puppets('micolash', original, original)
        before, after = event_blocks(original), event_blocks(result)
        self.assertEqual({12604890}, {eid for eid in before if before[eid] != after[eid]})
        actors = re.findall(r'InitializeEvent\(\d+, 12604890, (\d+),', after[0])
        self.assertEqual(16, len(actors))
        for actor in actors:
            self.assertGreaterEqual(int(actor), 2600161)
            self.assertLessEqual(int(actor), 2600179)
        self.assertIn('ChangeCharacterEnableState(chrEntityId, Disabled);', after[12604890])
        self.assertNotIn('Enabled', after[12604890])
        self.assertNotIn('WaitFor', after[12604890])

    def test_wet_nurse_and_vanilla_source_untouched(self):
        original = _text('m26_00_00_00.emevd.dcx.js')
        self.assertEqual(original, retire_chase_puppets('mergos-wet-nurse', original, original))
        with self.assertRaisesRegex(ValueError, 'provenance'):
            retire_chase_puppets('micolash', original.replace('SetSpEffect(chrEntityId, 5914', 'SetSpEffect(chrEntityId, 5915'), original)
