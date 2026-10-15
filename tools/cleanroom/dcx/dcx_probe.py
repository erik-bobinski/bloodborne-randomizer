"""Measure the DCX claims in docs/SPEC-cleanroom-bnd4.md (section 2) against a Bloodborne dump.

Clean-room evidence tool, written from the game's file bytes only; no SoulsFormats source.

    python -I tools/cleanroom/dcx/dcx_probe.py <CUSA03173 dir>         # headers and streams of every DCX
    python -I tools/cleanroom/dcx/dcx_probe.py --dir <folder>          # check written files

Exit 1 if any MEASURED claim fails.
"""
from __future__ import annotations

import argparse
import collections
import os
import struct
import sys
import zlib

# Bytes 0x00..0x1B and 0x24..0x4B. The two templates differ only at 0x10..0x17.
COMMON = bytes.fromhex("44435800000100000000001800000024000000440000004c44435300")
ALT = bytes.fromhex("44435800000100000000001800000024000000240000002c44435300")
TAIL = bytes.fromhex("4443500044464c54000000200900000000000000000000000000000000010100444341000000000" "8")


def validate_stream(h, usize, csize):
    """Check exactly one complete zlib stream with bounded input/output buffers."""
    decoder = zlib.decompressobj()
    decoded = 0
    remaining = csize
    try:
        while remaining:
            block = h.read(min(65536, remaining))
            if not block:
                return "truncated compressed payload"
            remaining -= len(block)
            while block:
                decoded += len(decoder.decompress(block, 65536))
                if decoded > usize:
                    return "decoded size exceeds declared size"
                if decoder.eof:
                    if decoder.unused_data or remaining:
                        return "unused bytes after zlib stream"
                    break
                block = decoder.unconsumed_tail
        if not decoder.eof:
            return "incomplete zlib stream"
        if decoded != usize:
            return "decoded size differs from declared size"
        if h.read(1):
            return "bytes after compressed payload"
    except zlib.error as exc:
        return "invalid zlib stream: %s" % exc
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("game_root", nargs="?")
    ap.add_argument("--dir")
    a = ap.parse_args()
    root = a.dir or (os.path.join(a.game_root, "dvdroot_ps4") if a.game_root else None)
    if not root:
        ap.error("give <game_root> or --dir")
    c = collections.Counter()
    if not os.path.isdir(root):
        print("FAIL input directory does not exist: %s" % root)
        return 1
    for r, ds, fs in os.walk(root):
        for f in fs:
            p = os.path.join(r, f)
            with open(p, "rb") as h:
                b = h.read(0x4E)
            if b[:4] != b"DCX\0":
                if f.lower().endswith(".dcx"):
                    c["FAIL unsupported .dcx format"] += 1
                continue
            c["dcx files"] += 1
            if len(b) < 0x4E:
                c["FAIL truncated DCX header or stream"] += 1
                continue
            head = b[:0x1C]
            c["template common" if head == COMMON else "template alt (0x24/0x2C)" if head == ALT
              else "FAIL unknown header"] += 1
            c["ok DFLT tail constant" if b[0x24:0x4C] == TAIL else "FAIL DFLT tail"] += 1
            usize, csize = struct.unpack(">II", b[0x1C:0x24])
            if os.path.getsize(p) != 0x4C + csize or b[0x4C:0x4E] != b"\x78\xda":
                c["FAIL stream placement"] += 1
                continue
            with open(p, "rb") as h:
                h.seek(0x4C)
                error = validate_stream(h, usize, csize)
            c["FAIL " + error if error else "ok one complete zlib stream and decoded size"] += 1
    if not c["dcx files"]:
        c["FAIL no DCX files examined"] += 1
    for k in sorted(c):
        print("  %-48s %d" % (k, c[k]))
    return 1 if any(k.startswith("FAIL") for k in c) else 0


if __name__ == "__main__":
    sys.exit(main())
