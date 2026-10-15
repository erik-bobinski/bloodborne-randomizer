"""Measure the claims in docs/SPEC-cleanroom-param.md against a Bloodborne dump.

Clean-room evidence tool, written from the bytes of the game's param files only: no SoulsFormats
or SoulsFormatsNEXT source was consulted, and none may be pasted into it.

    python -I tools/cleanroom/param/param_probe.py <CUSA03173 dir>
    python -I tools/cleanroom/param/param_probe.py <CUSA03173 dir> --patch <gameparam.parambnd.dcx> \
        --patch-defs <paramdef.paramdefbnd.dcx> --csv-dir <dir of ItemLotParam.csv, ...>
    python -I tools/cleanroom/param/param_probe.py --bundle <any .parambnd.dcx> --defs <paramdef bundle>

The CSVs are `python tools/bb_inputs.py --get params/<Name>.csv` (base-game exports). Exit 1 if
any MEASURED claim fails.
"""
from __future__ import annotations

import argparse
import collections
import csv
import math
import os
import re
import struct
import sys
import zlib


# --- containers (DCX DFLT and BND4, just enough to reach the files) ------------------------------

def undcx(raw):
    assert raw[:4] == b"DCX\0" and raw[0x28:0x2C] == b"DFLT"
    usize, csize = struct.unpack(">II", raw[0x1C:0x24])
    body = zlib.decompress(raw[0x4C:0x4C + csize])
    assert len(body) == usize
    return body


def bnd4_files(b):
    """{leaf name: bytes}. BND4 header: count u32 @0x0C, entry size u64 @0x20, unicode u8 @0x30."""
    assert b[:4] == b"BND4"
    n = struct.unpack_from("<I", b, 0xC)[0]
    esz = struct.unpack_from("<Q", b, 0x20)[0]
    uni = b[0x30]
    out = {}
    for k in range(n):
        flags, _, csz, usz, off, fid, noff = struct.unpack_from("<IiQQIiI", b, 0x40 + k * esz)
        name = (wstr(b, noff)[0] if uni else cstr(b, noff)[0])
        out[re.split(r"[\\/]", name)[-1]] = b[off:off + csz]
    return out


def load_bundle(path):
    return bnd4_files(undcx(open(path, "rb").read()))


# --- strings ------------------------------------------------------------------------------------

def wstr(d, o):
    i = d.find(b"\0\0", o)
    while i != -1 and (i - o) % 2:
        i = d.find(b"\0\0", i + 1)
    return d[o:i].decode("utf-16-le"), i + 2


def cstr(d, o):
    e = d.index(b"\0", o)
    return d[o:e].decode("shift_jis"), e + 1


# --- PARAMDEF (spec section 3) ------------------------------------------------------------------

DEF_FIELD = struct.Struct("<64s8s8sffffiiQ32s32si28x")  # 0xD0 bytes


def read_def(d):
    size, u04, ver, nf, fsz = struct.unpack_from("<IHHHH", d, 0)
    h = dict(size=size, u04=u04, ver=ver, nf=nf, fsz=fsz, type=d[0xC:0x2C].split(b"\0")[0].decode(),
             flags=d[0x2C:0x30], foff=struct.unpack_from("<Q", d, 0x30)[0])
    uni = h["flags"][1]
    fields = []
    for k in range(nf):
        o = h["foff"] + k * fsz
        (disp, dtype, dfmt, dflt, mn, mx, inc, edit, cnt, desc, ttype, iname, sort) = DEF_FIELD.unpack_from(d, o)
        fields.append(dict(
            display=(disp.decode("utf-16-le") if uni else disp.split(b"\0")[0].decode("shift_jis")).split("\0")[0],
            storage=dtype.split(b"\0")[0].decode(), format=dfmt.split(b"\0")[0].decode(),
            default=dflt, min=mn, max=mx, step=inc, edit=edit, bytes=cnt, desc=desc,
            type_name=ttype.split(b"\0")[0].decode(), name=iname.split(b"\0")[0].decode(), sort=sort,
            pad_zero=not any(d[o + 0xB4:o + fsz])))
    return h, fields


BITFIELD = re.compile(r"^\s*(.*?)\s*:\s*(\d+)\s*$")
FMT = {"s8": "<b", "u8": "<B", "s16": "<h", "u16": "<H", "s32": "<i", "u32": "<I", "f32": "<f"}


