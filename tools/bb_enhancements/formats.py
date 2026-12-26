"""The few Bloodborne containers these passes read and write (DCX/DFLT, BND4, PARAM, FMG)."""
from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass


@dataclass(frozen=True)
class Dcx:
    data: bytes
    header: bytes
    sizes: int

    @classmethod
    def read(cls, raw: bytes) -> "Dcx":
        if raw[:4] != b"DCX\0" or raw[0x28:0x2C] != b"DFLT":
            raise ValueError("expected a DCX/DFLT archive")
        sizes, tail = raw.index(b"DCS\0"), raw.index(b"DCA\0")
        full, packed = struct.unpack_from(">II", raw, sizes + 4)
        start = tail + struct.unpack_from(">I", raw, tail + 4)[0]
        data = zlib.decompress(raw[start:start + packed])
        if len(data) != full:
            raise ValueError("DCX size does not match its header")
        return cls(data, raw[:start], sizes)

    def pack(self, data: bytes, level: int = 9) -> bytes:
        body = zlib.compress(data, level)
        header = bytearray(self.header)
        struct.pack_into(">II", header, self.sizes + 4, len(data), len(body))
        return bytes(header) + body


def _text(data: bytes, offset: int) -> str:
    end = offset
    while data[end:end + 2] != b"\0\0":
        end += 2
    return data[offset:end].decode("utf-16le")


@dataclass(frozen=True)
class Entry:
    flags: int
    id: int
    path: str
    data: memoryview

    @property
    def name(self) -> str:
        return self.path.rsplit("\\", 1)[-1].lower()


class Bnd4:
    """The uncompressed-entry, 64-bit, UTF-16, id+name BND4 the game ships."""

    ENTRY = struct.Struct("<iiqqIiI")

    def __init__(self, data: bytes) -> None:
        if data[:4] != b"BND4":
            raise ValueError("expected a BND4 binder")
        count, header, _version, size = struct.unpack_from("<iq8sq", data, 12)
        if header != 64 or size != self.ENTRY.size or data[48:52] != b"\x01\x74\0\0":
            raise ValueError("unsupported BND4 layout")
        self.head = data[:64]
        view = memoryview(data)
        self.offsets: dict[str, tuple[int, int]] = {}
        self.entries: list[Entry] = []
        for index in range(count):
            flags, minus, packed, full, offset, ident, name = self.ENTRY.unpack_from(
                data, 64 + index * size)
            if minus != -1 or packed != full or offset + full > len(data):
                raise ValueError("unsupported BND4 entry")
            entry = Entry(flags, ident, _text(data, name), view[offset:offset + full])
            self.entries.append(entry)
            self.offsets[entry.path.rsplit("\\", 1)[-1]] = (offset, full)

    def pack(self) -> bytes:
        """Rebuild the binder; entries are ordered by id, as the game's are."""
        entries = sorted(self.entries, key=lambda entry: entry.id)
        if len({entry.id for entry in entries}) != len(entries):
            raise ValueError("BND4 entry ids must be unique")
        names, table = bytearray(), []
        base = 64 + len(entries) * self.ENTRY.size
        for entry in entries:
            table.append(base + len(names))
            names += entry.path.encode("utf-16le") + b"\0\0"
        start = (base + len(names) + 15) & ~15
        head = bytearray(self.head)
        struct.pack_into("<i", head, 12, len(entries))
        struct.pack_into("<q", head, 40, base + len(names))
        out = bytearray(start)
        for index, (entry, name) in enumerate(zip(entries, table)):
            out += bytes(-len(out) % 16)
            self.ENTRY.pack_into(out, 64 + index * self.ENTRY.size, entry.flags, -1,
                                 len(entry.data), len(entry.data), len(out), entry.id, name)
            out += entry.data
        out[:64] = head
        out[base:base + len(names)] = names
        return bytes(out)


def param_rows(binder: Bnd4, data: bytes, name: str, size: int) -> dict[int, int]:
    """Row id -> absolute offset of its ``size``-byte record.

    ItemLotParam holds a few repeated ids. Which copy the game reads is not
    established, so repeated ids are left out and nothing edits them.
    """
    base, length = binder.offsets[name]
    count = struct.unpack_from("<H", data, base + 10)[0]
    rows: dict[int, int] = {}
    repeated, offsets = set(), []
    for index in range(count):
        ident, _pad, offset = struct.unpack_from("<Iiq", data, base + 64 + 24 * index)
        if ident in rows:
            repeated.add(ident)
        rows[ident] = base + offset
        offsets.append(base + offset)
    offsets.sort()
    if (any(b - a != size for a, b in zip(offsets, offsets[1:]))
            or offsets[-1] + size > base + length):
        raise ValueError(f"{name} rows are not {size} bytes")
    return {ident: offset for ident, offset in rows.items() if ident not in repeated}


def add_rows(table: bytes, size: int, rows: dict[int, bytes]) -> bytes:
    """Return the PARAM with ``rows`` (id -> ``size``-byte record, no name) put in by id."""
    count = struct.unpack_from("<H", table, 10)[0]
    old = [struct.unpack_from("<Iiqq", table, 64 + 24 * index) for index in range(count)]
    if set(rows) & {row[0] for row in old} or any(len(data) != size for data in rows.values()):
        raise ValueError("new rows must have new ids and the table's own row size")
    if count + len(rows) > 0xFFFF:
        raise ValueError("too many rows for one table")
    records = [(ident, pad, table[offset:offset + size], name) for ident, pad, offset, name in old]
    for ident, data in sorted(rows.items()):
        # Not all of the game's own tables are in order, so this only has to be tidy.
        place = next((index for index, row in enumerate(records) if row[0] > ident), len(records))
        records.insert(place, (ident, 0, data, 0))
    start = min(row[2] for row in old)
    tail = max(row[2] for row in old) + size            # row names
    new_start = start + 24 * len(rows)
    moved = new_start + size * len(records) - tail
    out = bytearray(table[:64])
    struct.pack_into("<H", out, 10, len(records))
    if struct.unpack_from("<I", table, 0)[0] == tail:
        struct.pack_into("<I", out, 0, tail + moved)
    if struct.unpack_from("<q", table, 48)[0] == start:
        struct.pack_into("<q", out, 48, new_start)
    for index, (ident, pad, _data, name) in enumerate(records):
        out += struct.pack("<Iiqq", ident, pad, new_start + size * index, name + moved if name else 0)
    out += table[64 + 24 * count:start]
    for _ident, _pad, data, _name in records:
        out += data
    return bytes(out + table[tail:])


def fmg_text(data: bytes) -> dict[int, str]:
    groups, strings = struct.unpack_from("<i", data, 12)[0], struct.unpack_from("<q", data, 24)[0]
    text = {}
    for group in range(groups):
        first, low, high = struct.unpack_from("<iii", data, 40 + 16 * group)
        for ident in range(low, high + 1):
            offset = struct.unpack_from("<q", data, strings + 8 * (first + ident - low))[0]
            if offset > 0:
                text[ident] = _text(data, offset)
    return text
