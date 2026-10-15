import copy
import unittest

from tests.test_native_events import event, instruction
from tools.bb_enemizer.native_event_deltas import DeltaBuilder
from tools.bb_enemizer.native_events import fingerprint
from tools.bb_enemizer.native_routes import NativeRoutes


class NativeRouteTests(unittest.TestCase):
    def setUp(self):
        self.originals = {'map.emevd.dcx': {'sha256': 'a' * 64,
            'events': [event(0, [1, 2]), event(10, [3]), event(11, [4])],
            'fingerprints': {}}}
        file = self.originals['map.emevd.dcx']
        file['fingerprints'] = {str(e['id']): fingerprint(e) for e in file['events']}
        builder = DeltaBuilder(self.originals)
        self.routes = {}
        events = {}
        for arena, rank, value in [('a', 2, 8), ('b', 1, 9)]:
            constructor = event(0, [1, 2, value])
            key = fingerprint(constructor)
            events[key] = builder.event(constructor)
            self.routes[arena + '/donor'] = {'file': 'map.emevd.dcx', 'events': [key],
                'protected': [10, 11], 'terminals': [], 'original_bullet_owners': [],
                'constructor_operations': [{'first': 2, 'last': 2, 'source_first': 3,
                    'source_last': 3, 'group_rank': rank, 'resets': None,
                    'identities': [['initializer', 0, value]],
                    'instructions': [builder.instruction(instruction(value))]}]}
        self.data = builder.finish(events)
        self.data.update(routes=self.routes, original_files={'map.emevd.dcx': 'a' * 64})

    def compose(self, routes=None):
        return NativeRoutes(self.data, self.originals).compose(routes or ['a/donor', 'b/donor'])

    def test_constructor_groups_use_compiler_order_in_both_route_orders(self):
        original = copy.deepcopy(self.originals)
        for routes in (['a/donor', 'b/donor'], ['b/donor', 'a/donor']):
            recipe = self.compose(routes)['map.emevd.dcx']['recipe']
            self.assertEqual([event(0, [1, 2, 9, 8])], recipe['events'])
            self.assertEqual([10, 11], recipe['protected_events'])
        self.assertEqual(original, self.originals)

    def test_different_file_layer_is_rejected(self):
        self.originals['map.emevd.dcx']['sha256'] = 'b' * 64
        with self.assertRaisesRegex(ValueError, 'unsupported installed event file'):
            self.compose()

    def test_duplicate_arena_is_rejected(self):
        self.data['routes']['a/other'] = self.routes['b/donor']
        with self.assertRaisesRegex(ValueError, 'multiple donors'):
            self.compose(['a/donor', 'a/other'])

    def test_equivalent_event_content_accepts_different_compression(self):
        self.data['original_fingerprints'] = {name: record['fingerprints']
                                              for name, record in self.originals.items()}
        self.originals['map.emevd.dcx']['sha256'] = 'b' * 64
        recipe = self.compose()['map.emevd.dcx']['recipe']
        self.assertEqual('b' * 64, recipe['original_sha256'])

    def test_conflicting_initializer_slot_is_rejected(self):
        for route in self.routes.values():
            route['constructor_operations'][0]['identities'] = [['initializer', 0, 8]]
        with self.assertRaisesRegex(ValueError, 'initializer slot'):
            self.compose()

    def test_conflicting_original_instruction_replacements_are_rejected(self):
        builder = DeltaBuilder(self.originals)
        for route, value in zip(self.routes.values(), (8, 9)):
            operation = route['constructor_operations'][0]
            operation['first'], operation['last'] = 0, 1
            replacement = event(0, [value, 2])
            key = fingerprint(replacement)
            self.data['events'][key] = builder.event(replacement)
            route['events'] = [key]
        with self.assertRaisesRegex(ValueError, 'conflicting boss constructor edits'):
            self.compose()

    def test_constructor_operation_tampering_is_rejected(self):
        self.routes['a/donor']['constructor_operations'][0]['first'] = 1
        with self.assertRaisesRegex(ValueError, 'constructor operations differ'):
            self.compose()

    def test_repeated_placement_remap_rewrites_events_and_witnesses(self):
        result = NativeRoutes(self.data, self.originals).compose(
            ['a/donor', 'b/donor'], {'b/donor': {9: 7}})
        self.assertEqual([event(0, [1, 2, 7, 8])], result['map.emevd.dcx']['recipe']['events'])
        self.assertEqual(9, self.routes['b/donor']['constructor_operations'][0]['identities'][0][2])

    def test_remap_for_an_unselected_route_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'unselected route'):
            NativeRoutes(self.data, self.originals).compose(['a/donor'], {'b/donor': {9: 7}})

    def test_protected_completion_edit_is_rejected(self):
        # Build a valid delta so the protection check, not a bad fingerprint,
        # catches the attempted completion change.
        builder = DeltaBuilder(self.originals)
        changed = event(10, [8])
        key = fingerprint(changed)
        self.data['events'][key] = builder.event(changed)
        self.routes['a/donor']['events'].append(key)
        with self.assertRaisesRegex(ValueError, 'protected completion'):
            self.compose()


if __name__ == '__main__':
    unittest.main()
