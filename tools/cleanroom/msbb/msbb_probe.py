"""Measure the claims in docs/SPEC-cleanroom-msbb.md against a Bloodborne dump.

Clean-room evidence tool. It was written from the bytes of the vanilla map files and nothing
else: no SoulsFormats / SoulsFormatsNEXT source was consulted, and none may be pasted into it.

    python -I tools/cleanroom/msbb/msbb_probe.py <game_root>            # stratified sample (~100 maps)
    python -I tools/cleanroom/msbb/msbb_probe.py <game_root> --all      # every map (~2700, minutes)
    python -I tools/cleanroom/msbb/msbb_probe.py --dir <folder of .msb.dcx>   # e.g. generated maps

<game_root> is the CUSA directory holding dvdroot_ps4/. Exit status is 1 if any invariant the
spec marks MEASURED fails, so this doubles as the acceptance check for an implementation's output.
"""
from __future__ import annotations

import argparse
import collections
import glob
import os
import struct
import sys
import zlib

# --- primitives ------------------------------------------------------------------------------

def u32(b, o): return struct.unpack_from("<I", b, o)[0]
def i32(b, o): return struct.unpack_from("<i", b, o)[0]
def i16(b, o): return struct.unpack_from("<h", b, o)[0]
def u64(b, o): return struct.unpack_from("<Q", b, o)[0]
def align8(x): return (x + 7) // 8 * 8


def wstr(b, o):
    """UTF-16LE, NUL-terminated. Returns (text, offset just past the terminator)."""
    e = o
    while b[e:e + 2] != b"\0\0":
        e += 2
    return b[o:e].decode("utf-16-le"), e + 2


# --- DCX (spec section 2) --------------------------------------------------------------------

DCX_DFLT_TEMPLATE = bytes.fromhex(
    "44435800000100000000001800000024000000440000004c44435300"  # DCX\0 .. through DCS\0
)


def undcx(raw):
    assert raw[:4] == b"DCX\0", "not DCX"
    usize, csize = struct.unpack(">II", raw[0x1C:0x24])
    assert raw[0x28:0x2C] == b"DFLT", "not a DFLT container"
    assert len(raw) == 0x4C + csize, "trailing bytes after the zlib stream"
    body = zlib.decompress(raw[0x4C:0x4C + csize])
    assert len(body) == usize, "uncompressed size field disagrees"
    return body, raw[:0x4C]


def redcx(body, header):
    c = zlib.compress(body, 9)
    h = bytearray(header)
    struct.pack_into(">II", h, 0x1C, len(body), len(c))
    return bytes(h) + c


# --- tables and entries (spec sections 3-5) --------------------------------------------------

def tables(m):
    """Yield (table_offset, version, name, [entry offsets], next_table_offset)."""
    o = 0x10
    while o:
        ver, cnt, name_off = u32(m, o), u32(m, o + 4), u64(m, o + 8)
        offs = [u64(m, o + 16 + 8 * k) for k in range(cnt - 1)]
        nxt = u64(m, o + 16 + 8 * (cnt - 1))
        yield o, ver, wstr(m, name_off)[0], offs, nxt
        o = nxt


def split(m):
    """File header plus [(version, name, [entry blobs])]. Entries are opaque, position-free."""
    out = []
    for o, ver, name, offs, nxt in tables(m):
        ends = offs[1:] + [nxt if nxt else len(m)]
        out.append((ver, name, [m[a:b] for a, b in zip(offs, ends)]))
    return m[:0x10], out


def build(head, tabs):
    """Lay tables out exactly as the spec's physical-layout rules say."""
    b = bytearray(head)
    for ti, (ver, name, blobs) in enumerate(tabs):
        o = len(b)
        arr_end = o + 16 + 8 * len(blobs) + 8
        nm = name.encode("utf-16-le") + b"\0\0"
        cur = align8(arr_end + len(nm))
        offs = []
        for blob in blobs:
            offs.append(cur)
            cur += len(blob)
        nxt = 0 if ti == len(tabs) - 1 else cur
        b += struct.pack("<IIQ", ver, len(blobs) + 1, arr_end)
        b += b"".join(struct.pack("<Q", x) for x in offs) + struct.pack("<Q", nxt)
        b += nm
        b += bytes(align8(len(b)) - len(b))
        for blob in blobs:
            b += blob
    return bytes(b)