def row_layout(fields):
    """Spec section 4. Returns ([(name, storage, byte_off, size, bit_off|None, bits|None)], row size)."""
    out, off, unit = [], 0, None  # unit = (start, size, bits used)
    for f in fields:
        m = BITFIELD.match(f["name"])
        if m:
            bits, size = int(m.group(2)), f["bytes"]
            if unit and unit[1] == size and unit[2] + bits <= 8 * size:
                out.append((m.group(1), f["storage"], unit[0], size, unit[2], bits))
                unit = (unit[0], size, unit[2] + bits)
            else:
                out.append((m.group(1), f["storage"], off, size, 0, bits))
                unit = (off, size, bits)
                off += size
        else:
            unit = None
            out.append((f["name"], f["storage"], off, f["bytes"], None, None))
            off += f["bytes"]
    return out, off


def cell(d, base, l):
    name, storage, off, size, bit, bits = l
    if bit is not None:
        return (int.from_bytes(d[base + off:base + off + size], "little") >> bit) & ((1 << bits) - 1)
    if storage in FMT:
        return struct.unpack_from(FMT[storage], d, base + off)[0]
    return d[base + off:base + off + size]


# --- PARAM (spec section 2) ---------------------------------------------------------------------

def read_param(d):
    names_off, u04, u06, ver, n = struct.unpack_from("<IHHHH", d, 0)
    h = dict(names_off=names_off, u04=u04, u06=u06, ver=ver, n=n,
             type=d[0xC:0x2C], flags=d[0x2C:0x30],
             data_off=struct.unpack_from("<Q", d, 0x30)[0], u38=struct.unpack_from("<Q", d, 0x38)[0])
    rows = [struct.unpack_from("<iIQQ", d, 0x40 + 24 * k) for k in range(n)]
    return h, rows


def param_strings_end(d, h, rows):
    uni = h["flags"][2] & 1
    pos = h["names_off"]
    contiguous = True
    for _, _, _, noff in rows:
        if not noff:
            continue
        contiguous &= noff == pos
        pos = (wstr if uni else cstr)(d, noff)[1]
    return pos, contiguous


def rebuild_param(d, h, rows, stride):
    """Canonical layout from the parsed pieces: header, row table, data, names, no tail."""
    uni = h["flags"][2] & 1
    data_off = 0x40 + 24 * len(rows)
    names_off = data_off + stride * len(rows)
    table, data, names = bytearray(), bytearray(), bytearray()
    for k, (rid, _, doff, noff) in enumerate(rows):
        data += d[doff:doff + stride]
        if noff:
            s = (wstr if uni else cstr)(d, noff)[0]
            here = names_off + len(names)
            names += s.encode("utf-16-le") + b"\0\0" if uni else s.encode("shift_jis") + b"\0"
        else:
            here = 0
        table += struct.pack("<iIQQ", rid, 0, data_off + stride * k, here)
    head = struct.pack("<IHHHH", names_off, h["u04"], h["u06"], h["ver"], len(rows)) + h["type"] + h["flags"]
    head += struct.pack("<QQ", data_off, 0)
    return bytes(head + table + data + names)


# --- checks -------------------------------------------------------------------------------------

def check_defs(defs, c, label):
    for name, d in defs.items():
        h, F = read_def(d)
        t = lambda k, ok: c.__setitem__(("ok " if ok else "FAIL ") + k, c[("ok " if ok else "FAIL ") + k] + 1)
        t("def size field == length", h["size"] == len(d))
        t("def +0x04 == 0xFF", h["u04"] == 0xFF)
        t("def fields at 0x38, 0xD0 each", h["foff"] == 0x38 and h["fsz"] == 0xD0)
        t("def flags 00 ?? C9 00", h["flags"][0] == 0 and h["flags"][2] == 0xC9 and h["flags"][3] == 0)
        t("def field padding zero", all(f["pad_zero"] for f in F))
        uni = h["flags"][1]
        pos = 0x38 + h["nf"] * 0xD0
        ok = True
        for f in F:
            if f["desc"]:
                ok &= f["desc"] == pos
                pos = (wstr if uni else cstr)(d, f["desc"])[1]
        t("def descriptions contiguous in field order", ok)
        t("def tail zero and len%4==0", not any(d[pos:]) and len(d) % 4 == 0)


