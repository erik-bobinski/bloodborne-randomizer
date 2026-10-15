"""Measure the claims in docs/SPEC-cleanroom-fmg-luainfo.md (FMG half) against a Bloodborne dump.

Clean-room evidence tool, written from the game's message files only; no SoulsFormats source.

    python -I tools/cleanroom/fmg/fmg_probe.py <CUSA03173 dir>      # every .fmg in every msgbnd
    python -I tools/cleanroom/fmg/fmg_probe.py --dir <folder>       # msgbnds written by a tool

Exit 1 if any MEASURED claim fails. "rebuild identical" re-lays-out each file from its
(id, text-or-null) entries and compares everything up to the zero tail, whose length has no rule.
"""
from __future__ import annotations

import argparse
import collections
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bnd4"))
from bnd4_probe import parse as parse_bnd4, undcx  # noqa: E402


def wend(d, o):
    i = d.find(b"\0\0", o)
    while i != -1 and (i - o) % 2:
        i = d.find(b"\0\0", i + 1)
    return i + 2


def read(d):
    """-> (header dict, [(id, text or None)], end of last string)."""
    ngroups, nstrings, ff = struct.unpack_from("<III", d, 0xC)
    soff, zero = struct.unpack_from("<QQ", d, 0x18)
    groups = [struct.unpack_from("<iiii", d, 0x28 + 16 * k) for k in range(ngroups)]
    offs = [struct.unpack_from("<Q", d, soff + 8 * k)[0] for k in range(nstrings)]
    entries, pos = [], soff + 8 * nstrings
    for first_index, first, last, _ in groups:
        for k, eid in enumerate(range(first, last + 1)):
            o = offs[first_index + k]
            if o:
                pos = wend(d, o)
                entries.append((eid, d[o:pos - 2].decode("utf-16-le")))
            else:
                entries.append((eid, None))
    return dict(head=d[:4], size=struct.unpack_from("<I", d, 4)[0], b8=d[8:12], ff=ff, zero=zero,
                groups=groups, soff=soff, offs=offs), entries, pos


def build(entries):
    """Canonical FMG v2 from (id, text or None), ids ascending. No tail."""
    entries = sorted(entries)
    groups, run = [], None
    for k, (eid, _) in enumerate(entries):
        if run and eid == run[2] + 1:
            run[2] = eid
        else:
            run = [k, eid, eid]
            groups.append(run)
    soff = 0x28 + 16 * len(groups)
    pos = soff + 8 * len(entries)
    table, text = bytearray(), bytearray()
    for _, s in entries:
        if s is None:
            table += struct.pack("<Q", 0)
        else:
            table += struct.pack("<Q", pos + len(text))
            text += s.encode("utf-16-le") + b"\0\0"
    body = b"".join(struct.pack("<iiii", g[0], g[1], g[2], 0) for g in groups) + table + text
    size = 0x28 + len(body)
    return (bytes([0, 0, 2, 0]) + struct.pack("<I", size) + bytes([1, 0, 0, 0])
            + struct.pack("<IIIQQ", len(groups), len(entries), 0xFF, soff, 0) + body)


def check(d, c):
    def t(label, ok):
        c[("ok " if ok else "FAIL ") + label] += 1

    h, entries, end = read(d)
    t("header 00 00 02 00, 01 00 00 00, +0x14 0xFF, +0x20 0",
      h["head"] == b"\0\0\x02\0" and h["b8"] == b"\x01\0\0\0" and h["ff"] == 0xFF and h["zero"] == 0)
    t("groups at 0x28, string offsets right after", h["soff"] == 0x28 + 16 * len(h["groups"]))
    run, ok = 0, True
    for k, (fi, a, b, pad) in enumerate(h["groups"]):
        ok &= fi == run and a <= b and pad == 0 and (k == 0 or a > h["groups"][k - 1][2] + 1)
        run += b - a + 1
    t("groups: running index, maximal ascending runs", ok and run == len(h["offs"]))
    t("tail is zero bytes", not any(d[end:]))
    rebuilt = build(entries)
    # the size field covers the tail, so compare it separately from the rest
    t("rebuild identical (except size field and tail)", rebuilt[:4] == d[:4] and rebuilt[8:] == d[8:end])
    t("size field == file length", h["size"] == len(d))
    c["entries"] += len(entries)
    c["entries with null text"] += sum(1 for _, s in entries if s is None)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("game_root", nargs="?")
    ap.add_argument("--dir")
    a = ap.parse_args()
    root = a.dir or (os.path.join(a.game_root, "dvdroot_ps4") if a.game_root else None)
    if not root:
        ap.error("give <game_root> or --dir")
    if not os.path.isdir(root):
        ap.error("input directory does not exist: " + root)
    c = collections.Counter()
    for r, ds, fs in os.walk(root):
        for f in fs:
            if f.endswith(".msgbnd.dcx"):
                b = undcx(open(os.path.join(r, f), "rb").read())
                if not b or b[:4] != b"BND4":
                    c["FAIL matching bundle is not DFLT/BND4"] += 1
                    continue
                for x in parse_bnd4(b)["files"]:
                    if x["name"].lower().endswith(".fmg"):
                        c["files"] += 1
                        check(x["data"], c)
    if not c["files"]:
        c["FAIL no matching files examined"] += 1
    for k in sorted(c):
        print("  %-56s %d" % (k, c[k]))
    return 1 if any(k.startswith("FAIL") for k in c) else 0


if __name__ == "__main__":
    sys.exit(main())
