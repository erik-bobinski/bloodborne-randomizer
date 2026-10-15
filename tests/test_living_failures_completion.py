import hashlib
import json
import re
import sys
import unittest
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

from tools.bb_enemizer.boss_canary import event_blocks
from tools.bb_enemizer.boss_pool import validate_terminal_predicates
from tools.bb_enemizer.living_failures_completion import guard_completion
from tools.bb_enemizer.native_events import NativeEventCatalog, fingerprint
from tools.test_tiers import private_inputs


class AggregateCompletionTests(unittest.TestCase):
    def test_compound_terminal_retains_other_death_branch_and_rewards(self):
        arena = SimpleNamespace(actor=100, completion_event=10)
        original = '$Event(10, Default, function() {\n    dead = CharacterDead(100);\n    other = CharacterDead(101);\n    WaitFor(dead || other);\n    AwardItemLot(42);\n});'
        patched = original + '''
$Event(0, Default, function() {
    $InitializeEvent(0, 20, 100);
    CreateReferredDamagePair(100, 200);
});
$Event(20, Default, function(chrEntityId) {
    WaitFor(HPRatio(200) == 0);
    ForceCharacterDeath(chrEntityId, true);
});
$Event(21, Default, function() {
    WaitFor(CharacterDead(100));
    ForceCharacterDeath(101, false);
});
$Event(22, Default, function() {
    if (!CharacterDead(100)) {
        SetEventFlag(55, ON);
    }
});
'''
        result, rows = guard_completion(arena, original, patched)
        before, after = event_blocks(original), event_blocks(result)
        validate_terminal_predicates(before, after, [10], rows)
        self.assertIn('dead = EventFlag(20);', after[10])
        self.assertIn('other = CharacterDead(101);', after[10])
        self.assertIn('AwardItemLot(42);', after[10])
        self.assertIn('WaitFor(EventFlag(20));', after[21])
        self.assertIn('!CharacterDead(100)', after[22])
        for broken in (patched.replace('HPRatio(200)', 'HPRatio(100)'),
                       patched.replace('$InitializeEvent(0, 20, 100)', '$InitializeEvent(1, 20, 100)')):
            with self.assertRaises(ValueError):
                guard_completion(arena, original, broken)
        after[10] = after[10].replace('AwardItemLot(42)', 'AwardItemLot(43)')
        with self.assertRaises(ValueError):
            validate_terminal_predicates(before, after, [10], rows)


@private_inputs
class LivingFailuresRouteCompletionTests(unittest.TestCase):
    def test_every_transplant_uses_aggregate_zero_without_changing_rewards(self):
        from tools.build_boss_encounters import ARENAS, PACKAGES, patch_pair_events, reusable_recipes, chalice_recipes
        from tools.bb_enemizer import boss_canary
        from tools.bb_enemizer.stable_arena_adapter import receiving_arena
        original_parser = boss_canary.event_blocks
        cached = lru_cache(maxsize=128)(original_parser)
        patches = []
        for name, module in list(sys.modules.items()):
            if name.startswith('tools.') and getattr(module, 'event_blocks', None) is original_parser:
                patches.append((module, original_parser))
                module.event_blocks = lambda text: dict(cached(text))
        try:
            recipes = {**reusable_recipes(), **chalice_recipes()}
            catalog = NativeEventCatalog()
            for index, label in enumerate(('base', 'update')):
                layer = catalog.data['layers'][index]
                texts = {name: '\n\n'.join(catalog.data['sources'][name][eid][sha]
                         for eid, sha in events.items()) + '\n'
                         for name, events in layer.items()}
                data = json.loads((Path(__file__).resolve().parents[1] /
                                   f'tools/bb_enemizer/native_routes_{label}.json').read_text())
                for key in ARENAS:
                    if key == 'living-failures':
                        continue
                    arena = receiving_arena(key)
                    with self.subTest(arena=key, layer=label):
                        terminals = {}
                        output = patch_pair_events(arena, PACKAGES['living-failures'], texts, recipes,
                                                   terminals, materialized=True)
                        before, after = event_blocks(texts[arena.event_file]), event_blocks(output)
                        self.assertNotIn(f'WaitFor(CharacterDead({arena.actor}));', output)
                        rows = terminals.get(arena.event_file, ())
                        validate_terminal_predicates(before, after, [arena.completion_event], rows)
                        if not rows:
                            self.assertEqual(before[arena.completion_event], after[arena.completion_event])
                        else:
                            self.assertNotIn(f'CharacterDead({arena.actor})', after[arena.completion_event])
                        proxy = re.search(rf'CreateReferredDamagePair\({arena.actor}, (\d+)\);', output)[1]
                        cleanup = [eid for eid, body in after.items() if eid not in before
                                   and 'function(chrEntityId)' in body
                                   and f'WaitFor(HPRatio({proxy}) == 0);' in body]
                        self.assertEqual(1, len(cleanup))
                        self.assertIn(f'$InitializeEvent(0, {cleanup[0]}, {arena.actor});', after[0])
                        # Frozen packages consume reference deltas, so source
                        # fixes must be represented in both installed layers.
                        route = data['routes'][key + '/living-failures']
                        self.assertEqual(list(rows), route['terminals'])
                        terminal_ids = {r['event_id'] for r in rows}
                        for eid, block in after.items():
                            if eid and eid not in terminal_ids and before.get(eid) != block:
                                compiled = catalog.data['events'][hashlib.sha256(block.encode()).hexdigest()]
                                self.assertIn(fingerprint(compiled), route['events'], (key, eid))
        finally:
            for module, parser in patches:
                module.event_blocks = parser
