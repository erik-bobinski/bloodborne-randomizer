using System.Numerics;
using BBFormats;

// Synthetic map, param and binder entries for the tests, in BBFormats terms.
// No game bytes. Where a field is not given it takes the value the old
// library's default-constructed entry had (measured by printing the canonical
// JSON of those entries); the provenance witnesses pin those values.
internal static class Syn
{
    static readonly uint[] AllGroups = Enumerable.Repeat(uint.MaxValue, 8).ToArray();

    // ---------------------------------------------------------------- models

    internal static int Model(Msbb map, int type, string name, string sibPath = "") =>
        MapAccess.EnsureModel(map, name, type, sibPath);

    // ---------------------------------------------------------------- parts

    static MsbPart NewPart(int type, string name, int modelIndex, int entityId, int typeBlockSize, bool gparam)
    {
        var header = new byte[0xA0];
        BlockBytes.I32(header, 0x04, type);
        BlockBytes.I32(header, 0x0C, modelIndex);
        BlockBytes.Vec3(header, 0x30, Vector3.One);
        var entity = new byte[16];
        BlockBytes.I32(entity, 0, entityId);
        var part = new MsbPart("", name, "", header, entity, new byte[typeBlockSize], gparam ? new byte[32] : null, null);
        part.DrawGroups = AllGroups; part.DisplayGroups = AllGroups; part.BackreadGroups = AllGroups;
        return part;
    }

    /// <summary>An enemy or dummy enemy. Its model is added if missing; a collision is named by label.</summary>
    internal static MsbPart Enemy(Msbb map, string name, int entityId, string model = "", Vector3 position = default,
        Vector3 rotation = default, bool dummy = false, int npc = -1, int think = -1, int chara = -1, int talk = -1,
        int unkT18 = 0, int initAnim = 0, int damageAnim = 0, string? collision = null)
    {
        int modelIndex = model == "" ? -1 : Model(map, MsbPartType.Enemy, model);
        var part = NewPart(dummy ? MsbPartType.DummyEnemy : MsbPartType.Enemy, name, modelIndex, entityId, 64, gparam: true);
        part.Position = position; part.Rotation = rotation;
        var block = new MsbEnemyBlock(part);
        block.NpcParamId = npc; block.ThinkParamId = think; block.CharaInitId = chara; block.TalkId = talk;
        block.UnkT18 = unkT18; block.InitAnimId = initAnim; block.DamageAnimId = damageAnim;
        block.CollisionPartIndex = collision is null ? -1 : MapAccess.RequirePart(map, collision, "synthetic collision");
        for (int i = 0; i < 8; i++) block.MovementRegion(i, -1);
        map.AddPart(part);
        return part;
    }

    internal static MsbPart Object(Msbb map, string name, int entityId, string model, string modelSibPath = "")
    {
        var part = NewPart(MsbPartType.Object, name, Model(map, MsbPartType.Object, model, modelSibPath), entityId, 32, gparam: true);
        var block = part.TypeBlock!;
        BlockBytes.I32(block, 0x08, -1); // no collision
        for (int i = 0; i < 4; i++) BlockBytes.I16(block, 0x10 + 2 * i, -1); // animation ids
        map.AddPart(part);
        return part;
    }

    internal static MsbPart Collision(Msbb map, string name, string model = "h0000")
    {
        var part = NewPart(MsbPartType.Collision, name, Model(map, MsbPartType.Collision, model), -1, 24, gparam: true);
        map.AddPart(part);
        return part;
    }

    internal static MsbPart Part(Msbb map, string label) => map.Parts[MapAccess.RequirePart(map, label, "synthetic")];
    internal static int Index(Msbb map, string label) => MapAccess.RequirePart(map, label, "synthetic");
    internal static MsbEnemyBlock EnemyOf(Msbb map, string label) => new(Part(map, label));
    internal static string? CollisionOf(Msbb map, string label) => MapAccess.Label(map.PartLabels(), EnemyOf(map, label).CollisionPartIndex);
    internal static bool Has(Msbb map, string label, int type) { int i = MapAccess.PartIndex(map, label); return i >= 0 && map.Parts[i].Type == type; }

    // ---------------------------------------------------------------- regions

    internal static MsbRegion Region(Msbb map, string name, int entityId, Vector3 position = default, Vector3 rotation = default,
        int shape = MsbRegion.Point, params float[] shapeData)
    {
        var header = new byte[0x20];
        BlockBytes.I32(header, 0, shape);
        // Shape data sizes (spec section 6.3): point none, circle and sphere one f32, cylinder two, box three.
        var data = new byte[shape switch { MsbRegion.Point => 0, MsbRegion.Circle or MsbRegion.Sphere => 4, MsbRegion.Cylinder => 8, _ => 12 }];
        for (int i = 0; i < shapeData.Length; i++) BlockBytes.F32(data, 4 * i, shapeData[i]);
        var trailing = new byte[4];
        var region = new MsbRegion(name, header, new byte[4], new byte[4], data, trailing) { Position = position, Rotation = rotation, EntityId = entityId };
        map.AddRegion(region);
        return region;
    }

