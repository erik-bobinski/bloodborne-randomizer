"""Replay every BLACK-BOX claim in docs/SPEC-cleanroom-msbb.md.

Writes marker values at the offsets the spec names into a vanilla map, runs our existing
SFN-built inspector (BBEnemizerWriter --boss-*-pins), and asserts each marker comes back in the
JSON field the spec says it is. This observes a program's output; it reads no SoulsFormats source.

    python -I tools/cleanroom/msbb/msbb_blackbox.py <CUSA03173 dir> <BBEnemizerWriter.exe>
    python -I tools/cleanroom/msbb/msbb_blackbox.py --connect-collision <pinned SoulsFormats.dll>

Exit 0 when every claim holds. Writes scratch maps under work/cleanroom-blackbox/ (ignored).
"""
from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from msbb_probe import i32, redcx, tables, u64, undcx, wstr  # noqa: E402

MAP = "m22_00_00_00"  # has objects, enemies, SFX and generators


def load(game_root):
    path = os.path.join(game_root, "dvdroot_ps4", "map", "MapStudio", MAP + ".msb.dcx")
    m, hdr = undcx(open(path, "rb").read())
    ents = {}
    for o, ver, name, offs, nxt in tables(m):
        ends = offs[1:] + [nxt if nxt else len(m)]
        ents[name] = list(zip(offs, ends))
    return bytearray(m), hdr, ents


def inspect(writer, m, hdr, what):
    os.makedirs("work/cleanroom-blackbox", exist_ok=True)
    path = os.path.abspath("work/cleanroom-blackbox/%s.msb.dcx" % MAP)
    open(path, "wb").write(redcx(bytes(m), hdr))
    r = subprocess.run([writer, "--boss-%s-pins" % what, path], capture_output=True, text=True, encoding="utf-8")
    if r.returncode:
        raise SystemExit("inspector rejected the marked map (%s); a marker hit a checked constant" % what)
    return json.loads(r.stdout)


def first(ents, m, table, at, typ):
    return next((s, e) for s, e in ents[table] if i32(m, s + at) == typ)


def f32(v): return struct.pack("<f", v)


