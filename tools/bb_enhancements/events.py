"""Read, edit and write the game's compiled event scripts (EMEVD)."""
from __future__ import annotations

import struct
from dataclasses import dataclass, field

from .formats import Dcx

Key = tuple[int, int]
INITIALIZE: Key = (2000, 0)
SKIP_IF_EQUAL: Key = (1000, 5)
NOTHING: Key = (1000, 3)
# Instructions whose first byte says how many of the next instructions to skip.
RELATIVE_SKIPS = frozenset({(1000, 1), (1000, 3), (1000, 5), (1000, 7), (1003, 1), (1003, 3),
                            (1003, 5), (1003, 7), (1003, 9), (1003, 11), (1003, 14),
                            (1005, 1)})


@dataclass
class Instruction:
    bank: int
    ident: int
    args: bytes = b""
    layer: int = -1

    @property
    def key(self) -> Key:
        return self.bank, self.ident

    def number(self, offset: int) -> int | None:
        """The 32-bit argument at ``offset``, or None past the end."""
        if offset + 4 > len(self.args):
            return None
        return struct.unpack_from("<i", self.args, offset)[0]


@dataclass
class Parameter:
    """Copies ``size`` bytes of the starter's arguments into one instruction."""
    instruction: int
    target: int
    source: int
    size: int
    unknown: int = 0


@dataclass
class Event:
    ident: int
    rest: int = 0
    instructions: list[Instruction] = field(default_factory=list)
    parameters: list[Parameter] = field(default_factory=list)

    def sources(self, index: int) -> dict[int, int]:
        """Argument offset -> starter offset, for one instruction."""
        return {p.target: p.source for p in self.parameters if p.instruction == index}

    def insert(self, index: int, instruction: Instruction,
               parameters: tuple[tuple[int, int, int], ...] = ()) -> None:
        """Insert before ``index``, keeping skips and starter arguments pointing where they did.

        A skip that lands exactly on ``index`` lands on the new instruction, so a guard put in
        front of an instruction also covers the paths that jump to it.
        """
        for position, existing in enumerate(self.instructions[:index]):
            if existing.key in RELATIVE_SKIPS:
                count = existing.args[0]
                if any(p.instruction == position and p.target == 0 for p in self.parameters):
                    raise ValueError(f"event {self.ident} has a skip of variable length")
                if position + 1 + count > index:
                    if count == 255:
                        raise ValueError(f"event {self.ident} has a skip that cannot grow")
                    existing.args = bytes([count + 1]) + existing.args[1:]
        for parameter in self.parameters:
            if parameter.instruction >= index:
                parameter.instruction += 1
        self.instructions.insert(index, instruction)
        self.parameters.extend(Parameter(index, *p) for p in parameters)

    def blank(self, index: int) -> None:
        """Turn an instruction into "skip 0 lines", which the game's own scripts also contain."""
        self.instructions[index] = Instruction(*NOTHING, bytes(4), self.instructions[index].layer)
        self.parameters = [p for p in self.parameters if p.instruction != index]


class Script:
    """One event file. ``pack`` returns the original bytes when nothing was edited."""

    def __init__(self, data: bytes) -> None:
        if data[:4] != b"EVD\0" or struct.unpack_from("<i", data, 12)[0] != len(data):
            raise ValueError("unsupported event script")
        self.head = data[:12]
        head = struct.unpack_from("<16q", data, 16)
        (event_count, event_at, step_count, step_at, extra, _extra_at, layer_count, layer_at,
         value_count, value_at, link_count, link_at, args_size, args_at, text_size, text_at) = head
        if extra or layer_count:
            raise ValueError("unsupported event script sections")
        self.links = data[link_at:link_at + 8 * link_count]
        self.text = data[text_at:text_at + text_size]
        self.events: list[Event] = []
        used = 0
        for index in range(event_count):
            ident, steps, first, values, value_first, _pad, rest, _pad2 = struct.unpack_from(
                "<4q4i", data, event_at + 48 * index)
            event = Event(ident, rest)
            for step in range(steps):
                bank, number, size, offset, _pad, layer = struct.unpack_from(
                    "<iiqiiq", data, step_at + first + 32 * step)
                begin = args_at + offset
                event.instructions.append(Instruction(
                    bank, number, bytes(data[begin:begin + size]) if size else b"", layer))
            for value in range(values):
                event.parameters.append(Parameter(*struct.unpack_from(
                    "<qqqii", data, value_at + value_first + 32 * value)))
            used += steps
            self.events.append(event)
        if used != step_count:
            raise ValueError("event script instructions are not owned by its events")
        if self.pack() != data:
            raise ValueError("event script cannot be rewritten exactly")

    def event(self, ident: int) -> Event | None:
        return next((event for event in self.events if event.ident == ident), None)

    def starters(self, ident: int) -> list[Instruction]:
        """Every instruction in this file that starts event ``ident``."""
        return [step for event in self.events for step in event.instructions
                if step.key == INITIALIZE and step.number(4) == ident]

    def pack(self) -> bytes:
        events, steps, args, values = bytearray(), bytearray(), bytearray(), bytearray()
        for event in self.events:
            events += struct.pack("<4q4i", event.ident, len(event.instructions), len(steps),
                                  len(event.parameters),
                                  len(values) if event.parameters else -1, 0, event.rest, 0)
            for step in event.instructions:
                steps += struct.pack("<iiqiiq", step.bank, step.ident, len(step.args),
                                     len(args) if step.args else -1, 0, step.layer)
                args += step.args + bytes(-len(step.args) % 4)
            for value in event.parameters:
                values += struct.pack("<qqqii", value.instruction, value.target, value.source,
                                      value.size, value.unknown)
        args += bytes(-len(args) % 16)
        sections = []
        offset = 144
        for block in (events, steps, b"", b"", args, values, self.links, self.text):
            sections.append(offset)
            offset += len(block)
        event_at, step_at, extra_at, layer_at, args_at, value_at, link_at, text_at = sections
        header = struct.pack(
            "<16q", len(self.events), event_at, len(steps) // 32, step_at, 0, extra_at, 0,
            layer_at, len(values) // 32, value_at, len(self.links) // 8, link_at, len(args),
            args_at, len(self.text), text_at)
        body = bytes(events + steps + args + values + self.links + self.text)
        return self.head + struct.pack("<i", 144 + len(body)) + header + body


def read_script(raw: bytes) -> tuple[Dcx, Script]:
    archive = Dcx.read(raw)
    return archive, Script(archive.data)
