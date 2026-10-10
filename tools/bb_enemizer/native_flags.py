"""Place project-owned boss event IDs and flags in stored flag groups.

Bloodborne keeps event flags in 1000-flag groups (``flag // 1000``) and only
stores flags in the groups it allocates.  A read-only live probe
(``docs/gascoigne-flag-bank-readback.json`` and
``docs/paarl-gascoigne-flag-bank-readback.json``) found groups 12990 and 12995
absent: ``SetEventFlag`` there does nothing, ``EventFlag`` reads false and an
added event's own completion flag is never stored, so any wait on one hangs.
No original event uses any group from 12990 to 12997.

Boss adapters still allocate in that range, as one logical block per route.
``relocate_route`` moves each route's block into a window of its destination
arena's own health-bar group, which the original events prove is stored.  It
gives every event room for all of its slots: an event initialized with slot N
completes flag ``ID + N``, and several adapters number slotted events
consecutively, so their slot completions would otherwise land on another
event or state flag once flags are stored.  Event values and batch ranges stay
contiguous.

Every relocated flag is cleared at the top of the destination constructor.
Today those flags read OFF on every load because nothing stores them, so each
attempt starts in the same state as before; the difference is that waits on
them can now complete during the attempt.
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Mapping

from .boss_activation import ACTIVATION_POLICIES
from .boss_canary import event_blocks, parse_events
from .flag_usage import FlagUsage

LOGICAL_FIRST, LOGICAL_LAST = 12990000, 12997999
LOGICAL_TOKEN = re.compile(r'(?<![\w.])1299[0-7]\d{3}(?![\w.])')
WINDOW_SIZE = 100

# First native ID of each arena's window.  Each window lies in the group of
# the arena's own health-bar event and avoids every literal in the original
# EMEVD and MSB inventory, every fixed project allocation and the activation
# latches.  It is disjoint from both project windows of the other arena in the
# same event file: that arena's window here and its stable-receiver window
# (stable_arena_adapter).  Routes at one arena never share a seed, so a window
# may overlap its own arena's receiver window where the group has no room.
ARENA_WINDOWS: dict[str, int] = {
    'gehrman': 12104400,
    'moon-presence': 12104500,
    'witch-of-hemwick': 12204300,
    'blood-starved-beast': 12304600,
    'darkbeast-paarl': 12304300,
    'vicar-amelia': 12404300,
    'cleric-beast': 12414104,
    'father-gascoigne': 12414224,
    'ebrietas': 12424500,
    'celestial-emissary': 12424600,
    'martyr-logarius': 12504300,
    'mergos-wet-nurse': 12604400,
    'micolash': 12604500,
    'shadows-of-yharnam': 12704300,
    'the-one-reborn': 12804100,
    'rom': 13204300,
    'amygdala': 13304200,
    'ludwig': 13404500,
    'laurence': 13404600,
    'lady-maria': 13504000,
    'living-failures': 13504600,
    'orphan-of-kos': 13604300,
}


def is_logical(value: int) -> bool:
    return LOGICAL_FIRST <= value <= LOGICAL_LAST


def window(arena_key: str) -> range:
    try:
        start = ARENA_WINDOWS[arena_key]
    except KeyError as exc:
        raise ValueError(f'{arena_key} has no native flag window') from exc
    return range(start, start + WINDOW_SIZE)


def receiver_window(arena_key: str) -> range:
    """The stable-arena adapter's native block for ``arena_key``."""
    from .stable_arena_adapter import _RECEIVER_OFFSETS, _RECEIVER_WINDOW
    base = ACTIVATION_POLICIES[arena_key].health_event // 1000 * 1000
    start = base + _RECEIVER_OFFSETS[arena_key]
    return range(start, start + _RECEIVER_WINDOW)