def connect_collision_control(dll):
    """Public API only: insertion shifts the sublist index; stale bytes change identity.

    No game dump is needed. The DLL must be the repository's pinned SFN build.
    """
    dll = Path(dll).resolve()
    if not dll.is_file():
        raise FileNotFoundError(dll)
    with tempfile.TemporaryDirectory(prefix="msbb-connect-") as scratch:
        root = Path(scratch)
        def run(script):
            path = root / "control.fsx"
            path.write_text('#r @"%s"\n' % str(dll).replace('"', '""') + script, encoding="utf-8")
            result = subprocess.run(["dotnet", "fsi", "--exec", str(path)], cwd=root,
                                    capture_output=True, text=True, encoding="utf-8")
            if result.returncode:
                raise RuntimeError("connect-collision public API control failed: " + result.stderr)
            return result.stdout.strip()
        run('''open SoulsFormats
let m = MSBB()
m.Parts.MapPieces.Add(MSBB.Part.MapPiece(Name="noncollision_prefix"))
m.Parts.Collisions.Add(MSBB.Part.Collision(Name="collision_a"))
m.Parts.Collisions.Add(MSBB.Part.Collision(Name="collision_b"))
m.Parts.ConnectCollisions.Add(MSBB.Part.ConnectCollision(Name="connection", CollisionName="collision_b"))
m.Write("before.msb")
m.Parts.Collisions.Insert(0, MSBB.Part.Collision(Name="inserted_collision"))
m.Write("after.msb")
''')
        def connection(body):
            entries = next(offs for _, _, name, offs, _ in tables(body) if name == "PARTS_PARAM_ST")
            return next(s + u64(body, s + 0xB8) for s in entries if i32(body, s + 0x14) == 11)
        before = (root / "before.msb").read_bytes()
        after = (root / "after.msb").read_bytes()
        assert i32(before, connection(before)) == 1, "before must select collision_b at sublist index 1"
        assert i32(after, connection(after)) == 2, "insertion must move collision_b to sublist index 2"
        stale = bytearray(after)
        struct.pack_into("<i", stale, connection(after), 1)
        (root / "stale.msb").write_bytes(stale)
        targets = run('''open SoulsFormats
printfn "%s" (MSBB.Read("after.msb").Parts.ConnectCollisions.[0].CollisionName)
printfn "%s" (MSBB.Read("stale.msb").Parts.ConnectCollisions.[0].CollisionName)
''').splitlines()
        assert targets == ["collision_b", "collision_a"], "readback must distinguish preserved and redirected target"
        print("ok connect collision +0x00: sublist 1 -> 2; stale 1 redirects collision_b -> collision_a")
    return 0


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--connect-collision":
        return connect_collision_control(sys.argv[2])
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    game_root, writer = sys.argv[1:]
    results = []

    def claim(label, got, want):
        results.append((label, got == want, got, want))

    # --- object part: header groups, transform, entity block, type block, gparam --------------
    m, hdr, E = load(game_root)
    s, e = first(E, m, "PARTS_PARAM_ST", 0x14, 1)
    name = wstr(m, s + u64(m, s + 8))[0]
    ent, ty, gp = s + u64(m, s + 0xB0), s + u64(m, s + 0xB8), s + u64(m, s + 0xC0)
    struct.pack_into("<i", m, s + 0x10, 0x1234)
    m[s + 0x34:s + 0x40] = f32(11.5) + f32(22.5) + f32(33.5)
    m[s + 0x40:s + 0x4C] = f32(1.25) + f32(1.5) + f32(1.75)
    for k in range(5):  # the bytes of words 0-4 vary in vanilla; the rest are partly constant
        struct.pack_into("<I", m, s + 0x4C + 4 * k, 0x1000 + k)
        struct.pack_into("<I", m, s + 0x8C + 4 * k, 0x3000 + k)
    for k, off in enumerate((4, 5, 6, 7, 0xD, 0xE)):
        m[ent + off] = 0x50 + k
    m[ty + 0x0C] = 0x61
    struct.pack_into("<4h", m, ty + 0x10, 0x71, 0x72, 0x73, 0x74)
    struct.pack_into("<i", m, gp + 0x0, 0x81)
    struct.pack_into("<i", m, gp + 0x4, 0x82)
    m[gp + 0xC] = 0x83
    o = next(x for x in inspect(writer, m, hdr, "object")["objects"] if x["name"] == name)
    claim("part +0x10 instance id", o["instance_id"], 0x1234)
    claim("part +0x34 rotation", o["rotation"], [11.5, 22.5, 33.5])
    claim("part +0x40 scale", o["scale"], [1.25, 1.5, 1.75])
    claim("part +0x4C draw groups", o["draw_groups"][:5], [0x1000 + k for k in range(5)])
    claim("part +0x8C backread groups", o["backread_groups"][:5], [0x3000 + k for k in range(5)])
    claim("entity +0x4..+0x7", [o["unk_e04"], o["unk_e05"], o["unk_e06"], o["unk_e07"]], [0x50, 0x51, 0x52, 0x53])
    claim("entity +0xD lod param", o["lod_param_id"], 0x54)
    claim("entity +0xE", o["unk_e0e"], 0x55)
    claim("object type +0x0C break term", o["break_term"], 0x61)
    claim("object type +0x10 anim ids", o["anim_ids"], [0x71, 0x72, 0x73, 0x74])
    claim("gparam +0x0 light set", o["gparam"]["light_set_id"], 0x81)
    claim("gparam +0x4 fog param", o["gparam"]["fog_param_id"], 0x82)
    claim("gparam +0xC env map", o["gparam"]["env_map_id"], 0x83)

    # display groups: only some bytes vary in vanilla, so mark a byte that does
    m, hdr, E = load(game_root)
    s, e = first(E, m, "PARTS_PARAM_ST", 0x14, 1)
    name = wstr(m, s + u64(m, s + 8))[0]
    m[s + 0x6C] = 0x3A
    o = next(x for x in inspect(writer, m, hdr, "object")["objects"] if x["name"] == name)
    claim("part +0x6C display groups[0] low byte", o["disp_groups"][0] & 0xFF, 0x3A)

    # --- enemy type block -----------------------------------------------------------------------
    m, hdr, E = load(game_root)
    s, e = first(E, m, "PARTS_PARAM_ST", 0x14, 2)
    name = wstr(m, s + u64(m, s + 8))[0]
    ty = s + u64(m, s + 0xB8)
    marks = {0x08: 0x11, 0x0C: 0x22, 0x10: 0x33, 0x14: 0x44, 0x18: 0x55, 0x38: 0x66, 0x3C: 0x77}
    for off, v in marks.items():
        struct.pack_into("<i", m, ty + off, v)
    p = next(x for x in inspect(writer, m, hdr, "actor")["parts"] if x["name"] == name)
    a, i = p["source_archetype"], p["source_initialization"]
    claim("enemy +0x08 think param", a["think_param_id"], 0x11)
    claim("enemy +0x0C npc param", a["npc_param_id"], 0x22)
    claim("enemy +0x10 talk id", i["talk_id"], 0x33)
    claim("enemy +0x14 chara init", a["chara_init_id"], 0x44)
    claim("enemy +0x18", i["unk_t18"], 0x55)
    claim("enemy +0x38 init anim", i["init_anim_id"], 0x66)
    claim("enemy +0x3C damage anim", i["damage_anim_id"], 0x77)

    # --- generator slots ------------------------------------------------------------------------
    m, hdr, E = load(game_root)
    parts = [wstr(m, s + u64(m, s + 8))[0] for s, e in E["PARTS_PARAM_ST"]]
    regions = [wstr(m, s + u64(m, s))[0] for s, e in E["POINT_PARAM_ST"]]
    enemies = [k for k, (s, e) in enumerate(E["PARTS_PARAM_ST"]) if i32(m, s + 0x14) == 2]
    s, e = first(E, m, "EVENT_PARAM_ST", 0xC, 5)
    gname = wstr(m, s + u64(m, s))[0]
    ty = s + u64(m, s + 0x20)
    for k in range(32):
        struct.pack_into("<i", m, ty + 0x50 + 4 * k, enemies[k])
    for k in range(8):
        struct.pack_into("<i", m, ty + 0x30 + 4 * k, 10 + k)
    g = next(x for x in inspect(writer, m, hdr, "actor")["generators"] if x["name"] == gname)
    claim("generator +0x50 32 spawn parts", g["spawn_part_names"], [parts[k] for k in enemies[:32]])
    claim("generator +0x30 8 spawn regions", g["spawn_point_names"], regions[10:18])

    # --- SFX event, event header and common block --------------------------------------------
    m, hdr, E = load(game_root)
    s, e = first(E, m, "EVENT_PARAM_ST", 0xC, 2)
    ename = wstr(m, s + u64(m, s))[0]
    c, ty = s + u64(m, s + 0x18), s + u64(m, s + 0x20)
    struct.pack_into("<I", m, s + 8, 0x4242)
    m[c + 0xC:c + 0x10] = bytes([0x41, 0x42, 0x43, 0x44])
    struct.pack_into("<i", m, ty, 0x55667788)
    m[ty + 4] = 1 - m[ty + 4]
    want_disabled = bool(m[ty + 4])
    x = next(x for x in inspect(writer, m, hdr, "sfx")["sfx"] if x["name"] == ename)
    claim("event +0x08 event id", x["event_id"], 0x4242)
    claim("common +0xC..+0xF", [x["unk_e0c"], x["unk_e0d"], x["unk_e0e"], x["unk_e0f"]], [0x41, 0x42, 0x43, 0x44])
    claim("sfx +0x0 effect id", x["effect_id"], 0x55667788)
    claim("sfx +0x4 start disabled", x["start_disabled"], want_disabled)

    # --- region rotation and shape fields -------------------------------------------------------
    m, hdr, E = load(game_root)
    by_shape = {}
    for s, e in E["POINT_PARAM_ST"]:
        by_shape.setdefault(struct.unpack_from("<I", m, s + 0x10)[0], (s, e))
    j_marks = {}
    for shape, (s, e) in by_shape.items():
        rname = wstr(m, s + u64(m, s))[0]
        m[s + 0x20:s + 0x2C] = f32(1.0 + shape) + f32(2.0 + shape) + f32(3.0 + shape)
        if u64(m, s + 0x40):
            n = {1: 1, 2: 1, 3: 2, 5: 3}[shape]
            for k in range(n):
                m[s + u64(m, s + 0x40) + 4 * k:s + u64(m, s + 0x40) + 4 * k + 4] = f32(10.0 * (k + 1) + shape)
        j_marks[rname] = shape
    regs = {r["name"]: r for r in inspect(writer, m, hdr, "region")["regions"]}
    fields = {1: ["radius"], 2: ["radius"], 3: ["radius", "height"], 5: ["width", "depth", "height"]}
    for rname, shape in j_marks.items():
        r = regs[rname]
        claim("region +0x20 rotation (shape %d)" % shape, r["rotation"], [1.0 + shape, 2.0 + shape, 3.0 + shape])
        for k, f in enumerate(fields.get(shape, [])):
            claim("region shape %d field %d = %s" % (shape, k, f), r["shape"][f], 10.0 * (k + 1) + shape)

    bad = [r for r in results if not r[1]]
    for label, ok, got, want in results:
        print("%-4s %-44s %s" % ("ok" if ok else "FAIL", label, "" if ok else "got %r want %r" % (got, want)))
    print("%d claims, %d failed" % (len(results), len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
