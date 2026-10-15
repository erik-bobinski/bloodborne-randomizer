#!/usr/bin/env python3
"""Print the SHA-256 of a DCX file's decompressed body.

A binder's identity is its body. The compressed bytes depend on the zlib
build inside whichever .NET runtime wrote them (the same plan and source give
different .dcx bytes on .NET 9 and .NET 10), so a pin on them can only ever
pass on one runtime. Bloodborne DCX is one layout: a 0x4C-byte big-endian
header (decompressed size at 0x1C, compressed size at 0x20) and one zlib
stream (docs/SPEC-cleanroom-bnd4.md section 2).

usage: dcx_body_sha256.py <file.dcx>
"""
from __future__ import annotations

import hashlib
import struct
import sys
import zlib
from pathlib import Path


def body(data: bytes) -> bytes:
    if len(data) < 0x4C or data[:4] != b"DCX\0":
        raise ValueError("not a DCX file")
    usize, csize = struct.unpack_from(">II", data, 0x1C)
    if 0x4C + csize != len(data):
        raise ValueError(f"compressed size {csize} does not end at the file end")
    decoder = zlib.decompressobj()
    out = decoder.decompress(data[0x4C:])
    if not decoder.eof or decoder.unused_data or len(out) != usize:
        raise ValueError(f"stream decodes to {len(out)} bytes, header says {usize}")
    return out


def body_sha256(path: Path) -> str:
    return hashlib.sha256(body(path.read_bytes())).hexdigest()


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    try:
        print(body_sha256(Path(argv[0])))
    except (OSError, ValueError) as exc:
        print(f"ERROR: {argv[0]}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
