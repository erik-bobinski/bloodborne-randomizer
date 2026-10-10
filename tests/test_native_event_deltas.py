import base64
import copy
import unittest

from tools.bb_enemizer.native_events import fingerprint
from tools.bb_enemizer.native_event_deltas import DeltaBuilder, NativeEventDeltas


def instruction(data=b'\x01\x02\x03\x04', bank=2000, opcode=0):
    return dict(bank=bank, id=opcode, arg_data=base64.b64encode(data).decode(), layer=None)


def event(eid=1):
    return dict(id=eid, rest_behavior=0, name=None, parameters=[], instructions=[instruction()])


class NativeDeltaTests(unittest.TestCase):
    def setUp(self):
        self.original = event()
        self.originals = {'map.emevd.dcx': dict(events=[self.original], fingerprints={'1': fingerprint(self.original)})}
        self.changed = event(2)
        self.changed['instructions'][0] = instruction(b'\x01\x02\x09\x04')
        builder = DeltaBuilder(self.originals)
        self.data = builder.finish({'route': builder.event(self.changed)})

    def test_reference_operand_edit_roundtrip(self):
        self.assertEqual({'copy': ['map.emevd.dcx', 1, 0], 'bytes': [[2, 9]]}, self.data['events']['route']['instructions'][0])
        self.assertEqual(self.changed, NativeEventDeltas(self.data, self.originals).event('route'))
        self.assertEqual(instruction(), self.original['instructions'][0])

    def test_missing_original_fails(self):
        with self.assertRaisesRegex(ValueError, 'missing player event'):
            NativeEventDeltas(self.data, {})

    def test_changed_original_fails_even_if_cached_fingerprint_lies(self):
        self.original['instructions'][0] = instruction(b'\x01\x02\x03\x05')
        with self.assertRaisesRegex(ValueError, 'unsupported player event'):
            NativeEventDeltas(self.data, self.originals)

    def test_modified_delta_fails_output_verification(self):
        self.data['events']['route']['instructions'][0]['bytes'][0][1] = 8
        with self.assertRaisesRegex(ValueError, 'output fingerprint'):
            NativeEventDeltas(self.data, self.originals).event('route')

    def test_negative_reference_rejected(self):
        self.data['events']['route']['instructions'][0]['copy'][2] = -1
        with self.assertRaisesRegex(ValueError, 'out of range'):
            NativeEventDeltas(self.data, self.originals).event('route')

    def test_duplicate_byte_changes_rejected(self):
        self.data['events']['route']['instructions'][0]['bytes'].append([2, 9])
        with self.assertRaisesRegex(ValueError, 'duplicate operand'):
            NativeEventDeltas(self.data, self.originals).event('route')

    def test_new_opcode_is_explicitly_authored(self):
        changed = event(3)
        changed['instructions'] = [instruction(bank=987, opcode=1)]
        builder = DeltaBuilder(self.originals)
        data = builder.finish({'new': builder.event(changed)})
        self.assertIn('authored', data['events']['new']['instructions'][0])
        self.assertEqual(changed, NativeEventDeltas(data, self.originals).event('new'))

    def test_original_names_are_not_exported(self):
        changed = event()
        changed['name'] = 'original game text'
        with self.assertRaisesRegex(ValueError, 'names require'):
            DeltaBuilder(self.originals).event(changed)


if __name__ == '__main__':
    unittest.main()
