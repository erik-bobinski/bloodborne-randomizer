// Checks for tools/bb_formats, the MIT replacement for our SoulsFormatsNEXT use.
//
// usage: BBFormatsTests                                  synthetic checks only (no game data; CI-safe)
//        BBFormatsTests --corpus <CUSA03173 dir> [--kinds parambnd,emevd,...] [--csv-dir <dir>]
//                       [--out <dir> [--out-kinds parambnd,luabnd,...]]
//
// Corpus mode round-trips every applicable game file through the library and compares bytes against
// the acceptance rules in docs/SPEC-cleanroom-*.md. --out writes the re-encoded files so the
// independent Python probes in tools/cleanroom/ can check them too.

using System.Globalization;
using BBFormats;

int failures = 0;
HashSet<string>? outKinds = null, kinds = null;
var counts = new SortedDictionary<string, int>(StringComparer.Ordinal);
void Count(string key, int n = 1) => counts[key] = counts.GetValueOrDefault(key) + n;
void Check(string label, bool ok, string? detail = null)
{
    Count((ok ? "ok   " : "FAIL ") + label);
    if (!ok)
    {
        failures++;
        if (failures <= 20) Console.Error.WriteLine($"FAIL {label}{(detail is null ? "" : ": " + detail)}");
    }
}
void Throws<T>(string label, Action action) where T : Exception
{
    try { action(); Check(label, false, "did not throw"); }
    catch (T) { Check(label, true); }
}

Synthetic();
if (args.Length >= 2 && args[0] == "--corpus")
{
    string? csvDir = Option("--csv-dir"), outDir = Option("--out");
    outKinds = Option("--out-kinds")?.Split(',').ToHashSet(StringComparer.Ordinal);
    kinds = Option("--kinds")?.Split(',').ToHashSet(StringComparer.Ordinal);
    Corpus(Path.Combine(args[1], "dvdroot_ps4"), csvDir, outDir);
}
foreach (var (k, v) in counts) Console.WriteLine($"  {k,-58} {v}");
Console.WriteLine(failures == 0 ? "PASS" : $"{failures} failures");
return failures == 0 ? 0 : 1;

string? Option(string name)
{
    int i = Array.IndexOf(args, name);
    return i >= 0 && i + 1 < args.Length ? args[i + 1] : null;
}

