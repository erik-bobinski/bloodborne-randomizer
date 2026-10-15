"""Measure the claims in docs/SPEC-cleanroom-bnd4.md against a Bloodborne dump.

Clean-room evidence tool, written from the bytes of the game's bundles only: no SoulsFormats or
SoulsFormatsNEXT source was consulted, and none may be pasted into it.

    python -I tools/cleanroom/bnd4/bnd4_probe.py <CUSA03173 dir>            # every *bnd.dcx (~10 min)
    python -I tools/cleanroom/bnd4/bnd4_probe.py <CUSA03173 dir> --kinds ffxbnd,luabnd,parambnd
    python -I tools/cleanroom/bnd4/bnd4_probe.py --dir <folder searched recursively for *bnd.dcx>

Exit 1 if any MEASURED claim fails. The decisive check is "rebuild identical": each bundle is
re-laid-out from its parsed pieces using only the spec's rules and compared byte for byte.
"""
from __future__ import annotations

import argparse
import collections
import os
import struct
import sys
import zlib

HEADER_CONST = bytes.fromhex("0000000000000100")  # bytes 0x04..0x0B
ENTRY = struct.Struct("<IiQQIiI")                    # 36 bytes


def undcx(raw):
    if raw[:4] != b"DCX\0" or raw[0x28:0x2C] != b"DFLT":
        return None
    usize, csize = struct.unpack(">II", raw[0x1C:0x24])
    body = zlib.decompress(raw[0x4C:0x4C + csize])
    assert len(body) == usize
    return body


def wend(b, o):
    i = b.find(b"\0\0", o)
    while i != -1 and (i - o) % 2:
        i = b.find(b"\0\0", i + 1)
    return i + 2


def parse(b):
    n = struct.unpack_from("<I", b, 0xC)[0]
    esz = struct.unpack_from("<Q", b, 0x20)[0]
    files = []
    for k in range(n):
        flags, minus1, csz, usz, off, fid, noff = ENTRY.unpack_from(b, 0x40 + k * esz)
        name = b[noff:wend(b, noff) - 2].decode("utf-16-le")
        files.append(dict(flags=flags, minus1=minus1, csize=csz, usize=usz, off=off, id=fid, name=name,
                          noff=noff, data=b[off:off + csz]))
    return dict(n=n, esz=esz, version=b[0x18:0x20], unicode=b[0x30], fmt=b[0x31], ext=b[0x32],
                tail=b[0x33:0x40], const=b[4:12], hsize=struct.unpack_from("<Q", b, 0x10)[0],
                data_start=struct.unpack_from("<Q", b, 0x28)[0], files=files)


def build(version, fmt, files):
    """Canonical BND4 (format 0x74/0x54 family, UTF-16 names, no hash table) from pieces."""
    n = len(files)
    names = bytearray()
    name_offs = []
    base = 0x40 + 36 * n
    for f in files:
        name_offs.append(base + len(names))
        names += f["name"].encode("utf-16-le") + b"\0\0"
    data_start = base + len(names)
    pos = data_start
    offs = []
    for f in files:
        if f["data"]:
            pos = (pos + 15) // 16 * 16
        offs.append(pos)
        pos += len(f["data"])
    out = bytearray(b"BND4" + HEADER_CONST + struct.pack("<IQ", n, 0x40) + version
                    + struct.pack("<QQ", 36, data_start) + bytes([1, fmt, 0, 0]) + bytes(12))
    for f, o, no in zip(files, offs, name_offs):
        out += ENTRY.pack(f["flags"], -1, len(f["data"]), len(f["data"]), o, f["id"], no)
    out += names
    for f, o in zip(files, offs):
        out += bytes(o - len(out)) + f["data"]
    return bytes(out)


def check(b, c, kind):
    def t(label, ok):
        c[("ok " if ok else "FAIL ") + label] += 1

    p = parse(b)
    t("bytes 0x04..0x0B constant", p["const"] == HEADER_CONST)
    t("header size 0x40, entry size 36", p["hsize"] == 0x40 and p["esz"] == 36)
    t("version 07D7R6 or 10G29R1", p["version"] in (b"07D7R6\0\0", b"10G29R1\0"))
    t("unicode 1, format 0x74/0x54, extended 0", p["unicode"] == 1 and p["fmt"] in (0x74, 0x54) and p["ext"] == 0)
    t("0x33..0x3F zero (no hash table)", not any(p["tail"]))
    F = p["files"]
    t("entry flags 0x40, second word -1", all(f["flags"] == 0x40 and f["minus1"] == -1 for f in F))
    t("no per-file compression", all(f["csize"] == f["usize"] for f in F))
    pos = 0x40 + 36 * p["n"]
    ok = True
    for f in F:
        ok &= f["noff"] == pos
        pos = wend(b, f["noff"])
    t("names contiguous after entries", ok)
    t("+0x28 == end of names", p["data_start"] == pos)
    ids = [f["id"] for f in F]
    t("ids strictly ascending", all(a < b2 for a, b2 in zip(ids, ids[1:])))
    t("rebuild identical", build(p["version"], p["fmt"], F) == b)
    c["kind " + kind] += 1


def walk(root, kinds=None):
    for r, ds, fs in os.walk(root):
        for f in sorted(fs):
            if not f.endswith("bnd.dcx"):
                continue
            kind = f.split(".")[-2]
            if kinds and kind not in kinds:
                continue
            yield os.path.join(r, f), kind


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("game_root", nargs="?")
    ap.add_argument("--kinds")
    ap.add_argument("--dir")
    a = ap.parse_args()
    root = a.dir or (os.path.join(a.game_root, "dvdroot_ps4") if a.game_root else None)
    if not root:
        ap.error("give <game_root> or --dir")
    if not os.path.isdir(root):
        ap.error("input directory does not exist: " + root)
    kinds = set(a.kinds.split(",")) if a.kinds else None
    c = collections.Counter()
    for path, kind in walk(root, kinds):
        b = undcx(open(path, "rb").read())
        if b is None or b[:4] != b"BND4":
            c["FAIL matching file is not DFLT/BND4"] += 1
            continue
        c["files examined"] += 1
        check(b, c, kind)
    if not c["files examined"]:
        c["FAIL no matching files examined"] += 1
    for k in sorted(c):
        print("  %-48s %d" % (k, c[k]))
    return 1 if any(k.startswith("FAIL") for k in c) else 0


if __name__ == "__main__":
    sys.exit(main())
