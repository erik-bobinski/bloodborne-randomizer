"""Project-owned boss events and flags live in stored flag groups.

Groups 12990-12997 are absent at runtime (docs/gascoigne-flag-bank-readback.json,
docs/paarl-gascoigne-flag-bank-readback.json), so a wait on a flag there never
completes.  These tests pin the relocation into each arena's own group.
"""
from tools.test_tiers import private_inputs
import re
import unittest
from functools import cache, lru_cache
from pathlib import Path

from tools.bb_inputs import read_prefix
from tools.bb_enemizer import boss_canary
from tools.bb_enemizer.boss_activation import ACTIVATION_POLICIES
from tools.bb_enemizer.flag_usage import FlagUsage
from tools.bb_enemizer.native_flags import (
    ARENA_WINDOWS, LOGICAL_TOKEN, receiver_window, relocate_plan, relocate_route,
    validate_windows, window,
)

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / 'research' / 'bb_inputs.db'
LITERAL = re.compile(r'(?<![\w.])-?\d+(?![\w.])')


@cache
def corpus_literals() -> frozenset[int]:
    values = set()
    for prefix in ('event/', 'mined/'):
        for blob in read_prefix(BUNDLE, prefix).values():
            values.update(int(x) for x in LITERAL.findall(blob.decode('utf-8-sig')))
    return frozenset(values)


@cache
def stored_groups() -> frozenset[int]:
    """Groups holding original event IDs, whose completion flags the game stores."""
    groups = set()
    for blob in read_prefix(BUNDLE, 'event/').values():
        text = blob.decode('utf-8-sig')
        groups.update(int(eid) // 1000 for eid in re.findall(r'^\$Event\((\d+),', text, re.M)
                      if int(eid) >= 1000000)
    return frozenset(groups)


def constructor_resets(text: str) -> list[int]:
    zero = boss_canary.event_blocks(text)[0].splitlines()[1:]
    resets = []
    for line in zero:
        match = re.fullmatch(r'\s*SetEventFlag\((\d+), OFF\);', line)
        if match is None:
            break
        resets.append(int(match[1]))
    return resets


SOURCE = """$Event(0, Default, function() {
    $InitializeEvent(0, 12995100, 3300800);
    $InitializeEvent(1, 12995100, 3300801);
    $InitializeEvent(2, 12995100, 3300802);
    $InitializeEvent(0, 12995101, 12995102);
    $InitializeEvent(0, 12995103, 12995120, 12995129);
});

$Event(12995100, Default, function(chrEntityId) {
    EndIf(ThisEventSlot());
    WaitFor(CharacterDead(chrEntityId));
});

$Event(12995101, Default, function(eventFlagId) {
    WaitFor(EventFlag(12995100) && EventFlag(eventFlagId));
    IncrementEventValue(12995110, 4, 9);
});

$Event(12995103, Default, function(eventFlagId, eventFlagId2) {
    WaitFor(EventValue(12995110, 4) >= 3);
    RandomlySetEventFlagInRange(eventFlagId, eventFlagId2, ON);
    SetEventFlag(12995102, ON);
});
"""


