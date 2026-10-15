"""Measure the claims in docs/SPEC-cleanroom-emevd.md against a Bloodborne dump.

Clean-room evidence tool, written from the bytes of the game's event files only: no SoulsFormats
or SoulsFormatsNEXT source was consulted, and none may be pasted into it.

    python -I tools/cleanroom/emevd/emevd_probe.py <CUSA03173 dir>     # all *.emevd.dcx (~3 min)
    python -I tools/cleanroom/emevd/emevd_probe.py --dir <folder>      # check written files

Exit 1 if any MEASURED claim fails. The decisive check is "rebuild identical": each file is
decomposed into events / instructions / argument bytes / parameters / links / strings and laid out
again using only the spec's rules.
"""
from __future__ import annotations

import argparse
import collections
import os
import struct
import sys
import zlib

NONE = 0xFFFFFFFF  # stored as a u64: FF FF FF FF 00 00 00 00
NO_INSTRUCTIONS = 0xFFFFFFFFFFFFFFFF  # an event with no instructions (SFN-written only; vanilla has none)
EVENT = struct.Struct("<QQQQQB7x")     # 48
INSTR = struct.Struct("<IIQQiI")       # 32
PARAM = struct.Struct("<qqqii")        # 32


def undcx(raw):
    if raw[:4] == b"EVD\0":  # our synthetic fixtures are written uncompressed under a .dcx name
        return raw
    if raw[:4] != b"DCX\0" or raw[0x28:0x2C] != b"DFLT":
        return None
    usize, csize = struct.unpack(">II", raw[0x1C:0x24])
    return zlib.decompress(raw[0x4C:0x4C + csize])


def header(b):
    pairs = [struct.unpack_from("<QQ", b, 0x10 + 16 * k) for k in range(8)]
    keys = ("events", "instrs", "unused_a", "unused_b", "params", "links", "args", "strings")
    return dict(magic=b[:4], flags=b[4:8], version=struct.unpack_from("<I", b, 8)[0],
                size=struct.unpack_from("<I", b, 12)[0], **dict(zip(keys, pairs)))


def decompose(b):
    h = header(b)
    I = [INSTR.unpack_from(b, h["instrs"][1] + 32 * k) for k in range(h["instrs"][0])]
    P = [PARAM.unpack_from(b, h["params"][1] + 32 * k) for k in range(h["params"][0])]
    arg0 = h["args"][1]
    events, ii, pi = [], 0, 0
    for k in range(h["events"][0]):
        eid, ic, io, pc, po, rest = EVENT.unpack_from(b, 0x90 + 48 * k)
        ins = [(bank, iid, b[arg0 + ao:arg0 + ao + al] if al else b"", ao, layer, pad)
               for bank, iid, al, ao, layer, pad in I[ii:ii + ic]]
        events.append(dict(id=eid, rest=rest, ins=ins, params=P[pi:pi + pc], io=io, po=po,
                           tail=b[0x90 + 48 * k + 0x29:0x90 + 48 * k + 0x30]))
        ii += ic
        pi += pc
    links = [struct.unpack_from("<Q", b, h["links"][1] + 8 * k)[0] for k in range(h["links"][0])]
    strings = b[h["strings"][1]:h["strings"][1] + h["strings"][0]]
    return h, events, links, strings


def build(flags, version, events, links, strings):
    ev, ins, args, par = bytearray(), bytearray(), bytearray(), bytearray()
    ni = np_ = 0
    for e in events:
        if e["params"]:
            po = 32 * np_
        else:  # vanilla writes NONE; one Chalice file stores 0, so keep what was read
            po = e.get("empty_po", NONE)
        io = 32 * ni if e["ins"] else NO_INSTRUCTIONS
        ev += EVENT.pack(e["id"], len(e["ins"]), io, len(e["params"]), po, e["rest"])
        for bank, iid, a, *_ in e["ins"]:
            ins += INSTR.pack(bank, iid, len(a), len(args) if a else NONE, -1, 0)
            args += a
        for q in e["params"]:
            par += PARAM.pack(*q)
        ni += len(e["ins"])
        np_ += len(e["params"])
    args += bytes(-len(args) % 16)
    ins_off = 0x90 + len(ev)
    arg_off = ins_off + len(ins)
    par_off = arg_off + len(args)
    link_off = par_off + len(par)
    str_off = link_off + 8 * len(links)
    end = str_off + len(strings)
    out = bytearray(b"EVD\0" + flags + struct.pack("<II", version, end))
    for cnt, off in ((len(events), 0x90), (ni, ins_off), (0, arg_off), (0, arg_off), (np_, par_off),
                     (len(links), link_off), (len(args), arg_off), (len(strings), str_off)):
        out += struct.pack("<QQ", cnt, off)
    return bytes(out + ev + ins + args + par + b"".join(struct.pack("<Q", x) for x in links) + strings)


def check(b, c):
    def t(label, ok):
        c[("ok " if ok else "FAIL ") + label] += 1

    h, events, links, strings = decompose(b)
    t("magic EVD, flags 00 FF 00 00, version 0xCC",
      h["magic"] == b"EVD\0" and h["flags"] == b"\0\xff\0\0" and h["version"] == 0xCC)
    t("size field == length", h["size"] == len(b))
    t("unused tables empty", h["unused_a"][0] == 0 and h["unused_b"][0] == 0)
    ni = np_ = 0
    contiguous = True
    for e in events:
        contiguous &= e["io"] == (32 * ni if e["ins"] else NO_INSTRUCTIONS) and (not e["params"] or e["po"] == 32 * np_)
        c["info events with no instructions"] += not e["ins"]
        ni += len(e["ins"])
        np_ += len(e["params"])
        if not e["params"]:
            e["empty_po"] = e["po"]
            c["info parameterless event offset " + ("NONE" if e["po"] == NONE else hex(e["po"]))] += 1
        t("rest behaviour 0/1/2, trailing bytes zero", e["rest"] in (0, 1, 2) and not any(e["tail"]))
        for bank, iid, a, ao, layer, pad in e["ins"]:
            t("instruction layer -1, pad 0", layer == -1 and pad == 0)
            t("argument length multiple of 4", len(a) % 4 == 0)
            if not a:
                t("empty arguments -> offset NONE", ao == NONE)
        for idx, tgt, src, cnt, unk in e["params"]:
            t("parameter targets its own event's instruction",
              0 <= idx < len(e["ins"]) and tgt + cnt <= len(e["ins"][idx][2]))
            t("parameter byte count 1/2/4, last field 0", cnt in (1, 2, 4) and unk == 0)
    t("instructions/parameters contiguous in event order", contiguous)
    t("links point inside the string table", all(x < len(strings) for x in links))
    t("rebuild identical", build(h["flags"], h["version"], events, links, strings) == b)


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
            if f.endswith(".emevd.dcx"):
                b = undcx(open(os.path.join(r, f), "rb").read())
                if b is None or b[:4] != b"EVD\0":
                    c["FAIL matching file is not DFLT/EVD"] += 1
                    continue
                c["files"] += 1
                check(b, c)
    if not c["files"]:
        c["FAIL no matching files examined"] += 1
    for k in sorted(c):
        print("  %-52s %d" % (k, c[k]))
    return 1 if any(k.startswith("FAIL") for k in c) else 0


if __name__ == "__main__":
    sys.exit(main())