def check_params(params, defs, c, csv_dir=None):
    by_type = {}
    for name, d in defs.items():
        h, F = read_def(d)
        by_type[h["type"]] = (h, F)

    def t(k, ok):
        key = ("ok " if ok else "FAIL ") + k
        c[key] += 1

    for name, d in params.items():
        if not name.endswith(".param"):
            continue
        h, rows = read_param(d)
        n = len(rows)
        tp = h["type"].split(b"\0")[0].decode()
        t("param +0x04 zero, +0x38 zero", h["u04"] == 0 and h["u38"] == 0)
        t("param flags 00 04 0? 00", h["flags"][0] == 0 and h["flags"][1] == 4 and h["flags"][2] in (6, 7)
          and h["flags"][3] == 0)
        t("param data offset == 0x40 + 24n", h["data_off"] == 0x40 + 24 * n)
        t("param row record pad zero", all(r[1] == 0 for r in rows))
        if not n:
            continue
        strides = {b[2] - a[2] for a, b in zip(rows, rows[1:])}
        stride = strides.pop() if strides else h["names_off"] - rows[0][2]
        t("param rows contiguous, constant stride", not strides and rows[0][2] == h["data_off"])
        t("param +0x00 == end of row data", h["names_off"] == h["data_off"] + stride * n)
        end, contiguous = param_strings_end(d, h, rows)
        t("param names contiguous in row order", contiguous)
        t("param tail: <=12 zero bytes", len(d) - end <= 12 and not any(d[end:]))
        t("param canonical rebuild == file minus tail", rebuild_param(d, h, rows, stride) == d[:end])
        c["info ids unsorted (files)"] += any(a[0] > b[0] for a, b in zip(rows, rows[1:]))
        c["info duplicate ids (files)"] += len({r[0] for r in rows}) != n
        c["info rows with no name"] += sum(1 for r in rows if not r[3])
        if tp not in by_type:
            t("param has a paramdef of its type", False)
            continue
        dh, F = by_type[tp]
        t("param +0x08 == paramdef data version", h["ver"] == dh["ver"])
        layout, size = row_layout(F)
        t("paramdef layout size == row stride", size == stride)
        if csv_dir and os.path.exists(os.path.join(csv_dir, name[:-6] + ".csv")):
            rows_csv = list(csv.DictReader(open(os.path.join(csv_dir, name[:-6] + ".csv"), encoding="utf-8")))
            if len(rows_csv) != n:
                c["info csv row count differs (patch layer?) " + name] += 1
                continue
            for r, row in zip(rows, rows_csv):
                t("csv id", int(row["ID"]) == r[0])
                for l in layout:
                    if l[0] not in row:
                        continue
                    v, s = cell(d, r[2], l), row[l[0]]
                    if isinstance(v, bytes):
                        continue
                    ok = (abs(v - float(s)) <= 1e-4 * max(1.0, abs(v))) if isinstance(v, float) and not math.isnan(v) \
                        else (str(v) == s or (s.lstrip("-").isdigit() and v == int(s)))
                    t("csv cell " + ("bitfield" if l[4] is not None else l[1]), ok)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("game_root", nargs="?")
    ap.add_argument("--patch")
    ap.add_argument("--patch-defs")
    ap.add_argument("--csv-dir")
    ap.add_argument("--bundle")
    ap.add_argument("--defs")
    a = ap.parse_args()
    c = collections.Counter()
    if a.bundle:
        check_params(load_bundle(a.bundle), load_bundle(a.defs), c)
    else:
        if not a.game_root:
            ap.error("give <game_root> or --bundle/--defs")
        root = os.path.join(a.game_root, "dvdroot_ps4")
        defs = load_bundle(os.path.join(root, "paramdef", "paramdef.paramdefbnd.dcx"))
        check_defs(defs, c, "game")
        check_params(load_bundle(os.path.join(root, "param", "gameparam", "gameparam.parambnd.dcx")), defs, c, a.csv_dir)
        draw = load_bundle(os.path.join(root, "param", "drawparam", "default_drawparam.parambnd.dcx"))
        check_params(draw, defs, c)
        if a.patch:
            pdefs = load_bundle(a.patch_defs) if a.patch_defs else defs
            if a.patch_defs:
                check_defs(pdefs, c, "patch")
            check_params(load_bundle(a.patch), pdefs, c)
    for k in sorted(c):
        print("  %-52s %d" % (k, c[k]))
    return 1 if any(k.startswith("FAIL") for k in c) else 0


if __name__ == "__main__":
    sys.exit(main())