# --- checks -----------------------------------------------------------------------------------

TABLE_ORDER = ["MODEL_PARAM_ST", "EVENT_PARAM_ST", "POINT_PARAM_ST", "PARTS_PARAM_ST"]


def check(m, c):
    """Count each MEASURED invariant as ok/FAIL into counter c."""
    def t(label, cond):
        c[("ok " if cond else "FAIL ") + label] += 1

    t("file header", m[:0x10] == bytes.fromhex("4d5342200100000010000000000001ff"))
    tabs = list(tables(m))
    t("table chain", [(n, v) for _, v, n, _, _ in tabs] == [(n, 3) for n in TABLE_ORDER])
    t("rebuild identical", build(*split(m)) == m)

    ents = {n: [] for n in TABLE_ORDER}
    for li, (o, v, n, offs, nxt) in enumerate(tabs):
        ends = offs[1:] + [nxt if nxt else len(m)]
        ents[n] = list(zip(offs, ends))

    models, parts = ents["MODEL_PARAM_ST"], ents["PARTS_PARAM_ST"]
    n_parts, n_regions = len(parts), len(ents["POINT_PARAM_ST"])
    n_collisions = sum(i32(m, s + 0x14) == 5 for s, e in parts)

    # spec 4.2: grouped by type, ascending, type -1 rows last
    for name, at in (("MODEL_PARAM_ST", 8), ("EVENT_PARAM_ST", 0xC), ("PARTS_PARAM_ST", 0x14)):
        seq = [i32(m, s + at) for s, e in ents[name]]
        real = [x for x in seq if x != -1]
        t("type order " + name, real == sorted(real) and seq[len(real):] == [-1] * (len(seq) - len(real)))

    seen = collections.Counter()
    for s, e in models:
        t("model name at +0x28", u64(m, s) == 0x28)
        mt = u32(m, s + 8)
        t("model per-type index", u32(m, s + 0xC) == seen[mt])
        seen[mt] += 1
        t("model +0x1C/+0x20 zero", u32(m, s + 0x1C) == 0 and u64(m, s + 0x20) == 0)

    refs = collections.Counter()
    seen = collections.Counter()
    part_types = []
    for s, e in parts:
        pt, pti, mi = i32(m, s + 0x14), i32(m, s + 0x18), i32(m, s + 0x1C)
        part_types.append(pt)
        t("part comment at +0xD0", u64(m, s) == 0xD0)
        if pt >= 0:
            t("part per-type index", pti == seen[pt])
            seen[pt] += 1
        t("part model index in range", mi == -1 or 0 <= mi < len(models))
        if 0 <= mi < len(models):
            refs[mi] += 1
    for i, (s, e) in enumerate(models):
        t("model instance count", u32(m, s + 0x18) == refs[i])

    seen = collections.Counter()
    for s, e in ents["EVENT_PARAM_ST"]:
        et = i32(m, s + 0xC)
        if et < 0:
            continue  # anomalous rows: pass through untouched (spec 7.4)
        t("event per-type index", u32(m, s + 0x10) == seen[et])
        seen[et] += 1
        cb = s + u64(m, s + 0x18)
        t("event common block 0x10", u64(m, s + 0x20) - u64(m, s + 0x18) == 0x10)
        t("event common part index", -1 <= i32(m, cb) < n_parts)
        t("event common region index", -1 <= i32(m, cb + 4) < n_regions)
        size = e - (s + u64(m, s + 0x20))
        if et in EVENT_TYPE_SIZE:
            t("event type-block size", size == EVENT_TYPE_SIZE[et])

    for k, (s, e) in enumerate(ents["POINT_PARAM_ST"]):
        t("region +0x08 zero", u32(m, s + 8) == 0)
        t("region +0x0C is table index", u32(m, s + 0xC) == k)
        sh = u32(m, s + 0x10)
        t("region shape known", sh in SHAPE_SIZE)
        o40, o48 = u64(m, s + 0x40), u64(m, s + 0x48)
        if sh in SHAPE_SIZE:
            t("region shape size", (o48 - o40 if o40 else 0) == SHAPE_SIZE[sh])

    # cross references (spec section 8)
    def part_ref(label, v, want):
        t(label, v == -1 or (0 <= v < n_parts and part_types[v] in want))

    for s, e in ents["EVENT_PARAM_ST"]:
        et = i32(m, s + 0xC)
        ty = s + u64(m, s + 0x20)
        if et == 4:
            part_ref("treasure -> object part", i32(m, ty + 8), {1, 9, 10})
        if et == 5:
            for off in range(0x30, 0x50, 4):
                t("generator spawn region", -1 <= i32(m, ty + off) < n_regions)
            for off in range(0x50, 0xD0, 4):
                part_ref("generator spawn part -> enemy", i32(m, ty + off), {2, 10})
        if et == 7:
            part_ref("objact -> object part", i32(m, ty + 4), {1, 9})
        if et == 8:
            t("resurrection region", -1 <= i32(m, ty) < n_regions)
        if et == 13:
            t("wind region", -1 <= i32(m, ty + 4) < n_regions)
        if et == 14:
            for off in range(0x10, 0x50, 2):
                t("patrol route region (i16)", -1 <= i16(m, ty + off) < n_regions)
        if et == 16:
            for off in range(0x10, 0x90, 4):
                part_ref("platoon member -> enemy", i32(m, ty + off), {2, 10})
    for s, e in parts:
        pt = i32(m, s + 0x14)
        ty = u64(m, s + 0xB8)
        if pt == 11 and ty:
            # This indexes the type-5 collision sublist, not the full parts table.
            # A stale but in-range index still needs target-identity/parity checks.
            t("connect collision -> collision sublist", -1 <= i32(m, s + ty) < n_collisions)
        if pt in (1, 9) and ty:
            part_ref("object -> collision part", i32(m, s + ty + 8), {0, 5, 9})
        if pt in (2, 10) and ty:
            part_ref("enemy -> collision part", i32(m, s + ty + 0x1C), {5, 9})
            for off in range(0x28, 0x38, 2):
                t("enemy movement region (i16)", -1 <= i16(m, s + ty + off) < n_regions)