def validate_windows() -> None:
    """Check the window table against the arena activation policies."""
    latches = {policy.entry_event for policy in ACTIVATION_POLICIES.values()}
    if set(ARENA_WINDOWS) != set(ACTIVATION_POLICIES):
        raise ValueError('every reviewed boss arena needs exactly one native flag window')
    for key, start in ARENA_WINDOWS.items():
        group = ACTIVATION_POLICIES[key].health_event // 1000
        span = window(key)
        if start // 1000 != group or (span[-1]) // 1000 != group:
            raise ValueError(f'{key} flag window must stay in health-bar group {group}')
        if latches & set(span):
            raise ValueError(f'{key} flag window overlaps an activation latch')
    keys = sorted(ARENA_WINDOWS)
    for index, first in enumerate(keys):
        for second in keys[index + 1:]:
            if set(window(first)) & set(window(second)):
                raise ValueError(f'{first} and {second} flag windows overlap')
            if ACTIVATION_POLICIES[first].event_file != ACTIVATION_POLICIES[second].event_file:
                continue
            if (set(window(first)) & set(receiver_window(second))
                    or set(window(second)) & set(receiver_window(first))):
                raise ValueError(f'{first} and {second} flag windows overlap a receiver window')


@dataclass(frozen=True)
class Unit:
    """Logical flags that must stay consecutive, and where they now live."""

    logical: int
    width: int
    kind: str
    native: int


@dataclass
class NativeFlagRelocation:
    arena: str
    units: list[Unit] = field(default_factory=list)
    mapping: dict[int, int] = field(default_factory=dict)

    @property
    def window(self) -> range:
        return window(self.arena)

    def _used(self) -> int:
        return sum(unit.width for unit in self.units)

    def _add(self, logical: int, width: int, kind: str) -> Unit:
        start = self.window.start + self._used()
        if self._used() + width > WINDOW_SIZE:
            raise ValueError(f'{self.arena} needs more than {WINDOW_SIZE} native flags')
        unit = Unit(logical, width, kind, start)
        self.units.append(unit)
        return unit

    def flags(self) -> list[int]:
        """Every native flag the relocated route can touch."""
        return sorted(flag for unit in self.units
                      for flag in range(unit.native, unit.native + unit.width))

    def find(self, value: int) -> int | None:
        """The native ID of a logical ID the event text uses, if any."""
        if value in self.mapping:
            return self.mapping[value]
        for unit in self.units:
            if unit.kind == 'event' and unit.logical < value < unit.logical + unit.width:
                return unit.native + value - unit.logical
        return None

    def translate(self, value: int) -> int:
        if not is_logical(value):
            return value
        native = self.find(value)
        if native is None:
            raise ValueError(f'logical boss flag {value} has no native relocation')
        return native

    def record(self) -> dict:
        return {
            'format': 'bb-native-flag-relocation-v1', 'arena': self.arena,
            'window': [self.window.start, self.window[-1]],
            'units': [{'logical': u.logical, 'native': u.native, 'width': u.width,
                       'kind': u.kind} for u in self.units],
        }