void Synthetic()
{
    // DCX: both templates round-trip, and the template survives.
    byte[] body = Enumerable.Range(0, 300_000).Select(i => (byte)(i * 7 % 251)).ToArray();
    foreach (var t in new[] { DcxTemplate.Common, DcxTemplate.Alt })
    {
        byte[] file = Dcx.Compress(body, t);
        Check("dcx round trip", Dcx.Decompress(file, out var back).SequenceEqual(body) && back == t);
        Check("dcx stream header 78 DA", file[0x4C] == 0x78 && file[0x4D] == 0xDA);
    }
    var truncated = Dcx.Compress(body)[..^10];
    Throws<InvalidDataException>("dcx rejects truncation", () => Dcx.Decompress(truncated));

    // BND4: placement rule (empty file unaligned), ids ascending enforced.
    var bnd = new Bnd4();
    bnd.Files.Add(new Bnd4File(1, @"N:\a\empty.bin", []));
    bnd.Files.Add(new Bnd4File(5, @"N:\a\one.bin", [1, 2, 3]));
    bnd.Files.Add(new Bnd4File(9, @"N:\a\two.bin", [4]));
    byte[] b = bnd.Write();
    var back4 = Bnd4.Read(b);
    Check("bnd4 round trip", back4.Write().SequenceEqual(b) && back4.Files.Count == 3 && back4.Single("one.bin").Data.SequenceEqual(new byte[] { 1, 2, 3 }));
    long dataStart = BitConverter.ToInt64(b, 0x28);
    Check("bnd4 empty file sits unaligned at the cursor", BitConverter.ToUInt32(b, 0x40 + 0x18) == dataStart);
    Check("bnd4 non-empty file 16-aligned", BitConverter.ToUInt32(b, 0x40 + 36 + 0x18) % 16 == 0);
    bnd.Files.Add(new Bnd4File(2, "late", [0]));
    Throws<InvalidDataException>("bnd4 refuses non-ascending ids", () => bnd.Write());

    // FMG: null text is preserved and distinct from absent; groups are maximal runs.
    var fmg = new Fmg();
    fmg[10] = "ten"; fmg[11] = null; fmg[12] = "twelve"; fmg[900000] = "Fire Paper x2 (oz)";
    var fmgBack = Fmg.Read(fmg.Write());
    Check("fmg round trip", fmgBack.Entries.SequenceEqual(fmg.Entries));
    Check("fmg null entry kept", fmgBack.Entries.ContainsKey(11) && fmgBack[11] is null && !fmgBack.Entries.ContainsKey(13));
    Check("fmg two groups", BitConverter.ToUInt32(fmg.Write(), 0x0C) == 2);

    // LUAINFO / LUAGNL: order kept, logic-interrupt name optional.
    var info = new LuaInfo();
    info.Goals.Add(new LuaGoal(2000, "Wait", true, false, null));
    info.Goals.Add(new LuaGoal(2, "Stay", false, true, "Stay_Interupt"));
    byte[] ib = info.Write();
    Check("luainfo round trip", LuaInfo.Read(ib).Goals.SequenceEqual(info.Goals) && ib.Length % 16 == 0);
    var gnl = new LuaGnl();
    gnl.Globals.AddRange(["GOAL_COMMON_Wait", "GOAL_COMMON_Stay"]);
    byte[] gb = gnl.Write();
    Check("luagnl round trip", LuaGnl.Read(gb).Globals.SequenceEqual(gnl.Globals) && gb.Length % 16 == 0);

    // EMEVD: an event with no instructions gets the full -1 offset; parameters validated.
    var ev = new Emevd();
    ev.Events.Add(new EmevdEvent(0));
    var gate = new EmevdEvent(12401803, EmevdRest.Restart);
    gate.Instructions.Add(new EmevdInstruction(2000, 0, [0, 0, 0, 0, 1, 0, 0, 0]));
    gate.Instructions.Add(new EmevdInstruction(1014, 0));
    gate.Parameters.Add(new EmevdParameter(0, 4, 0, 4));
    ev.Events.Add(gate);
    byte[] eb = ev.Write();
    var evBack = Emevd.Read(eb);
    Check("emevd round trip", evBack.Write().SequenceEqual(eb));
    Check("emevd empty event offset is 64-bit -1", BitConverter.ToUInt64(eb, 0x90 + 0x10) == ulong.MaxValue);
    Check("emevd rest behaviour", evBack.Events[1].Rest == EmevdRest.Restart);
    gate.Parameters.Add(new EmevdParameter(5, 0, 0, 4));
    Throws<InvalidDataException>("emevd refuses a parameter naming a missing instruction", () => ev.Write());

    // PARAM/PARAMDEF: bitfields pack LSB first in same-size units; whitespace in "name : 1".
    var def = new Paramdef { DataVersion = 2, ParamType = "SYNTHETIC_PARAM_ST" };
    def.Fields.Add(new ParamdefField { InternalName = "id", StorageType = "s32", TypeName = "s32", ByteCount = 4 });
    def.Fields.Add(new ParamdefField { InternalName = "a:1", StorageType = "u8", TypeName = "u8", ByteCount = 1 });
    def.Fields.Add(new ParamdefField { InternalName = "b : 3", StorageType = "u8", TypeName = "u8", ByteCount = 1 });
    def.Fields.Add(new ParamdefField { InternalName = "c:2", StorageType = "u16", TypeName = "u16", ByteCount = 2 });
    def.Fields.Add(new ParamdefField { InternalName = "pad[1]", StorageType = "dummy8", TypeName = "dummy8", ByteCount = 1 });
    var layout = new ParamLayout(def);
    Check("param layout size", layout.RowSize == 4 + 1 + 2 + 1, layout.RowSize.ToString(CultureInfo.InvariantCulture));
    Check("param bitfield b shares a's unit at bit 1", layout.Cell("b") is { Offset: 4, BitOffset: 1, Bits: 3 });
    Check("param u16 bitfield opens a new unit", layout.Cell("c") is { Offset: 5, Size: 2, BitOffset: 0 });
    var param = new Param { ParamType = def.ParamType, DataVersion = 2, RowSize = layout.RowSize };
    var row = new ParamRow(7, null, new byte[layout.RowSize]);
    param.Rows.Add(row);
    layout.Set(row, "b", 5u); layout.Set(row, "a", 1u); layout.Set(row, "id", 1234);
    Check("param bit packing", row.Data[4] == 0b1011);
    Check("param get", (uint)layout.Get(row, "b") == 5 && (int)layout.Get(row, "id") == 1234);
    param.Rows.Add(row.Clone(3, "AP clone"));
    var pBack = Param.Read(param.Write());
    Check("param round trip keeps order and null name", pBack.Rows.Select(r => r.Id).SequenceEqual(new[] { 7, 3 })
        && pBack.Rows[0].Name is null && pBack.Rows[1].Name == "AP clone" && pBack.Write().SequenceEqual(param.Write()));
    param.Rows.Add(new ParamRow(7, "dup", new byte[layout.RowSize]));
    Throws<InvalidDataException>("param lookup refuses duplicate ids", () => param.Row(7));
    Check("paramdef round trip", Paramdef.Read(def.Write()).Write().SequenceEqual(def.Write()));

    SyntheticMap();
}