EVENT_TYPE_SIZE = {1: 8, 2: 8, 4: 80, 5: 256, 6: 8, 7: 24, 8: 16, 9: 16, 10: 16, 11: 32,
                   13: 16, 14: 80, 15: 16, 16: 144, 17: 16}
SHAPE_SIZE = {0: 0, 1: 4, 2: 4, 3: 8, 5: 12}


def map_files(game_root, everything):
    root = os.path.join(game_root, "dvdroot_ps4", "map", "MapStudio")
    fs = sorted(set(glob.glob(os.path.join(root, "*.msb.dcx"))
                    + glob.glob(os.path.join(root, "*", "*.msb.dcx"))))
    if everything:
        return fs
    top = [f for f in fs if os.path.dirname(f) == root]
    by = collections.defaultdict(list)
    for f in fs:
        if f not in top:
            by[os.path.basename(f)[:6]].append(f)
    return top + [v[i] for v in by.values() for i in range(0, len(v), max(1, len(v) // 4))]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("game_root", nargs="?")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--dir")
    a = ap.parse_args()
    if a.dir:
        fs = sorted(glob.glob(os.path.join(a.dir, "*.msb.dcx")))
    elif a.game_root:
        fs = map_files(a.game_root, a.all)
    else:
        ap.error("give <game_root> or --dir")
    c = collections.Counter()
    if not fs:
        c["FAIL no matching files examined"] += 1
    for f in fs:
        raw = open(f, "rb").read()
        try:
            m, hdr = undcx(raw)
        except AssertionError as ex:
            c["FAIL dcx: %s" % ex] += 1
            continue
        c["ok dcx header template" if hdr[:0x1C] == DCX_DFLT_TEMPLATE and hdr[0x24:0x4C] == DCX_TAIL
          else "FAIL dcx header template"] += 1
        c["ok dcx re-wrap decompresses identically" if undcx(redcx(m, hdr))[0] == m
          else "FAIL dcx re-wrap"] += 1
        check(m, c)
    print("%d files" % len(fs))
    for k in sorted(c):
        print("  %-48s %d" % (k, c[k]))
    return 1 if any(k.startswith("FAIL") for k in c) else 0


DCX_TAIL = bytes.fromhex("444350004446 4c54 00000020 09000000 0000000000000000 00000000 00010100 44434100 00000008".replace(" ", ""))

if __name__ == "__main__":
    sys.exit(main())
