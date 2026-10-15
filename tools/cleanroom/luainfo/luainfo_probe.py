"""Measure the claims in docs/SPEC-cleanroom-fmg-luainfo.md (LUAINFO/LUAGNL half).

Clean-room evidence tool, written from the game's AI script bundles only; no SoulsFormats source.

    python -I tools/cleanroom/luainfo/luainfo_probe.py <CUSA03173 dir>
    python -I tools/cleanroom/luainfo/luainfo_probe.py --dir <folder>   # luabnds written by a tool

Exit 1 if any MEASURED claim fails. Both formats rebuild byte for byte, padding included.
"""
from __future__ import annotations

import argparse
import collections
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bnd4"))
from bnd4_probe import parse as parse_bnd4, undcx  # noqa: E402

GOAL = struct.Struct("<iBBHQQ")  # 24 bytes


def wstr(d, o):
    i = d.find(b"\0\0", o)
    while i != -1 and (i - o) % 2:
        i = d.find(b"\0\0", i + 1)
    return d[o:i].decode("utf-16-le"), i + 2


def pad16(b):
    return b + bytes(-len(b) % 16)


def read_info(d):
    n = struct.unpack_from("<I", d, 8)[0]
    goals = []
    for k in range(n):
        gid, battle, logic, zero, name, logic_name = GOAL.unpack_from(d, 0x10 + 24 * k)
        goals.append(dict(id=gid, battle=battle, logic=logic, zero=zero, name=wstr(d, name)[0],
                          logic_name=wstr(d, logic_name)[0] if logic_name else None,
                          name_off=name, logic_off=logic_name))
    return goals


def build_info(goals):
    table, text = bytearray(), bytearray()
    base = 0x10 + 24 * len(goals)
    for g in goals:
        name = base + len(text)
        text += g["name"].encode("utf-16-le") + b"\0\0"
        logic = 0
        if g["logic_name"] is not None:
            logic = base + len(text)
            text += g["logic_name"].encode("utf-16-le") + b"\0\0"
        table += GOAL.pack(g["id"], g["battle"], g["logic"], 0, name, logic)
    return pad16(b"LUAI" + struct.pack("<III", 1, len(goals), 0) + table + text)


def read_gnl(d):
    offs, o = [], 0
    while True:
        v = struct.unpack_from("<Q", d, o)[0]
        o += 8
        if not v:
            break
        offs.append(v)
    return [wstr(d, v)[0] for v in offs], offs, o


def build_gnl(names):
    base = 8 * (len(names) + 1)
    table, text = bytearray(), bytearray()
    for s in names:
        table += struct.pack("<Q", base + len(text))
        text += s.encode("utf-16-le") + b"\0\0"
    return pad16(bytes(table) + bytes(8) + bytes(text))


def check(name, d, c):
    def t(label, ok):
        c[("ok " if ok else "FAIL ") + label] += 1

    if name.endswith(".luainfo"):
        c["luainfo files"] += 1
        t("LUAI, version 1, +0x0C 0", d[:8] == b"LUAI\x01\0\0\0" and struct.unpack_from("<I", d, 12)[0] == 0)
        goals = read_info(d)
        t("goal flag bytes 0/1, +0x06 zero", all(g["battle"] in (0, 1) and g["logic"] in (0, 1) and g["zero"] == 0
                                                 for g in goals))
        c["goals"] += len(goals)
        c["goals with logic-interrupt name"] += sum(1 for g in goals if g["logic_name"] is not None)
        t("luainfo rebuild identical", build_info(goals) == d)
    else:
        c["luagnl files"] += 1
        names, offs, _ = read_gnl(d)
        c["globals"] += len(names)
        t("luagnl rebuild identical", build_gnl(names) == d)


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
            if f.endswith(".luabnd.dcx"):
                b = undcx(open(os.path.join(r, f), "rb").read())
                if not b or b[:4] != b"BND4":
                    c["FAIL matching bundle is not DFLT/BND4"] += 1
                    continue
                for x in parse_bnd4(b)["files"]:
                    low = x["name"].lower()
                    if low.endswith((".luainfo", ".luagnl")):
                        check(low, x["data"], c)
    if not (c["luainfo files"] + c["luagnl files"]):
        c["FAIL no matching files examined"] += 1
    for k in sorted(c):
        print("  %-48s %d" % (k, c[k]))
    return 1 if any(k.startswith("FAIL") for k in c) else 0


if __name__ == "__main__":
    sys.exit(main())