MsbPart NewPart(int type, int model, string name, int typeBlockSize)
{
    var header = new byte[0xA0];
    BlockBytes.I32(header, 0x04, type);
    BlockBytes.I32(header, 0x0C, model);
    var entity = new byte[16];
    BlockBytes.I32(entity, 0, -1);
    return new MsbPart("", name, "", header, entity, typeBlockSize > 0 ? new byte[typeBlockSize] : null, new byte[32], type == MsbPartType.Collision ? new byte[80] : null);
}

void SyntheticMap()
{
    var map = new Msbb();
    int piece = map.AddModel(new MsbModel(0, "m000000", ""));
    int enemyModel = map.AddModel(new MsbModel(2, "c1000", ""));
    int hitModel = map.AddModel(new MsbModel(5, "h000000", ""));
    map.AddPart(NewPart(MsbPartType.MapPiece, piece, "m000000_0000", 8));
    map.AddPart(NewPart(MsbPartType.Collision, hitModel, "h000000_0000", 24));
    map.AddPart(NewPart(MsbPartType.Collision, hitModel, "h000001_0000", 24));
    var enemy = NewPart(MsbPartType.Enemy, enemyModel, "c1000_0000", 64);
    var eb = new MsbEnemyBlock(enemy);
    for (int i = 0; i < 8; i++) eb.MovementRegion(i, -1);
    eb.CollisionPartIndex = 2;                       // h000001_0000
    var connect = NewPart(MsbPartType.ConnectCollision, hitModel, "h000002_0000", 16);
    BlockBytes.I32(connect.TypeBlock!, 0, 1);        // collision sublist #1 = h000001_0000
    map.AddPart(enemy);
    map.AddPart(connect);
    var region = new MsbRegion("spawn", new byte[0x20], new byte[4], new byte[4], [], new byte[4]);
    int regionAt = map.AddRegion(region);
    var gen = new MsbEvent("Generator_00", 1, MsbEventType.Generator, new byte[16], new byte[256]);
    gen.PartIndex = -1; gen.RegionIndex = -1;
    for (int i = 0; i < 8; i++) BlockBytes.I32(gen.TypeBlock, 0x30 + 4 * i, i == 0 ? regionAt : -1);
    for (int i = 0; i < 32; i++) BlockBytes.I32(gen.TypeBlock, 0x50 + 4 * i, i == 0 ? map.PartIndex("c1000_0000") : -1);
    map.AddEvent(gen);

    var before = map.ResolveReferences().ToList();
    var extra = NewPart(MsbPartType.Collision, hitModel, "h000009_0000", 24);
    map.AddPart(extra);                               // lands after the other collisions, before the enemy
    var after = map.ResolveReferences().Where(x => !ReferenceEquals(x.Owner, extra)).ToList();
    Check("synthetic msb insert keeps reference targets",
        before.Count == after.Count && before.Zip(after).All(x => ReferenceEquals(x.First.Target, x.Second.Target)));
    Check("synthetic msb enemy still names h000001 by identity",
        ReferenceEquals(map.Parts[new MsbEnemyBlock(enemy).CollisionPartIndex], map.Parts.First(p => p.Name == "h000001_0000")));
    Check("synthetic msb types grouped: enemy precedes collisions", map.Parts.Select(p => p.Type).SequenceEqual(new[] { 0, 2, 5, 5, 5, 11 }));
    Check("synthetic msb connect-collision sublist index kept", BlockBytes.I32(connect.TypeBlock!, 0) == 1);
    byte[] w = map.Write();
    Check("synthetic msb write/read/write is stable", Msbb.Read(w).Write().SequenceEqual(w));
    Throws<InvalidDataException>("synthetic msb refuses duplicate-name lookup", () =>
    {
        map.AddPart(NewPart(MsbPartType.MapPiece, piece, "m000000_0000", 8));
        map.PartIndex("m000000_0000");
    });
    Throws<InvalidOperationException>("synthetic msb refuses removing a referenced part", () => map.RemovePart(map.PartIndex("c1000_0000")));
}

