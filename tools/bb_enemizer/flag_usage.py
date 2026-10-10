"""Event-flag usage of decompiled DarkScript event bodies.

Bloodborne event scripts reach event flags in more ways than ``EventFlag(X)``.
An event's own ID is the completion flag of its slot-0 instance, and slot ``N``
completes flag ``ID + N``.  ``ThisEvent()`` and ``ThisEventSlot()`` read those
completions without naming them.  Event values and batch writes cover a run of
consecutive flags from one literal, and initializer arguments carry flag IDs
into parameters of the callee.

``FlagUsage`` follows each literal of interest through those forms, including
parameter flow into local and common callees.  It reports how a literal is
used; it does not decide whether a flag group exists at runtime.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Callable, Iterator, Mapping

READS = {'EventFlag', 'WaitForEventFlag', 'ObjActEventFlag'}
WRITES = {'SetEventFlag', 'SetNetworkconnectedEventFlag'}
RANGE_READS = {'AnyBatchEventFlags', 'AllBatchEventFlags'}
RANGE_WRITES = {'BatchSetEventFlags', 'BatchSetNetworkconnectedEventFlags',
                'RandomlySetEventFlagInRange'}
VALUE_READS = {'EventValue'}
VALUE_WRITES = {'IncrementEventValue', 'ClearEventValue', 'EventValueOperation'}
INITIALIZERS = {'$InitializeEvent', 'InitializeEvent', '$InitializeCommonEvent',
                'InitializeCommonEvent'}
EVENT_STATE = {'SetEventState'}

_HEADER = re.compile(r'^\$Event\((\d+),\s*(\w+),\s*function\(([^)]*)\)')
_TOKEN = re.compile(r'\$?[A-Za-z_]\w*|\d+(?:\.\d+)?|"[^"]*"|\S')
_NAME = re.compile(r'\$?[A-Za-z_]\w*')
_INTEGER = re.compile(r'\d+')
_INITIALIZER = re.compile(r'\$?Initialize(?:Common)?Event\(\s*([^,\s)]+)\s*,\s*(\d+)')


@dataclass(frozen=True)
class FlagUse:
    """One way a literal reaches the event-flag store.

    ``kind`` is ``read`` or ``write``; ``width`` counts the consecutive flags
    the use covers from ``value`` (event values and batch ranges).  ``via``
    names the parameters the literal passed through, outermost first.
    """

    value: int
    kind: str
    event: int
    call: str
    statement: str
    width: int = 1
    state: str | None = None
    via: tuple[tuple[int, str], ...] = ()


@dataclass(frozen=True)
class OtherUse:
    """A literal of interest in a context that is not an event flag."""

    value: int
    event: int
    call: str
    argument: int
    statement: str
    via: tuple[tuple[int, str], ...] = ()


def _statements(block: str) -> Iterator[tuple[list[str], str]]:
    """Yield the tokens of each statement; calls may span several lines."""
    lines = [line for line in block.splitlines()[1:] if not line.strip().startswith('//')]
    text = '\n'.join(lines)
    tokens: list[str] = []
    start = depth = 0
    for match in _TOKEN.finditer(text):
        token = match[0]
        tokens.append(token)
        if token == '(':
            depth += 1
        elif token == ')':
            depth -= 1
        elif token in (';', '{', '}') and depth == 0:
            yield tokens, text[start:match.end()].strip()
            tokens, start = [], match.end()
    if tokens:
        yield tokens, text[start:].strip()


def _arguments(tokens: list[str], start: int) -> list[str]:
    """Arguments of the call whose ``(`` is ``tokens[start]``."""
    depth = 0
    arguments: list[str] = []
    current: list[str] = []
    for token in tokens[start:]:
        if token == '(':
            depth += 1
            if depth > 1:
                current.append(token)
        elif token == ')':
            depth -= 1
            if depth == 0:
                arguments.append(''.join(current))
                return arguments
            current.append(token)
        elif token == ',' and depth == 1:
            arguments.append(''.join(current))
            current = []
        else:
            current.append(token)
    raise ValueError('unbalanced call in event body')


def _calls(tokens: list[str], wanted: Callable[[str, int], bool]
           ) -> Iterator[tuple[str, str, int, list[str]]]:
    """Yield (token, innermost call, argument index, call arguments)."""
    stack: list[list] = []
    previous = None
    for index, token in enumerate(tokens):
        if token == '(':
            name = previous if previous and _NAME.fullmatch(previous) else ''
            stack.append([name, 0, index])
        elif token == ')':
            if stack:
                stack.pop()
        elif token == ',':
            if stack:
                stack[-1][1] += 1
        elif wanted(token, index):
            if stack:
                name, argument, at = stack[-1]
                yield token, name, argument, _arguments(tokens, at)
            else:
                yield token, '', -1, []
        previous = token


def parse_header(block: str) -> tuple[int, str, list[str]]:
    """Return the event ID, rest behavior and parameter names of a block."""
    match = _HEADER.match(block.splitlines()[0])
    if match is None:
        raise ValueError('unrecognized event declaration: ' + block.splitlines()[0])
    return int(match[1]), match[2], [p.strip() for p in match[3].split(',') if p.strip()]


def _integer(text: str) -> int | None:
    return int(text) if _INTEGER.fullmatch(text) else None


class FlagUsage:
    """Flag reads, writes and event identities of the literals of interest.

    ``blocks`` maps event IDs to declarations in one event file; ``common``
    supplies callees that file may initialize.  ``interesting`` selects the
    literals to follow (by default every integer literal).
    """

    def __init__(self, blocks: Mapping[int, str], common: Mapping[int, str] | None = None,
                 interesting: Callable[[int], bool] = lambda value: True):
        self.blocks = dict(blocks)
        self.common = dict(common or {})
        self.interesting = interesting
        self.slots: dict[int, set[int]] = defaultdict(set)
        self.dynamic_slots: set[int] = set()
        self.initializations: dict[int, list[str]] = defaultdict(list)
        self.uses: dict[int, list[FlagUse]] = defaultdict(list)
        self.self_reads: dict[int, list[str]] = defaultdict(list)
        self.other: dict[int, list[OtherUse]] = defaultdict(list)
        self.definitions = set(self.blocks)
        self._parameters: dict[int, tuple[list[str], dict[str, list]]] = {}
        self._analyze()

    # Parameter flow -------------------------------------------------------
    def _callee(self, event: int) -> tuple[list[str], dict[str, list]] | None:
        if event not in self._parameters:
            block = self.blocks.get(event, self.common.get(event))
            if block is None:
                return None
            _, _, names = parse_header(block)
            uses: dict[str, list] = defaultdict(list)
            wanted = set(names)
            for tokens, statement in _statements(block):
                def match(token: str, index: int, tokens=tokens) -> bool:
                    return token in wanted and not (
                        index + 1 < len(tokens) and tokens[index + 1] == '(')
                for token, call, argument, arguments in _calls(tokens, match):
                    uses[token].append((call, argument, arguments, statement))
            self._parameters[event] = (names, uses)
        return self._parameters[event]

    # Classification -------------------------------------------------------
    def _classify(self, value: int, call: str, argument: int, arguments: list[str],
                  statement: str, event: int, via: tuple = (), depth: int = 0) -> None:
        def record(kind: str, width: int = 1, state: str | None = None) -> None:
            self.uses[value].append(FlagUse(value, kind, event, call, statement,
                                            width, state, via))

        def other() -> None:
            self.other[value].append(OtherUse(value, event, call, argument, statement, via))

        if depth > 8:
            raise ValueError(f'parameter flow of {value} is too deep')
        if call in READS and argument == 0:
            record('read')
        elif call in WRITES and argument == 0:
            record('write', state=arguments[1].strip() if len(arguments) > 1 else None)
        elif call in RANGE_READS | RANGE_WRITES and argument in (0, 1):
            first, last = (_integer(text) for text in arguments[:2])
            kind = 'read' if call in RANGE_READS else 'write'
            if argument == 1:
                return  # recorded from the first operand
            if first is None or last is None or last < first:
                raise ValueError(f'unresolved flag range at {statement!r}')
            record(kind, last - first + 1,
                   arguments[2].strip() if call in RANGE_WRITES and len(arguments) > 2 else None)
        elif call in VALUE_READS | VALUE_WRITES:
            if argument != 0:
                other()
                return
            bits = _integer(arguments[1]) if len(arguments) > 1 else None
            if bits is None:
                raise ValueError(f'unresolved event value width at {statement!r}')
            record('read' if call in VALUE_READS else 'write', bits)
        elif call in INITIALIZERS:
            if argument == 1:
                return  # an event identity; collected with the initializer scan
            if argument == 0:
                other()
                return
            callee = _integer(arguments[1]) if len(arguments) > 1 else None
            found = self._callee(callee) if callee is not None else None
            if found is None:
                other()
                return
            names, uses = found
            index = argument - 2
            if index >= len(names):
                other()
                return
            name = names[index]
            flows = uses.get(name, [])
            if not flows:
                other()
            # Bind the callee's parameters to this initializer's arguments so
            # ranges and widths spelled with parameters still resolve.
            bound = dict(zip(names, (text.strip() for text in arguments[2:])))
            for inner_call, inner_argument, inner_arguments, inner_statement in flows:
                resolved = [bound.get(text.strip(), text) for text in inner_arguments]
                self._classify(value, inner_call, inner_argument, resolved,
                               inner_statement, callee, via + ((callee, name),), depth + 1)
        elif call in EVENT_STATE and argument == 0:
            other()
        elif call == '$Event':
            return
        else:
            other()

    def _analyze(self) -> None:
        for event, block in self.blocks.items():
            for line in block.splitlines()[1:]:
                if line.strip().startswith('//'):
                    continue
                for slot, target in _INITIALIZER.findall(line):
                    target = int(target)
                    self.initializations[target].append(line.strip())
                    literal = _integer(slot)
                    if literal is None:
                        self.dynamic_slots.add(target)
                    else:
                        self.slots[target].add(literal)
        for event, block in self.blocks.items():
            for tokens, statement in _statements(block):
                def match(token: str, index: int) -> bool:
                    return _INTEGER.fullmatch(token) is not None and self.interesting(int(token))
                for token, call, argument, arguments in _calls(tokens, match):
                    self._classify(int(token), call, argument, arguments, statement, event)
                if 'ThisEvent' in statement:
                    self.self_reads[event].append(statement)

    # Queries --------------------------------------------------------------
    def completions(self, event: int) -> set[int]:
        """Flags the initialized instances of ``event`` complete."""
        return {event + slot for slot in self.slots.get(event, ())}

    def reads(self, value: int) -> list[FlagUse]:
        return [use for use in self.uses.get(value, ()) if use.kind == 'read']

    def writes(self, value: int) -> list[FlagUse]:
        return [use for use in self.uses.get(value, ()) if use.kind == 'write']

    def read_flags(self) -> set[int]:
        """Every flag some use or self-read reads, expanding ranges."""
        result = {flag for uses in self.uses.values() for use in uses if use.kind == 'read'
                  for flag in range(use.value, use.value + use.width)}
        for event, statements in self.self_reads.items():
            if any('ThisEventSlot()' in statement for statement in statements):
                result |= self.completions(event) or {event}
            if any(re.search(r'ThisEvent\(\)', statement) for statement in statements):
                result.add(event)
        return result