class WindowTests(unittest.TestCase):
    @private_inputs
    def test_every_arena_window_is_native_disjoint_and_unused(self):
        validate_windows()
        latches = {policy.entry_event for policy in ACTIVATION_POLICIES.values()}
        used = corpus_literals()
        for key, start in ARENA_WINDOWS.items():
            with self.subTest(arena=key):
                span = window(key)
                group = ACTIVATION_POLICIES[key].health_event // 1000
                self.assertEqual({group}, {flag // 1000 for flag in span})
                self.assertIn(group, stored_groups())
                self.assertFalse(set(span) & used, 'window holds an original literal')
                self.assertFalse(set(span) & latches)

    def test_arenas_sharing_an_event_file_have_disjoint_windows(self):
        by_file = {}
        for key, policy in ACTIVATION_POLICIES.items():
            by_file.setdefault(policy.event_file, []).append(key)
        shared = {name: keys for name, keys in by_file.items() if len(keys) > 1}
        self.assertEqual(7, len(shared))  # m21, m23, m24_01, m24_02, m26, m34, m35
        for keys in shared.values():
            first, second = keys
            self.assertFalse(set(window(first)) & set(window(second)))
            # The stable-arena adapter allocates in a block per arena too.
            self.assertFalse(set(window(first)) & set(receiver_window(second)))
            self.assertFalse(set(window(second)) & set(receiver_window(first)))


class RelocationTests(unittest.TestCase):
    def test_slotted_events_get_room_for_every_slot(self):
        result, relocation = relocate_route('amygdala', SOURCE)
        self.assertIsNone(LOGICAL_TOKEN.search(result))
        start = window('amygdala').start
        units = {unit.logical: (unit.native, unit.width) for unit in relocation.units}
        # Three slots no longer complete 12995101 and 12995102.
        self.assertEqual((start, 3), units[12995100])
        self.assertEqual((start + 3, 1), units[12995101])
        self.assertEqual((start + 4, 1), units[12995102])
        self.assertEqual((start + 5, 1), units[12995103])
        self.assertEqual((start + 6, 4), units[12995110])
        self.assertEqual((start + 10, 10), units[12995120])
        self.assertIn(f'$InitializeEvent(2, {start}, 3300802);', result)
        self.assertIn(f'IncrementEventValue({start + 6}, 4, 9);', result)
        self.assertIn(f'$InitializeEvent(0, {start + 5}, {start + 10}, {start + 19});', result)
        self.assertEqual(relocation.flags(), constructor_resets(result))
        self.assertEqual(list(range(start, start + 20)), relocation.flags())

    def test_plan_ids_follow_the_event_text(self):
        _, relocation = relocate_route('amygdala', SOURCE)
        plan = {'boss_contract': {'allocation': {'bridge': 12995103, 'unused': 12995190}},
                'boss_emevd_ffx_requirements': [{'destination_event_id': 12995101,
                                                 'effect_id': 645114}],
                'swaps': [{'entity_id': 3300800}], 'flag': True}
        result = relocate_plan(plan, relocation)
        start = window('amygdala').start
        self.assertEqual(start + 3, result['boss_emevd_ffx_requirements'][0]['destination_event_id'])
        self.assertEqual(start + 5, result['boss_contract']['allocation']['bridge'])
        self.assertEqual(start + 4, relocate_plan({'flag': 12995102}, relocation)['flag'])
        # Numbers the event text never uses (unused fields, MSB generator
        # event IDs) are not event flags and stay as they are.
        self.assertEqual(12995190, result['boss_contract']['allocation']['unused'])
        self.assertEqual(3300800, result['swaps'][0]['entity_id'])
        self.assertIs(True, result['flag'])
        record = result['boss_contract']['native_flag_relocation']
        self.assertEqual([start, start + 99], record['window'])
        self.assertEqual(12995103, plan['boss_contract']['allocation']['bridge'])

    def test_plan_without_relocated_text_is_unchanged(self):
        plan = {'boss_contract': {'allocation': {'readiness_flag': 12995105}}}
        self.assertIs(plan, relocate_plan(plan, None))

    def test_text_without_logical_ids_is_unchanged(self):
        text = SOURCE.replace('1299', '1330')
        self.assertEqual((text, None), relocate_route('amygdala', text))

    def test_slot_reads_spelled_as_literals_are_refused(self):
        text = SOURCE.replace('EventFlag(12995100) &&', 'EventFlag(12995102) && EventFlag(12995101) &&')
        text = text.replace('    SetEventFlag(12995102, ON);\n', '')
        text = text.replace('$InitializeEvent(0, 12995101, 12995102);',
                            '$InitializeEvent(0, 12995101, 12995104);')
        with self.assertRaisesRegex(ValueError, 'slot completion'):
            relocate_route('amygdala', text)

    def test_parameter_slots_and_unknown_roles_are_refused(self):
        dynamic = SOURCE.replace('$InitializeEvent(2, 12995100', '$InitializeEvent(X0_4, 12995100')
        with self.assertRaisesRegex(ValueError, 'non-literal initializer slots'):
            relocate_route('amygdala', dynamic)
        entity = SOURCE.replace('WaitFor(CharacterDead(chrEntityId));',
                                'WaitFor(CharacterDead(12995150));')
        with self.assertRaisesRegex(ValueError, 'no event-flag role'):
            relocate_route('amygdala', entity)

    def test_overfull_window_is_refused(self):
        lines = '\n'.join(f'    $InitializeEvent({slot}, 12995100, {slot});' for slot in range(101))
        text = '$Event(0, Default, function() {\n' + lines + '\n});\n\n' \
            '$Event(12995100, Default, function(value) {\n    EndIf(ThisEventSlot());\n});\n'
        with self.assertRaisesRegex(ValueError, 'more than 100'):
            relocate_route('amygdala', text)

    def test_relocation_record_lists_units(self):
        _, relocation = relocate_route('rom', SOURCE)
        start = window('rom').start
        self.assertEqual(
            {'logical': 12995100, 'native': start, 'width': 3, 'kind': 'event'},
            relocation.record()['units'][0])
        self.assertEqual(
            {'logical': 12995120, 'native': start + 10, 'width': 10, 'kind': 'range'},
            relocation.record()['units'][-1])


@private_inputs
class BossRouteTests(unittest.TestCase):
    """Every reviewed route, as patch_pair_events emits it for native recipes."""

    @classmethod
    def setUpClass(cls):
        import sys
        from unittest.mock import patch
        from contextlib import ExitStack
        from tools.bb_enemizer.native_events import NativeEventCatalog
        from tools.build_boss_encounters import (
            ARENAS, PACKAGES, chalice_recipes, good_boss_routes, patch_pair_events,
            reusable_recipes,
        )
        catalog = NativeEventCatalog()
        texts = {name: '\n\n'.join(next(iter(variants.values())) for variants in events.values()) + '\n'
                 for name, events in catalog.data['sources'].items()}
        recipes = reusable_recipes()
        recipes.update(chalice_recipes())
        cached = lru_cache(maxsize=128)(boss_canary.event_blocks)
        modules = [m for name, m in list(sys.modules.items())
                   if name.startswith('tools.') and getattr(m, 'event_blocks', None) is boss_canary.event_blocks]
        cls.routes = {}
        with ExitStack() as stack:
            for module in modules:
                stack.enter_context(patch.object(module, 'event_blocks', lambda text: dict(cached(text))))
            for arena, donor in sorted(good_boss_routes()):
                relocations = {}
                after = patch_pair_events(ARENAS[arena], PACKAGES[donor], texts, recipes, {},
                                          materialized=True, relocations=relocations)
                before = texts[ARENAS[arena].event_file]
                cls.routes[arena, donor] = (before, after, relocations[arena],
                                            dict(cached(before)), dict(cached(after)))
        cls.common = dict(cached(texts['common.emevd.dcx.js']))

    def test_no_route_emits_a_logical_id(self):
        for (arena, donor), (_, after, *_rest) in self.routes.items():
            with self.subTest(arena=arena, donor=donor):
                self.assertIsNone(LOGICAL_TOKEN.search(after))

    def test_relocated_routes_cover_the_synthetic_adapters(self):
        relocated = {route for route, row in self.routes.items() if row[2] is not None}
        # 164 reviewed routes used groups 12990-12997 before relocation.
        self.assertGreaterEqual(len(relocated), 164)
        self.assertIn(('ebrietas', 'rom'), relocated)
        self.assertIn(('the-one-reborn', 'witch-of-hemwick'), relocated)
        self.assertNotIn(('blood-starved-beast', 'ludwig'), relocated)

    def test_added_events_and_flags_live_in_stored_groups(self):
        corpus = corpus_literals()
        groups = stored_groups()
        checked = 0
        for (arena, donor), (_, _, relocation, old, new) in self.routes.items():
            with self.subTest(arena=arena, donor=donor):
                changed = {eid: block for eid, block in new.items() if old.get(eid) != block}
                usage = FlagUsage(changed, {**self.common, **new},
                                  interesting=lambda value: value >= 1000000 and value not in corpus)
                flags = {use.value + offset for uses in usage.uses.values() for use in uses
                         for offset in range(use.width)}
                flags |= {eid + slot for eid in changed.keys() - old.keys()
                          for slot in usage.slots.get(eid, {0})}
                self.assertLessEqual({flag // 1000 for flag in flags}, groups)
                checked += len(flags)
                if relocation is not None:
                    span = set(window(arena))
                    self.assertTrue(set(relocation.flags()) <= span)
                # Nothing this route adds may land in the window of the other
                # arena that shares its event file.
                for other, policy in ACTIVATION_POLICIES.items():
                    if other != arena and policy.event_file == ACTIVATION_POLICIES[arena].event_file:
                        self.assertFalse(flags & set(window(other)), other)
        # The reviewed routes add thousands of flags; an empty sweep must not pass.
        self.assertGreater(checked, 2000)

    def test_relocated_slots_never_complete_another_unit(self):
        completions = 0
        for (arena, donor), (_, after, relocation, _, new) in self.routes.items():
            if relocation is None:
                continue
            with self.subTest(arena=arena, donor=donor):
                span = set(window(arena))
                focus = {eid: block for eid, block in new.items()
                         if any(int(x) in span for x in LITERAL.findall(block))}
                usage = FlagUsage(focus, {**self.common, **new}, interesting=lambda value: value in span)
                owner = {}
                for unit in relocation.units:
                    for flag in range(unit.native, unit.native + unit.width):
                        owner[flag] = unit.native
                for unit in relocation.units:
                    if unit.kind != 'event':
                        continue
                    for flag in usage.completions(unit.native):
                        completions += 1
                        self.assertEqual(unit.native, owner.get(flag),
                                         f'event {unit.native} slot completes {flag}')
        self.assertGreater(completions, 1000)

    def test_relocated_flags_reset_before_any_initializer(self):
        for (arena, donor), (_, after, relocation, *_rest) in self.routes.items():
            if relocation is None:
                continue
            with self.subTest(arena=arena, donor=donor):
                resets = set(constructor_resets(after))
                self.assertTrue(set(relocation.flags()) <= resets)

    def test_relocated_routes_compose_with_the_other_arena_in_their_map(self):
        from tools.bb_enemizer.boss_pool import compose_event_patches
        largest = {}
        for (arena, donor), row in self.routes.items():
            if row[2] is not None and row[2]._used() > largest.get(arena, (0,))[0]:
                largest[arena] = (row[2]._used(), donor)
        by_file = {}
        for arena, policy in ACTIVATION_POLICIES.items():
            by_file.setdefault(policy.event_file, []).append(arena)
        for name, arenas in by_file.items():
            if len(arenas) != 2 or not all(arena in largest for arena in arenas):
                continue
            with self.subTest(event_file=name):
                rows = [self.routes[arena, largest[arena][1]] for arena in arenas]
                combined = compose_event_patches(rows[0][0], [rows[0][1], rows[1][1]], [])
                resets = set(constructor_resets(combined))
                for _, _, relocation, *_rest in rows:
                    self.assertTrue(set(relocation.flags()) <= resets)
                    for unit in relocation.units:
                        if unit.kind == 'event':
                            self.assertIn(f'$Event({unit.native},', combined)


if __name__ == '__main__':
    unittest.main()