void Corpus(string root, string? csvDir, string? outDir)
{
    if (!Directory.Exists(root)) { Check("corpus root exists", false, root); return; }
    // Paramdefs first: the walk would otherwise reach param/ before paramdef/ and match nothing.
    var defsByType = new Dictionary<string, Paramdef>(StringComparer.Ordinal);
    foreach (var f in Bnd4.Read(Path.Combine(root, "paramdef", "paramdef.paramdefbnd.dcx")).Files)
    {
        var def = Paramdef.Read(f.Data);
        defsByType[def.ParamType] = def;
    }
    Check("paramdefs loaded before params", defsByType.Count > 0);
    foreach (var path in Directory.EnumerateFiles(root, "*", SearchOption.AllDirectories).Order(StringComparer.Ordinal))
    {
        string name = Path.GetFileName(path);
        if (name.EndsWith("bnd.dcx", StringComparison.Ordinal))
        {
            if (kinds is null || kinds.Contains(name.Split('.')[^2])) Bundle(path, name, defsByType, csvDir, outDir, root);
        }
        else if (name.EndsWith(".emevd.dcx", StringComparison.Ordinal) && (kinds is null || kinds.Contains("emevd")))
            Event(path, outDir, root);
        else if (name.EndsWith(".msb.dcx", StringComparison.Ordinal) && (kinds is null || kinds.Contains("msb")))
            Map(path, outDir, root);
    }
    if ((kinds is null || kinds.Overlaps(["parambnd","paramdefbnd","luabnd","msgbnd","ffxbnd"])) && counts.GetValueOrDefault("files bnd4") == 0) Check("corpus had bundles", false);
    if (kinds is null || kinds.Contains("msb"))
        Check("msb edit and stale-index controls ran", counts.GetValueOrDefault("msb stale-index controls run") > 0);
    if (csvDir is not null) Check("csv cells were compared", counts.Keys.Any(k => k.StartsWith("ok   csv cell", StringComparison.Ordinal)));
}

void Map(string path, string? outDir, string root)
{
    byte[] file = File.ReadAllBytes(path);
    byte[] bodyIn = Dcx.Decompress(file);
    var map = Msbb.ReadFile(file);
    Count("files msb");
    Check("msb write(read(f)) == f", map.Write().SequenceEqual(bodyIn), path);
    // Edit control on maps that have every kind of reference we renumber.
    if (map.Parts.Any(p => p.Type == MsbPartType.ConnectCollision) && map.Parts.Any(p => p.Type == MsbPartType.Enemy)
        && counts.GetValueOrDefault("msb edit controls") < 12)
    {
        Count("msb edit controls");
        EditControl(map, path, outDir, root);
    }
}