def _layout(arena_key: str, blocks: Mapping[int, str], common: Mapping[int, str],
            literals: set[int]) -> NativeFlagRelocation:
    focus = {eid: block for eid, block in blocks.items() if LOGICAL_TOKEN.search(block)}
    context = {**common, **{eid: block for eid, block in blocks.items() if eid not in focus}}
    usage = FlagUsage(focus, context, interesting=is_logical)
    events = sorted(eid for eid in blocks if is_logical(eid))
    dynamic = sorted(set(events) & usage.dynamic_slots)
    if dynamic:
        raise ValueError(f'logical boss events {dynamic} have non-literal initializer slots')
    span = {eid: max(usage.slots.get(eid, ()) or {0}) + 1 for eid in events}

    def holders(value: int) -> list[int]:
        return [eid for eid in events if eid < value < eid + span[eid]]

    # Event values and batch ranges stay consecutive.  A range inside one
    # event's slots reads those slot completions and moves with the event.
    ranges: list[list[int]] = []
    covered: set[int] = set()
    for uses in usage.uses.values():
        for use in uses:
            if use.width == 1 or not is_logical(use.value):
                continue
            first, last = use.value, use.value + use.width - 1
            if not is_logical(last):
                raise ValueError(f'flag range {first}-{last} leaves the logical block')
            covered.update(range(first, last + 1))
            owner = [eid for eid in events if eid <= first and last < eid + span[eid]]
            if owner:
                continue
            if any(first <= eid <= last for eid in events) or holders(first) or holders(last):
                raise ValueError(f'flag range {first}-{last} overlaps a logical event')
            ranges.append([first, last])
    ranges.sort()
    merged: list[list[int]] = []
    for first, last in ranges:
        if merged and first <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], last)
        else:
            merged.append([first, last])

    flags = []
    for value in sorted(literals - set(events)):
        if value in covered:
            continue  # a range operand: moves with its range or event unit
        uses = usage.uses.get(value, [])
        if not uses:
            others = sorted({use.call or '<expression>' for use in usage.other.get(value, [])})
            raise ValueError(f'logical boss ID {value} has no event-flag role ({others})')
        if holders(value):
            independent = any(use.kind == 'write' and use.state not in (None, 'OFF')
                              for use in uses)
            if not independent:
                raise ValueError(
                    f'logical flag {value} reads a slot completion of event {holders(value)}; '
                    'allocate it outside the event slots')
        flags.append(value)

    relocation = NativeFlagRelocation(arena_key)
    order = ([(eid, span[eid], 'event') for eid in events]
             + [(first, last - first + 1, 'range') for first, last in merged]
             + [(value, 1, 'flag') for value in flags])
    for logical, width, kind in sorted(order, key=lambda row: (row[0], row[2] != 'event')):
        unit = relocation._add(logical, width, kind)
        if kind == 'event':
            relocation.mapping[logical] = unit.native
        else:
            for offset in range(width):
                relocation.mapping[logical + offset] = unit.native + offset
    return relocation


def _insert_resets(text: str, flags: list[int]) -> str:
    if not flags:
        return text
    constructor = next((event for event in parse_events(text) if event.event_id == 0), None)
    if constructor is None:
        raise ValueError('relocated boss flags need a destination constructor')
    lines = text.splitlines()
    leading = set()
    for line in lines[constructor.first_line:]:
        match = re.fullmatch(r'\s*SetEventFlag\((\d+), OFF\);', line)
        if match is None:
            break
        leading.add(int(match[1]))
    resets = [f'    SetEventFlag({flag}, OFF);' for flag in flags if flag not in leading]
    lines[constructor.first_line:constructor.first_line] = resets
    return '\n'.join(lines) + '\n'


def relocate_route(arena_key: str, patched: str, common: str = ''
                   ) -> tuple[str, NativeFlagRelocation | None]:
    """Move a patched route's logical IDs into its arena's native window."""
    literals = {int(token) for token in LOGICAL_TOKEN.findall(patched)}
    if not literals:
        return patched, None
    occupied = sorted({int(token) for token in re.findall(r'(?<![\w.])\d{8}(?![\w.])', patched)}
                      & set(window(arena_key)))
    if occupied:
        raise ValueError(f'{arena_key} flag window already holds {occupied[:4]}')
    blocks = event_blocks(patched)
    relocation = _layout(arena_key, blocks, event_blocks(common) if common else {}, literals)
    result = LOGICAL_TOKEN.sub(lambda match: str(relocation.translate(int(match[0]))), patched)
    result = _insert_resets(result, relocation.flags())
    if LOGICAL_TOKEN.search(result):
        raise ValueError('logical boss IDs remain after native relocation')
    return result, relocation


def relocate_value(value, relocation: NativeFlagRelocation):
    """Translate the IDs a route's event text uses wherever its plan names them.

    Plans may also carry logical numbers the event text never uses: unused
    allocation fields, or MSB generator event IDs, which are not event flags.
    Those stay as they are.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        native = relocation.find(value) if is_logical(value) else None
        return value if native is None else native
    if isinstance(value, dict):
        return {key: relocate_value(item, relocation) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(relocate_value(item, relocation) for item in value)
    return value


def relocate_plan(plan: dict, relocation: NativeFlagRelocation | None) -> dict:
    """Translate a route plan with the relocation its event text received."""
    if relocation is None:
        return plan
    result = relocate_value(copy.deepcopy(plan), relocation)
    contract = result.get('boss_contract')
    if isinstance(contract, dict):
        contract['native_flag_relocation'] = relocation.record()
    return result