    internal static MsbRegion RegionOf(Msbb map, string label) => map.Regions[MapAccess.RequireRegion(map, label, "synthetic")];

    // ---------------------------------------------------------------- events

    static MsbEvent NewEvent(Msbb map, int type, string name, int eventId, int entityId, string? part, string? region, int typeBlockSize)
    {
        var common = new byte[16];
        var e = new MsbEvent(name, unchecked((uint)eventId), type, common, new byte[typeBlockSize]) {
            PartIndex = string.IsNullOrEmpty(part) ? -1 : MapAccess.RequirePart(map, part, "synthetic event"),
            RegionIndex = string.IsNullOrEmpty(region) ? -1 : MapAccess.RequireRegion(map, region, "synthetic event"),
            EntityId = entityId,
        };
        return e;
    }

    internal static MsbEvent Generator(Msbb map, string name, int eventId, int entityId, string? part = null, string? region = null,
        byte maxNum = 0, sbyte genType = 0, short limitNum = 0, short minGenNum = 0, short maxGenNum = 0, byte initialSpawnCount = 0,
        string[]? spawnParts = null, string[]? spawnPoints = null)
    {
        var e = NewEvent(map, MsbEventType.Generator, name, eventId, entityId, part, region, 256);
        var b = e.TypeBlock;
        b[0x00] = maxNum; b[0x01] = unchecked((byte)genType); BlockBytes.I16(b, 0x02, limitNum);
        BlockBytes.I16(b, 0x04, minGenNum); BlockBytes.I16(b, 0x06, maxGenNum); b[0x10] = initialSpawnCount;
        var generator = new MsbGeneratorBlock(e);
        for (int i = 0; i < MsbGeneratorBlock.PartSlots; i++)
            generator.SpawnPart(i, spawnParts is null || i >= spawnParts.Length || spawnParts[i] == "" ? -1 : MapAccess.RequirePart(map, spawnParts[i], "synthetic spawn"));
        for (int i = 0; i < MsbGeneratorBlock.RegionSlots; i++)
            generator.SpawnRegion(i, spawnPoints is null || i >= spawnPoints.Length || spawnPoints[i] == "" ? -1 : MapAccess.RequireRegion(map, spawnPoints[i], "synthetic spawn"));
        map.AddEvent(e);
        return e;
    }

    internal static MsbEvent Sfx(Msbb map, string name, int eventId, int entityId, string? part = null, string? region = null,
        int effectId = 0, bool startDisabled = false, byte unkE0C = 0, byte unkE0D = 0, byte unkE0E = 0, byte unkE0F = 0)
    {
        var e = NewEvent(map, MsbEventType.Sfx, name, eventId, entityId, part, region, 8);
        e.Common[12] = unkE0C; e.Common[13] = unkE0D; e.Common[14] = unkE0E; e.Common[15] = unkE0F;
        var block = new MsbSfxBlock(e) { EffectId = effectId, StartDisabled = startDisabled };
        map.AddEvent(e);
        return e;
    }

    internal static MsbEvent Event(Msbb map, int type, string name) =>
        MapAccess.Events(map, type).Single(e => e.Name == name);

    // ---------------------------------------------------------------- params and binders

    internal static Paramdef Def(string paramType, params string[] s32Fields)
    {
        var def = new Paramdef { ParamType = paramType, DataVersion = 1, UnicodeText = true };
        foreach (string field in s32Fields) def.Fields.Add(ParamdefField.Scalar("s32", field));
        return def;
    }

    internal static Param Table(Paramdef def)
    {
        var layout = new ParamLayout(def);
        var table = new Param { ParamType = def.ParamType, DataVersion = def.DataVersion, UnicodeNames = true, RowSize = layout.RowSize };
        table.Bind(def);
        return table;
    }

    /// <summary>A zeroed row bound to the table's definition.</summary>
    internal static ParamRow Row(Param table, int id, string? name)
    {
        var row = new ParamRow(id, name, new byte[table.RowSize]);
        table.BindRow(row);
        return row;
    }

    /// <summary>
    /// Write a binder after overwriting some entries' ids in the bytes (entry +0x1C). The writer refuses
    /// non-ascending ids, so this is how a test builds a malformed input with a duplicate id.
    /// </summary>
    internal static void WriteWithIds(Bnd4 binder, string path, params (int Entry, int Id)[] patches)
    {
        byte[] bytes = binder.Write();
        foreach (var (entry, id) in patches) BitConverter.GetBytes(id).CopyTo(bytes, 0x40 + 36 * entry + 0x1C);
        File.WriteAllBytes(path, Dcx.Compress(bytes, binder.DcxTemplate));
    }

    internal static Bnd4 Binder(params (int Id, string Name, byte[] Data)[] files)
    {
        var binder = new Bnd4();
        foreach (var (id, name, data) in files) binder.Files.Add(new Bnd4File(id, name, data));
        return binder;
    }
}