void EditControl(Msbb map, string path, string? outDir, string root)
{
    var before = map.ResolveReferences().ToList();
    int enemy = map.Parts.Select((p, i) => (p, i)).First(x => x.p.Type == MsbPartType.Enemy).i;
    int collision = map.Parts.Select((p, i) => (p, i)).First(x => x.p.Type == MsbPartType.Collision).i;
    var enemyClone = map.Parts[enemy].Clone(); enemyClone.Name += "_ap";
    var collisionClone = map.Parts[collision].Clone(); collisionClone.Name += "_ap";
    map.AddPart(enemyClone);
    int newCollision = map.AddPart(collisionClone);
    var after = map.ResolveReferences().ToList();
    var originalOwners = before.Select(b => b.Owner).ToHashSet(ReferenceEqualityComparer.Instance);
    var afterOriginal = after.Where(a => originalOwners.Contains(a.Owner)).ToList();
    Check("msb insert keeps every reference on its target",
        before.Count == afterOriginal.Count && before.Zip(afterOriginal).All(x => ReferenceEquals(x.First.Target, x.Second.Target)
            && x.First.Field == x.Second.Field), path);
    Check("msb new collision lands in the collision group",
        map.Parts[newCollision - 1].Type == MsbPartType.Collision && ReferenceEquals(map.Parts[newCollision], collisionClone), path);

    // The same identities survive a write and re-read (compared by table position).
    var reread = Msbb.Read(map.Write());
    int Pos(object o) => o switch
    {
        MsbPart p => map.Parts.ToList().IndexOf(p), MsbRegion g => map.Regions.ToList().IndexOf(g),
        MsbModel m => map.Models.ToList().IndexOf(m), MsbEvent e => map.Events.ToList().IndexOf(e), _ => -1,
    };
    int PosR(object o) => o switch
    {
        MsbPart p => reread.Parts.ToList().IndexOf(p), MsbRegion g => reread.Regions.ToList().IndexOf(g),
        MsbModel m => reread.Models.ToList().IndexOf(m), MsbEvent e => reread.Events.ToList().IndexOf(e), _ => -1,
    };
    var a1 = map.ResolveReferences().Select(x => (Pos(x.Owner), x.Field, Pos(x.Target))).ToList();
    var a2 = reread.ResolveReferences().Select(x => (PosR(x.Owner), x.Field, PosR(x.Target))).ToList();
    Check("msb edited references survive write and re-read", a1.SequenceEqual(a2), path);

    // Negative control: a stale but in-range connect-collision value names a different collision.
    var connect = map.Parts.FirstOrDefault(p => p.Type == MsbPartType.ConnectCollision && BlockBytes.I32(p.TypeBlock!, 0) > 0);
    if (connect is null) { Emit(outDir, root, path.Replace(".msb.dcx", "_edited.msb.dcx"), map.WriteDcx()); return; }
    Count("msb stale-index controls run");
    var target = map.ResolveReferences().First(x => ReferenceEquals(x.Owner, connect) && x.Field.EndsWith(".t+0x0", StringComparison.Ordinal)).Target;
    int value = BlockBytes.I32(connect.TypeBlock!, 0);
    {
        BlockBytes.I32(connect.TypeBlock!, 0, value - 1);
        var stale = map.ResolveReferences().First(x => ReferenceEquals(x.Owner, connect) && x.Field.EndsWith(".t+0x0", StringComparison.Ordinal)).Target;
        Check("msb stale connect-collision index names the wrong collision (control)", !ReferenceEquals(stale, target), path);
        BlockBytes.I32(connect.TypeBlock!, 0, value);
    }
    Emit(outDir, root, path.Replace(".msb.dcx", "_edited.msb.dcx"), map.WriteDcx());
}

void Event(string path, string? outDir, string root)
{
    byte[] file = File.ReadAllBytes(path);
    byte[] bodyIn = Dcx.Decompress(file);
    var e = Emevd.ReadFile(file);
    Count("files emevd");
    Check("emevd write(read(f)) == f", e.Write().SequenceEqual(bodyIn), path);
    Emit(outDir, root, path, e.WriteDcx());
}

void Bundle(string path, string name, Dictionary<string, Paramdef> defs, string? csvDir, string? outDir, string root)
{
    byte[] file = File.ReadAllBytes(path);
    byte[] bodyIn = Dcx.Decompress(file);
    var bnd = Bnd4.Read(bodyIn);
    Count("files bnd4");
    Check("bnd4 write(read(b)) == b", bnd.Write().SequenceEqual(bodyIn), path);

    if (name.EndsWith(".paramdefbnd.dcx", StringComparison.Ordinal))
        foreach (var f in bnd.Files)
        {
            var def = Paramdef.Read(f.Data);
            Count("files paramdef");
            byte[] w = def.Write();
            int end = EndOfDescriptions(f.Data);
            Check("paramdef write == file up to its zero tail (size field aside)",
                w.AsSpan(4, end - 4).SequenceEqual(f.Data.AsSpan(4, end - 4)), f.Name);
        }

    foreach (var f in bnd.Files)
    {
        string leaf = f.LeafName;
        if (leaf.EndsWith(".param", StringComparison.Ordinal))
        {
            var p = Param.Read(f.Data);
            Count("files param");
            byte[] w = p.Write();
            Check("param canonical write == file minus zero tail",
                w.Length <= f.Data.Length && f.Data.AsSpan(0, w.Length).SequenceEqual(w)
                && f.Data.AsSpan(w.Length).IndexOfAnyExcept((byte)0) < 0 && f.Data.Length - w.Length <= 12, f.Name);
            Check("param has a paramdef of its type", defs.TryGetValue(p.ParamType, out var def), f.Name);
            if (def is not null)
            {
                var layout = p.Layout(def);
                Check("paramdef layout size == row size", layout.RowSize == p.RowSize || p.Rows.Count == 0, f.Name);
                if (csvDir is not null) CompareCsv(Path.Combine(csvDir, leaf[..^6] + ".csv"), p, layout);
            }
        }
        else if (leaf.EndsWith(".fmg", StringComparison.Ordinal))
        {
            var fmg = Fmg.Read(f.Data);
            Count("files fmg");
            byte[] w = fmg.Write();
            int end = w.Length; // canonical writes end exactly after the last string
            Check("fmg write == file up to its zero tail (size field aside)",
                w.AsSpan(8, end - 8).SequenceEqual(f.Data.AsSpan(8, end - 8)) && w.AsSpan(0, 4).SequenceEqual(f.Data.AsSpan(0, 4))
                && f.Data.AsSpan(end).IndexOfAnyExcept((byte)0) < 0, f.Name);
        }
        else if (leaf.EndsWith(".luainfo", StringComparison.Ordinal))
        {
            Count("files luainfo");
            Check("luainfo write(read(f)) == f", LuaInfo.Read(f.Data).Write().SequenceEqual(f.Data), f.Name);
        }
        else if (leaf.EndsWith(".luagnl", StringComparison.Ordinal))
        {
            Count("files luagnl");
            Check("luagnl write(read(f)) == f", LuaGnl.Read(f.Data).Write().SequenceEqual(f.Data), f.Name);
        }
    }
    string kind = name.Split('.')[^2];
    if (outKinds is null || outKinds.Contains(kind)) Emit(outDir, root, path, bnd.WriteDcx());
}

static int EndOfDescriptions(byte[] def)
{
    int count = BitConverter.ToUInt16(def, 8);
    bool unicode = def[0x2D] == 1;
    int end = 0x38 + 0xD0 * count;
    for (int k = 0; k < count; k++)
    {
        long d = BitConverter.ToInt64(def, 0x38 + 0xD0 * k + 0x68);
        if (d == 0) continue;
        int i = (int)d;
        if (unicode) { while (def[i] != 0 || def[i + 1] != 0) i += 2; i += 2; }
        else { while (def[i] != 0) i++; i++; }
        end = Math.Max(end, i);
    }
    return end;
}

void CompareCsv(string csvPath, Param p, ParamLayout layout)
{
    if (!File.Exists(csvPath)) return;
    var lines = File.ReadAllLines(csvPath);
    var header = lines[0].TrimEnd().TrimEnd(',').Split(','); // the export's header ends with a stray comma
    if (lines.Length - 1 != p.Rows.Count) { Count("csv row count differs (patch layer?)"); return; }
    var cols = header.Select((h, i) => (h, i)).Where(x => layout.HasCell(x.h)).ToList();
    for (int r = 0; r < p.Rows.Count; r++)
    {
        var cells = lines[r + 1].TrimEnd().Split(',');
        if (cells.Length != header.Length) { Count("csv line skipped (comma in a name)"); continue; }
        Check("csv id", int.Parse(cells[0], CultureInfo.InvariantCulture) == p.Rows[r].Id);
        foreach (var (h, i) in cols)
        {
            var c = layout.Cell(h);
            object v = layout.Get(p.Rows[r], c);
            if (v is byte[]) continue;
            bool ok = v is float f
                ? Math.Abs(f - float.Parse(cells[i], CultureInfo.InvariantCulture)) <= 1e-4 * Math.Max(1, Math.Abs(f))
                : Convert.ToString(v, CultureInfo.InvariantCulture) == cells[i];
            Check("csv cell " + (c.BitOffset is null ? c.StorageType : "bitfield"), ok, $"{p.ParamType} {p.Rows[r].Id} {h}: {v} vs {cells[i]}");
        }
    }
}

static void Emit(string? outDir, string root, string path, byte[] bytes)
{
    if (outDir is null) return;
    string target = Path.Combine(outDir, Path.GetRelativePath(root, path));
    Directory.CreateDirectory(Path.GetDirectoryName(target)!);
    File.WriteAllBytes(target, bytes);
}
