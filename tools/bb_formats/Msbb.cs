using System.Buffers.Binary;
using System.Numerics;

namespace BBFormats;

/// <summary>Which table an index refers to.</summary>
public enum MsbTable { Models, Events, Regions, Parts }

/// <summary>Part types (SPEC-cleanroom-msbb.md section 6.4).</summary>
public static class MsbPartType
{
    public const int MapPiece = 0, Object = 1, Enemy = 2, Player = 4, Collision = 5, Navmesh = 8,
        DummyObject = 9, DummyEnemy = 10, ConnectCollision = 11;
}

/// <summary>Event types (SPEC-cleanroom-msbb.md section 6.2).</summary>
public static class MsbEventType
{
    public const int Sound = 1, Sfx = 2, Treasure = 4, Generator = 5, Tutorial = 6, ObjectAction = 7,
        Resurrection = 8, MapOffset = 9, NavmeshBank = 10, EnvLight = 11, Wind = 13, PatrolRoute = 14,
        DarknessLock = 15, Platoon = 16, SummonPoint = 17;
}

/// <summary>Little-endian field access over an entry block.</summary>
public static class BlockBytes
{
    public static int I32(byte[] b, int o) => BinaryPrimitives.ReadInt32LittleEndian(b.AsSpan(o));
    public static void I32(byte[] b, int o, int v) => BinaryPrimitives.WriteInt32LittleEndian(b.AsSpan(o), v);
    public static short I16(byte[] b, int o) => BinaryPrimitives.ReadInt16LittleEndian(b.AsSpan(o));
    public static void I16(byte[] b, int o, short v) => BinaryPrimitives.WriteInt16LittleEndian(b.AsSpan(o), v);
    public static uint U32(byte[] b, int o) => BinaryPrimitives.ReadUInt32LittleEndian(b.AsSpan(o));
    public static void U32(byte[] b, int o, uint v) => BinaryPrimitives.WriteUInt32LittleEndian(b.AsSpan(o), v);
    public static float F32(byte[] b, int o) => BinaryPrimitives.ReadSingleLittleEndian(b.AsSpan(o));
    public static void F32(byte[] b, int o, float v) => BinaryPrimitives.WriteSingleLittleEndian(b.AsSpan(o), v);
    public static Vector3 Vec3(byte[] b, int o) => new(F32(b, o), F32(b, o + 4), F32(b, o + 8));
    public static void Vec3(byte[] b, int o, Vector3 v) { F32(b, o, v.X); F32(b, o + 4, v.Y); F32(b, o + 8, v.Z); }
}

/// <summary>Model entry (section 6.1). Per-type index and instance count are derived on write.</summary>
public sealed class MsbModel
{
    public int Type { get; set; }
    public string Name { get; set; }
    public string SibPath { get; set; }

    public MsbModel(int type, string name, string sibPath) { Type = type; Name = name; SibPath = sibPath; }
    public MsbModel Clone() => new(Type, Name, SibPath);
}

/// <summary>
/// Event entry (section 6.2). The common block holds part index (+0x0), region index (+0x4), entity id
/// (+0x8) and four flag bytes; the type block's layout depends on <see cref="Type"/>. Events of type -1
/// are carried as an opaque entry, but they do have the standard common block (its offset is at entry
/// +0x18); the index and entity accessors read and write it in place, and its part and region indices are
/// renumbered like any other event's (spec section 6.2).
/// </summary>
public sealed class MsbEvent
{
    public string Name { get; set; }
    /// <summary>Event id at +0x08. Not an index; preserved.</summary>
    public uint EventId { get; set; }
    public int Type { get; set; }
    /// <summary>16 bytes.</summary>
    public byte[] Common { get; set; }
    public byte[] TypeBlock { get; set; }
    /// <summary>Header bytes +0x14..+0x17 (0 in the game).</summary>
    public uint Reserved14 { get; set; }
    /// <summary>For type -1 only: the whole entry, written back verbatim.</summary>
    public byte[]? Opaque { get; set; }

    public MsbEvent(string name, uint eventId, int type, byte[] common, byte[] typeBlock)
    { Name = name; EventId = eventId; Type = type; Common = common; TypeBlock = typeBlock; }

    public int PartIndex { get => BlockBytes.I32(CommonBytes, CommonAt); set => BlockBytes.I32(CommonBytes, CommonAt, value); }
    public int RegionIndex { get => BlockBytes.I32(CommonBytes, CommonAt + 4); set => BlockBytes.I32(CommonBytes, CommonAt + 4, value); }
    public int EntityId { get => BlockBytes.I32(CommonBytes, CommonAt + 8); set => BlockBytes.I32(CommonBytes, CommonAt + 8, value); }

    /// <summary>The bytes holding the common block, and where in them it starts.</summary>
    internal byte[] CommonBytes => Opaque ?? Common;
    internal int CommonAt => Opaque is null ? 0 : OpaqueCommonOffset(Opaque, Name);

    internal static int OpaqueCommonOffset(byte[] entry, string name)
    {
        long at = entry.Length >= 0x20 ? BinaryPrimitives.ReadInt64LittleEndian(entry.AsSpan(0x18)) : 0;
        if (at <= 0 || at + 16 > entry.Length) throw new InvalidDataException($"MSBB: opaque event {name} has no common block");
        return (int)at;
    }

    public MsbEvent Clone() => new(Name, EventId, Type, (byte[])Common.Clone(), (byte[])TypeBlock.Clone())
    { Reserved14 = Reserved14, Opaque = (byte[]?)Opaque?.Clone() };
}

/// <summary>Region entry (section 6.3). Regions have no subtypes, only shapes.</summary>
public sealed class MsbRegion
{
    public const int Point = 0, Circle = 1, Sphere = 2, Cylinder = 3, Box = 5;

    public string Name { get; set; }
    /// <summary>Header bytes +0x10..+0x2F: shape (u32), position, rotation, and 4 unknown bytes.</summary>
    public byte[] Header { get; set; }
    public byte[] BlockA { get; set; }
    public byte[] BlockB { get; set; }
    /// <summary>Shape floats; empty for a point.</summary>
    public byte[] ShapeData { get; set; }
    /// <summary>4 bytes; the entity id.</summary>
    public byte[] Trailing { get; set; }

    public MsbRegion(string name, byte[] header, byte[] blockA, byte[] blockB, byte[] shapeData, byte[] trailing)
    { Name = name; Header = header; BlockA = blockA; BlockB = blockB; ShapeData = shapeData; Trailing = trailing; }

    public int Shape => BlockBytes.I32(Header, 0);
    public Vector3 Position { get => BlockBytes.Vec3(Header, 0x04); set => BlockBytes.Vec3(Header, 0x04, value); }
    public Vector3 Rotation { get => BlockBytes.Vec3(Header, 0x10); set => BlockBytes.Vec3(Header, 0x10, value); }
    public int EntityId { get => BlockBytes.I32(Trailing, 0); set => BlockBytes.I32(Trailing, 0, value); }

    public MsbRegion Clone() => new(Name, (byte[])Header.Clone(), (byte[])BlockA.Clone(), (byte[])BlockB.Clone(),
        (byte[])ShapeData.Clone(), (byte[])Trailing.Clone());

    internal static int ShapeSize(int shape) => shape switch
    {
        Point => 0, Circle => 4, Sphere => 4, Cylinder => 8, Box => 12,
        _ => throw new InvalidDataException($"MSBB: unknown region shape {shape}"),
    };
}

/// <summary>Part entry (section 6.4).</summary>
public sealed class MsbPart
{
    public string Comment { get; set; }
    public string Name { get; set; }
    public string SibPath { get; set; }
    /// <summary>Header bytes +0x10..+0xAF, exactly 0xA0 bytes (instance id, type, model index, transform, groups).</summary>
    public byte[] Header { get; set; }
    /// <summary>16 bytes: entity id, then flag bytes.</summary>
    public byte[] Entity { get; set; }
    public byte[]? TypeBlock { get; set; }
    /// <summary>32 bytes or null.</summary>
    public byte[]? Gparam { get; set; }
    /// <summary>Collision-only 80-byte block, or null.</summary>
    public byte[]? Extra { get; set; }

    public MsbPart(string comment, string name, string sibPath, byte[] header, byte[] entity, byte[]? typeBlock, byte[]? gparam, byte[]? extra)
    { Comment = comment; Name = name; SibPath = sibPath; Header = header; Entity = entity; TypeBlock = typeBlock; Gparam = gparam; Extra = extra; }

    // Header offsets below are entry offsets minus 0x10.
    public int InstanceId { get => BlockBytes.I32(Header, 0x00); set => BlockBytes.I32(Header, 0x00, value); }
    public int Type => BlockBytes.I32(Header, 0x04);
    public int ModelIndex { get => BlockBytes.I32(Header, 0x0C); set => BlockBytes.I32(Header, 0x0C, value); }
    public Vector3 Position { get => BlockBytes.Vec3(Header, 0x18); set => BlockBytes.Vec3(Header, 0x18, value); }
    public Vector3 Rotation { get => BlockBytes.Vec3(Header, 0x24); set => BlockBytes.Vec3(Header, 0x24, value); }
    public Vector3 Scale { get => BlockBytes.Vec3(Header, 0x30); set => BlockBytes.Vec3(Header, 0x30, value); }
    public uint[] DrawGroups { get => Groups(0x3C); set => Groups(0x3C, value); }
    public uint[] DisplayGroups { get => Groups(0x5C); set => Groups(0x5C, value); }
    public uint[] BackreadGroups { get => Groups(0x7C); set => Groups(0x7C, value); }
    public int EntityId { get => BlockBytes.I32(Entity, 0); set => BlockBytes.I32(Entity, 0, value); }

    uint[] Groups(int o) => Enumerable.Range(0, 8).Select(i => BlockBytes.U32(Header, o + 4 * i)).ToArray();
    void Groups(int o, uint[] v)
    {
        if (v.Length != 8) throw new ArgumentException("MSBB: group arrays hold 8 words");
        for (int i = 0; i < 8; i++) BlockBytes.U32(Header, o + 4 * i, v[i]);
    }

    /// <summary>
    /// A new enemy or dummy-enemy part: scale 1, no entity id, no collision or movement regions, no
    /// animations, empty groups. For synthetic maps; real edits clone a donor instead.
    /// </summary>
    public static MsbPart NewEnemy(string name, int modelIndex, bool dummy, Vector3 position)
    {
        var header = new byte[0xA0];
        BlockBytes.I32(header, 0x04, dummy ? MsbPartType.DummyEnemy : MsbPartType.Enemy);
        BlockBytes.I32(header, 0x0C, modelIndex);
        BlockBytes.Vec3(header, 0x18, position);
        BlockBytes.Vec3(header, 0x30, Vector3.One);
        var entity = new byte[16];
        BlockBytes.I32(entity, 0, -1);
        var block = new byte[64];
        BlockBytes.I32(block, 0x18, -1);
        BlockBytes.I32(block, 0x1C, -1);
        BlockBytes.I16(block, 0x20, -1);
        for (int i = 0; i < 8; i++) BlockBytes.I16(block, 0x28 + 2 * i, -1);
        BlockBytes.I32(block, 0x38, -1);
        BlockBytes.I32(block, 0x3C, -1);
        return new MsbPart("", name, "", header, entity, block, new byte[32], null);
    }

    public MsbPart Clone() => new(Comment, Name, SibPath, (byte[])Header.Clone(), (byte[])Entity.Clone(),
        (byte[]?)TypeBlock?.Clone(), (byte[]?)Gparam?.Clone(), (byte[]?)Extra?.Clone());
}

/// <summary>
/// Enemy / dummy-enemy type block (64 bytes) as named fields. Wraps the part's own bytes; writes go
/// straight through.
/// </summary>
public readonly struct MsbEnemyBlock
{
    readonly byte[] b;
    public MsbEnemyBlock(MsbPart part)
    {
        if (part.Type is not (MsbPartType.Enemy or MsbPartType.DummyEnemy) || part.TypeBlock is not { Length: 64 })
            throw new InvalidOperationException($"MSBB: part {part.Name} is not an enemy");
        b = part.TypeBlock;
    }
    public int ThinkParamId { get => BlockBytes.I32(b, 0x08); set => BlockBytes.I32(b, 0x08, value); }
    public int NpcParamId { get => BlockBytes.I32(b, 0x0C); set => BlockBytes.I32(b, 0x0C, value); }
    public int TalkId { get => BlockBytes.I32(b, 0x10); set => BlockBytes.I32(b, 0x10, value); }
    public int CharaInitId { get => BlockBytes.I32(b, 0x14); set => BlockBytes.I32(b, 0x14, value); }
    /// <summary>+0x18, printed as unk_t18 by our tools.</summary>
    public int UnkT18 { get => BlockBytes.I32(b, 0x18); set => BlockBytes.I32(b, 0x18, value); }
    public int CollisionPartIndex { get => BlockBytes.I32(b, 0x1C); set => BlockBytes.I32(b, 0x1C, value); }
    public short UnkT20 { get => BlockBytes.I16(b, 0x20); set => BlockBytes.I16(b, 0x20, value); }
    public short MovementRegion(int i) => BlockBytes.I16(b, 0x28 + 2 * i);
    public void MovementRegion(int i, short v) => BlockBytes.I16(b, 0x28 + 2 * i, v);
    public int InitAnimId { get => BlockBytes.I32(b, 0x38); set => BlockBytes.I32(b, 0x38, value); }
    public int DamageAnimId { get => BlockBytes.I32(b, 0x3C); set => BlockBytes.I32(b, 0x3C, value); }
}

/// <summary>Treasure (event type 4) block: the holding part, item lots, flags.</summary>
public readonly struct MsbTreasureBlock
{
    readonly byte[] b;
    public MsbTreasureBlock(MsbEvent e)
    {
        if (e.Type != MsbEventType.Treasure) throw new InvalidOperationException($"MSBB: event {e.Name} is not a treasure");
        b = e.TypeBlock;
    }
    public int TreasurePartIndex { get => BlockBytes.I32(b, 0x08); set => BlockBytes.I32(b, 0x08, value); }
    public int ItemLot(int slot) => BlockBytes.I32(b, 0x10 + 4 * (slot - 1));
    public void ItemLot(int slot, int value) => BlockBytes.I32(b, 0x10 + 4 * (slot - 1), value);
    public bool InChest { get => b[0x40] != 0; set => b[0x40] = value ? (byte)1 : (byte)0; }
    public bool StartDisabled { get => b[0x41] != 0; set => b[0x41] = value ? (byte)1 : (byte)0; }
}

/// <summary>SFX (event type 2) block.</summary>
public readonly struct MsbSfxBlock
{
    readonly byte[] b;
    public MsbSfxBlock(MsbEvent e)
    {
        if (e.Type != MsbEventType.Sfx) throw new InvalidOperationException($"MSBB: event {e.Name} is not an SFX event");
        b = e.TypeBlock;
    }
    public int EffectId { get => BlockBytes.I32(b, 0); set => BlockBytes.I32(b, 0, value); }
    public bool StartDisabled { get => b[4] != 0; set => b[4] = value ? (byte)1 : (byte)0; }
}

/// <summary>Generator (event type 5) block. The settings bytes +0x00..+0x2F are opaque (spec section 6.2).</summary>
public readonly struct MsbGeneratorBlock
{
    readonly byte[] b;
    public MsbGeneratorBlock(MsbEvent e)
    {
        if (e.Type != MsbEventType.Generator) throw new InvalidOperationException($"MSBB: event {e.Name} is not a generator");
        b = e.TypeBlock;
    }
    public const int RegionSlots = 8, PartSlots = 32;
    public int SpawnRegion(int i) => BlockBytes.I32(b, 0x30 + 4 * i);
    public void SpawnRegion(int i, int v) => BlockBytes.I32(b, 0x30 + 4 * i, v);
    public int SpawnPart(int i) => BlockBytes.I32(b, 0x50 + 4 * i);
    public void SpawnPart(int i, int v) => BlockBytes.I32(b, 0x50 + 4 * i, v);
    public byte[] Settings => b[..0x30];
}

/// <summary>Object / dummy-object type block (32 bytes).</summary>
public readonly struct MsbObjectBlock
{
    readonly byte[] b;
    public MsbObjectBlock(MsbPart part)
    {
        if (part.Type is not (MsbPartType.Object or MsbPartType.DummyObject) || part.TypeBlock is not { Length: 32 })
            throw new InvalidOperationException($"MSBB: part {part.Name} is not an object");
        b = part.TypeBlock;
    }
    public int CollisionPartIndex { get => BlockBytes.I32(b, 0x08); set => BlockBytes.I32(b, 0x08, value); }
    public byte BreakTerm { get => b[0x0C]; set => b[0x0C] = value; }
    public short AnimId(int i) => BlockBytes.I16(b, 0x10 + 2 * i);
}

/// <summary>
/// Bloodborne map (SPEC-cleanroom-msbb.md). Tables are exposed read-only; insert and remove through
/// this class so that every index reference in section 7.3 is renumbered.
/// </summary>
public sealed class Msbb
{
    static readonly byte[] FileHeader = Convert.FromHexString("4D53422001000000100000000000" + "01FF");
    static readonly string[] TableNames = ["MODEL_PARAM_ST", "EVENT_PARAM_ST", "POINT_PARAM_ST", "PARTS_PARAM_ST"];

    readonly List<MsbModel> models = [];
    readonly List<MsbEvent> events = [];
    readonly List<MsbRegion> regions = [];
    readonly List<MsbPart> parts = [];

    public IReadOnlyList<MsbModel> Models => models;
    public IReadOnlyList<MsbEvent> Events => events;
    public IReadOnlyList<MsbRegion> Regions => regions;
    public IReadOnlyList<MsbPart> Parts => parts;
    public DcxTemplate DcxTemplate { get; set; } = DcxTemplate.Common;

    // ---------------------------------------------------------------- references (section 7.3)

    /// <summary>One index field: where it lives and what it names.</summary>
    sealed record Ref(MsbTable From, int OwnerType, char Block, int Offset, int Width, int Count, MsbTable To, bool CollisionSublist = false);

    // Block: 'h' part header (offset into Header), 'c' event common, 't' type block.
    static readonly Ref[] References =
    [
        new(MsbTable.Parts, -2, 'h', 0x0C, 4, 1, MsbTable.Models),
        new(MsbTable.Events, -2, 'c', 0x00, 4, 1, MsbTable.Parts),
        new(MsbTable.Events, -2, 'c', 0x04, 4, 1, MsbTable.Regions),
        new(MsbTable.Events, MsbEventType.Treasure, 't', 0x08, 4, 1, MsbTable.Parts),
        new(MsbTable.Events, MsbEventType.Generator, 't', 0x30, 4, 8, MsbTable.Regions),
        new(MsbTable.Events, MsbEventType.Generator, 't', 0x50, 4, 32, MsbTable.Parts),
        new(MsbTable.Events, MsbEventType.ObjectAction, 't', 0x04, 4, 1, MsbTable.Parts),
        new(MsbTable.Events, MsbEventType.Resurrection, 't', 0x00, 4, 1, MsbTable.Regions),
        new(MsbTable.Events, MsbEventType.Wind, 't', 0x04, 4, 1, MsbTable.Regions),
        new(MsbTable.Events, MsbEventType.PatrolRoute, 't', 0x10, 2, 32, MsbTable.Regions),
        new(MsbTable.Events, MsbEventType.Platoon, 't', 0x10, 4, 32, MsbTable.Parts),
        new(MsbTable.Parts, MsbPartType.Object, 't', 0x08, 4, 1, MsbTable.Parts),
        new(MsbTable.Parts, MsbPartType.DummyObject, 't', 0x08, 4, 1, MsbTable.Parts),
        new(MsbTable.Parts, MsbPartType.Enemy, 't', 0x1C, 4, 1, MsbTable.Parts),
        new(MsbTable.Parts, MsbPartType.DummyEnemy, 't', 0x1C, 4, 1, MsbTable.Parts),
        new(MsbTable.Parts, MsbPartType.Enemy, 't', 0x28, 2, 8, MsbTable.Regions),
        new(MsbTable.Parts, MsbPartType.DummyEnemy, 't', 0x28, 2, 8, MsbTable.Regions),
        new(MsbTable.Parts, MsbPartType.ConnectCollision, 't', 0x00, 4, 1, MsbTable.Parts, CollisionSublist: true),
        // Not renumbered (open in section 7.3, no evidence either way): sound +0x00, navmesh bank +0x00,
        // patrol route +0x00. They are carried through unchanged.
    ];

    IEnumerable<(Ref Ref, byte[] Block, int Offset)> Slots() => OwnedSlots().Select(x => (x.Ref, x.Block, x.Offset));

    IEnumerable<(Ref Ref, object Owner, byte[] Block, int Offset)> OwnedSlots()
    {
        foreach (var r in References)
        {
            if (r.From == MsbTable.Parts)
                foreach (var p in parts)
                {
                    if (r.OwnerType != -2 && p.Type != r.OwnerType) continue;
                    byte[]? block = r.Block == 'h' ? p.Header : p.TypeBlock;
                    if (block is null) continue;
                    for (int i = 0; i < r.Count; i++) yield return (r, p, block, r.Offset + i * r.Width);
                }
            else
                foreach (var e in events)
                {
                    if (e.Opaque is not null)
                    {
                        // Only the common-block references apply; they live inside the opaque entry.
                        if (r.OwnerType == -2 && r.Block == 'c')
                            for (int i = 0; i < r.Count; i++) yield return (r, e, e.Opaque, e.CommonAt + r.Offset + i * r.Width);
                        continue;
                    }
                    if (r.OwnerType != -2 && e.Type != r.OwnerType) continue;
                    byte[] block = r.Block == 'c' ? e.Common : e.TypeBlock;
                    for (int i = 0; i < r.Count; i++) yield return (r, e, block, r.Offset + i * r.Width);
                }
        }
    }

    /// <summary>
    /// Every non-empty reference resolved to the entry object it names. Lets callers and tests check
    /// reference identity after edits, not just that indices are in range.
    /// </summary>
    public IEnumerable<(object Owner, string Field, object Target)> ResolveReferences()
    {
        var collisions = parts.Where(p => p.Type == MsbPartType.Collision).ToList();
        foreach (var (r, owner, block, o) in OwnedSlots())
        {
            int v = GetSlot(block, o, r.Width);
            if (v < 0) continue;
            object target = r.CollisionSublist ? collisions[v] : r.To switch
            {
                MsbTable.Models => models[v], MsbTable.Parts => parts[v], MsbTable.Regions => regions[v],
                _ => throw new InvalidOperationException(),
            };
            yield return (owner, $"{r.From}[{r.OwnerType}].{r.Block}+0x{o:X}", target);
        }
    }

    static int GetSlot(byte[] b, int o, int width) => width == 4 ? BlockBytes.I32(b, o) : BlockBytes.I16(b, o);
    static void SetSlot(byte[] b, int o, int width, int v)
    {
        if (width == 4) BlockBytes.I32(b, o, v);
        else BlockBytes.I16(b, o, checked((short)v));
    }

    /// <summary>Apply an old-to-new index map to every reference into <paramref name="table"/>.</summary>
    void Renumber(MsbTable table, bool collisionSublist, Func<int, int> map)
    {
        foreach (var (r, block, o) in Slots().ToList())
        {
            if (r.To != table || r.CollisionSublist != collisionSublist) continue;
            int v = GetSlot(block, o, r.Width);
            if (v >= 0) SetSlot(block, o, r.Width, map(v));
        }
    }

    int CollisionOrdinal(int partIndex)
    {
        int n = 0;
        for (int i = 0; i < partIndex; i++) if (parts[i].Type == MsbPartType.Collision) n++;
        return n;
    }

    /// <summary>Where a new entry of <paramref name="type"/> goes: the end of its type group (section 4.2).</summary>
    static int GroupEnd(IReadOnlyList<int> types, int type)
    {
        if (type < 0) return types.Count;
        int i = 0;
        while (i < types.Count && types[i] >= 0 && types[i] <= type) i++;
        return i;
    }

    // ---------------------------------------------------------------- edits

    /// <summary>Insert at the end of the model's type group. Returns its index.</summary>
    public int AddModel(MsbModel model)
    {
        int at = GroupEnd(models.Select(m => m.Type).ToList(), model.Type);
        models.Insert(at, model);
        Renumber(MsbTable.Models, false, v => v >= at ? v + 1 : v);
        return at;
    }

    public int AddEvent(MsbEvent ev)
    {
        if (ev.Opaque is not null) throw new InvalidOperationException("MSBB: opaque events cannot be added");
        int at = GroupEnd(events.Select(e => e.Opaque is null ? e.Type : -1).ToList(), ev.Type);
        events.Insert(at, ev);
        return at; // nothing in the file refers to an event by index
    }

    /// <summary>Regions have no types; new ones are appended, so no index moves.</summary>
    public int AddRegion(MsbRegion region)
    {
        regions.Add(region);
        return regions.Count - 1;
    }

    /// <summary>
    /// Insert at the end of the part's type group, renumbering every part reference. Returns its index.
    /// Indices inside <paramref name="part"/> are read as indices into the table as it was before this
    /// call, and are renumbered along with everything else.
    /// </summary>
    public int AddPart(MsbPart part)
    {
        int at = GroupEnd(parts.Select(p => p.Type).ToList(), part.Type);
        int collisionAt = part.Type == MsbPartType.Collision ? CollisionOrdinal(at) : -1;
        parts.Insert(at, part);
        Renumber(MsbTable.Parts, false, v => v >= at ? v + 1 : v);
        if (collisionAt >= 0) Renumber(MsbTable.Parts, true, v => v >= collisionAt ? v + 1 : v);
        return at;
    }

    /// <summary>Remove a part. Throws if anything still refers to it.</summary>
    public void RemovePart(int index)
    {
        var part = parts[index];
        int collisionAt = part.Type == MsbPartType.Collision ? CollisionOrdinal(index) : -1;
        foreach (var (r, block, o) in Slots())
        {
            if (r.To != MsbTable.Parts) continue;
            int v = GetSlot(block, o, r.Width);
            if ((!r.CollisionSublist && v == index) || (r.CollisionSublist && collisionAt >= 0 && v == collisionAt))
                throw new InvalidOperationException($"MSBB: part {part.Name} is still referenced");
        }
        parts.RemoveAt(index);
        Renumber(MsbTable.Parts, false, v => v > index ? v - 1 : v);
        if (collisionAt >= 0) Renumber(MsbTable.Parts, true, v => v > collisionAt ? v - 1 : v);
    }

    /// <summary>
    /// Labels: the unique names our existing data (miner TSVs, plans, research) is keyed on. Parts and
    /// regions are labelled across their whole table: the first entry with a name keeps it, the k-th
    /// entry with the same name is "name {k}", and a blank name is " {k}" from k = 1. Events and models
    /// are not labelled (their raw names appear in our data). Labels exist only in memory; Write()
    /// writes raw names. Measured against the committed miner output (all 667,909 enemy rows,
    /// 180,564 region rows and 146,152 treasure rows), not taken from any library.
    /// </summary>
    public static IReadOnlyList<string> Labels(IEnumerable<string> names)
    {
        var seen = new Dictionary<string, int>(StringComparer.Ordinal);
        var labels = new List<string>();
        foreach (var name in names)
        {
            int k = seen.GetValueOrDefault(name) + 1;
            seen[name] = k;
            labels.Add(name.Length == 0 || k > 1 ? $"{name} {{{k}}}" : name);
        }
        return labels;
    }

    public IReadOnlyList<string> PartLabels() => Labels(parts.Select(p => p.Name));
    public IReadOnlyList<string> RegionLabels() => Labels(regions.Select(r => r.Name));

    /// <summary>Index of the entry with this label (labels are unique by construction).</summary>
    public int PartIndexByLabel(string label) => IndexOfLabel(PartLabels(), label, "part");
    public int RegionIndexByLabel(string label) => IndexOfLabel(RegionLabels(), label, "region");

    static int IndexOfLabel(IReadOnlyList<string> labels, string label, string what)
    {
        for (int i = 0; i < labels.Count; i++) if (labels[i] == label) return i;
        throw new KeyNotFoundException($"MSBB: no {what} labelled '{label}'");
    }

    /// <summary>Name of the entry an index names, or null for -1.</summary>
    public string? PartName(int index) => index < 0 ? null : parts[index].Name;
    public string? RegionName(int index) => index < 0 ? null : regions[index].Name;
    public string? ModelName(int index) => index < 0 ? null : models[index].Name;
    public string? ModelNameOf(MsbPart part) => ModelName(part.ModelIndex);

    /// <summary>The kind name our tools print for a part type (matches the old library's class names).</summary>
    public static string PartKind(int type) => type switch
    {
        MsbPartType.MapPiece => "MapPiece", MsbPartType.Object => "Object", MsbPartType.Enemy => "Enemy",
        MsbPartType.Player => "Player", MsbPartType.Collision => "Collision", MsbPartType.Navmesh => "Navmesh",
        MsbPartType.DummyObject => "DummyObject", MsbPartType.DummyEnemy => "DummyEnemy",
        MsbPartType.ConnectCollision => "ConnectCollision", _ => "Other",
    };

    /// <summary>The shape name our tools print.</summary>
    public static string ShapeKind(int shape) => shape switch
    {
        MsbRegion.Point => "Point", MsbRegion.Circle => "Circle", MsbRegion.Sphere => "Sphere",
        MsbRegion.Cylinder => "Cylinder", MsbRegion.Box => "Box", _ => "Unknown",
    };

    /// <summary>The one part with this name; throws on none or on a duplicate (36 of 103 sampled maps have duplicates).</summary>
    public int PartIndex(string name) => Unique(parts.Select(p => p.Name).ToList(), name, "part");
    public int RegionIndex(string name) => Unique(regions.Select(r => r.Name).ToList(), name, "region");
    public int ModelIndex(string name) => Unique(models.Select(m => m.Name).ToList(), name, "model");

    static int Unique(List<string> names, string name, string what)
    {
        int found = -1;
        for (int i = 0; i < names.Count; i++)
            if (names[i] == name)
            {
                if (found >= 0) throw new InvalidDataException($"MSBB: {what} name '{name}' is not unique");
                found = i;
            }
        return found >= 0 ? found : throw new KeyNotFoundException($"MSBB: no {what} named '{name}'");
    }

    // ---------------------------------------------------------------- read

    public static Msbb Read(string path) => ReadFile(File.ReadAllBytes(path));

    public static Msbb ReadFile(byte[] file)
    {
        if (!Dcx.IsDcx(file)) return Read(file);
        var m = Read(Dcx.Decompress(file, out var template));
        m.DcxTemplate = template;
        return m;
    }

    public static Msbb Read(byte[] data)
    {
        var r = new Reader(data, "MSBB");
        if (!data.AsSpan(0, 16).SequenceEqual(FileHeader)) throw new InvalidDataException("MSBB: unexpected file header");
        var msb = new Msbb();
        long table = 0x10;
        for (int t = 0; t < 4; t++)
        {
            if (table == 0) throw new InvalidDataException("MSBB: fewer than four tables");
            if (r.U32(table) != 3) throw new InvalidDataException("MSBB: table version is not 3");
            int count = checked((int)r.U32(table + 4)) - 1;
            string name = r.Utf16((long)r.U64(table + 8)).Text;
            if (name != TableNames[t]) throw new InvalidDataException($"MSBB: table {t} is {name}, expected {TableNames[t]}");
            var offsets = Enumerable.Range(0, count).Select(k => (long)r.U64(table + 16 + 8L * k)).ToList();
            long next = (long)r.U64(table + 16 + 8L * count);
            for (int k = 0; k < count; k++)
            {
                long s = offsets[k];
                long e = k + 1 < count ? offsets[k + 1] : next != 0 ? next : data.Length;
                switch (t)
                {
                    case 0: msb.models.Add(ReadModel(r, s)); break;
                    case 1: msb.events.Add(ReadEvent(r, data, s, e)); break;
                    case 2: msb.regions.Add(ReadRegion(r, s, e)); break;
                    case 3: msb.parts.Add(ReadPart(r, s, e)); break;
                }
            }
            table = next;
        }
        return msb;
    }

    static MsbModel ReadModel(Reader r, long s) =>
        new(r.I32(s + 8), r.Utf16(s + (long)r.U64(s)).Text, r.Utf16(s + (long)r.U64(s + 0x10)).Text);

    static MsbEvent ReadEvent(Reader r, byte[] data, long s, long e)
    {
        int type = r.I32(s + 0x0C);
        string name = r.Utf16(s + (long)r.U64(s)).Text;
        if (type < 0)
            return new MsbEvent(name, r.U32(s + 8), type, new byte[16], []) { Opaque = r.Slice(s, e - s) };
        long common = s + (long)r.U64(s + 0x18), typeBlock = s + (long)r.U64(s + 0x20);
        int size = EventTypeSize(type);
        return new MsbEvent(name, r.U32(s + 8), type, r.Slice(common, 16), r.Slice(typeBlock, size)) { Reserved14 = r.U32(s + 0x14) };
    }

    static MsbRegion ReadRegion(Reader r, long s, long e)
    {
        string name = r.Utf16(s + (long)r.U64(s)).Text;
        if (r.U32(s + 8) != 0) throw new InvalidDataException("MSBB: region with a subtype");
        int shape = r.I32(s + 0x10);
        long shapeAt = (long)r.U64(s + 0x40);
        return new MsbRegion(name, r.Slice(s + 0x10, 0x20), r.Slice(s + (long)r.U64(s + 0x30), 4),
            r.Slice(s + (long)r.U64(s + 0x38), 4),
            shapeAt == 0 ? [] : r.Slice(s + shapeAt, MsbRegion.ShapeSize(shape)),
            r.Slice(s + (long)r.U64(s + 0x48), 4));
    }

    static MsbPart ReadPart(Reader r, long s, long e)
    {
        int type = r.I32(s + 0x14);
        long Block(int field) => (long)r.U64(s + field);
        long ty = Block(0xB8), gp = Block(0xC0), ex = Block(0xC8);
        return new MsbPart(
            r.Utf16(s + Block(0x00)).Text, r.Utf16(s + Block(0x08)).Text, r.Utf16(s + Block(0x20)).Text,
            HeaderWithoutSib(r.Slice(s + 0x10, 0xA0)),
            r.Slice(s + Block(0xB0), 16),
            ty == 0 ? null : r.Slice(s + ty, PartTypeSize(type)),
            gp == 0 ? null : r.Slice(s + gp, 32),
            ex == 0 ? null : r.Slice(s + ex, 80));
    }

    /// <summary>The SIB-path offset sits inside the header range; zero it so it is recomputed on write.</summary>
    static byte[] HeaderWithoutSib(byte[] h)
    {
        Array.Clear(h, 0x10, 8);
        return h;
    }

    static int EventTypeSize(int type) => type switch
    {
        1 or 2 or 6 => 8, 4 or 14 => 80, 5 => 256, 7 => 24, 8 or 9 or 10 or 13 or 15 or 17 => 16, 11 => 32, 16 => 144,
        _ => throw new InvalidDataException($"MSBB: unknown event type {type}"),
    };

    static int PartTypeSize(int type) => type switch
    {
        0 or 8 => 8, 1 or 9 => 32, 2 or 10 => 64, 4 or 11 => 16, 5 => 24,
        _ => throw new InvalidDataException($"MSBB: part type {type} has no known type block"),
    };

    // ---------------------------------------------------------------- write

    static long A8(long x) => (x + 7) / 8 * 8;
    static long A4(long x) => (x + 3) / 4 * 4;

    /// <summary>Uncompressed map. Recomputes every offset, per-type index and instance count.</summary>
    public byte[] Write()
    {
        CheckOrder("model", models.Select(m => m.Type).ToList());
        CheckOrder("event", events.Select(e => e.Opaque is null ? e.Type : -1).ToList());
        CheckOrder("part", parts.Select(p => p.Type).ToList());
        CheckReferences();

        var instances = new int[models.Count];
        foreach (var p in parts) if (p.ModelIndex >= 0) instances[p.ModelIndex]++;

        var tables = new List<List<byte[]>>
        {
            PerType(models, m => m.Type).Select((x, i) => WriteModel(x.Item, x.TypeIndex, instances[i])).ToList(),
            PerType(events, e => e.Type).Select(x => WriteEvent(x.Item, x.TypeIndex)).ToList(),
            regions.Select((x, i) => WriteRegion(x, i)).ToList(),
            PerType(parts, p => p.Type).Select(x => WritePart(x.Item, x.TypeIndex)).ToList(),
        };

        var w = new Writer();
        w.Bytes(FileHeader);
        for (int t = 0; t < 4; t++)
        {
            var blobs = tables[t];
            long start = w.Position;
            long arrayEnd = start + 16 + 8L * blobs.Count + 8;
            byte[] name = System.Text.Encoding.Unicode.GetBytes(TableNames[t] + "\0");
            long cursor = A8(arrayEnd + name.Length);
            w.U32(3);
            w.U32(checked((uint)blobs.Count + 1));
            w.U64((ulong)arrayEnd);
            foreach (var blob in blobs) { w.U64((ulong)cursor); cursor += blob.Length; }
            w.U64(t == 3 ? 0 : (ulong)cursor);
            w.Bytes(name);
            w.PadTo(8);
            foreach (var blob in blobs) w.Bytes(blob);
        }
        return w.ToArray();
    }

    public byte[] WriteDcx() => Dcx.Compress(Write(), DcxTemplate);
    public void Write(string path) => File.WriteAllBytes(path, WriteDcx());

    static IEnumerable<(T Item, int TypeIndex)> PerType<T>(List<T> items, Func<T, int> type)
    {
        var seen = new Dictionary<int, int>();
        foreach (var item in items)
        {
            int t = type(item);
            int n = seen.GetValueOrDefault(t);
            seen[t] = n + 1;
            yield return (item, n);
        }
    }

    static void CheckOrder(string what, List<int> types)
    {
        int real = types.TakeWhile(t => t >= 0).Count();
        bool ascending = types.Take(real).Zip(types.Take(real).Skip(1)).All(p => p.First <= p.Second);
        if (!ascending || types.Skip(real).Any(t => t >= 0))
            throw new InvalidDataException($"MSBB: {what} table must be grouped by ascending type with -1 last (use Add{what[..1].ToUpperInvariant()}{what[1..]})");
    }

    void CheckReferences()
    {
        int collisions = parts.Count(p => p.Type == MsbPartType.Collision);
        foreach (var (r, block, o) in Slots())
        {
            int v = GetSlot(block, o, r.Width);
            int limit = r.CollisionSublist ? collisions : r.To switch
            {
                MsbTable.Models => models.Count, MsbTable.Parts => parts.Count, MsbTable.Regions => regions.Count, _ => 0,
            };
            if (v < -1 || v >= limit)
                throw new InvalidDataException($"MSBB: a {r.From} reference at +0x{o:X} points to {r.To} {v}, past {limit}");
        }
    }

    static byte[] WriteModel(MsbModel m, int typeIndex, int instances)
    {
        var w = new Writer();
        long sib = 0x28 + 2L * (m.Name.Length + 1);
        w.U64(0x28); w.I32(m.Type); w.I32(typeIndex); w.U64((ulong)sib);
        w.I32(instances); w.U32(0); w.U64(0);
        w.Utf16(m.Name); w.Utf16(m.SibPath);
        w.PadTo(8);
        return w.ToArray();
    }

    static byte[] WriteEvent(MsbEvent e, int typeIndex)
    {
        if (e.Opaque is not null) return e.Opaque;
        long nameEnd = 0x28 + 2L * (e.Name.Length + 1);
        long common = A8(nameEnd);
        var w = new Writer();
        w.U64(0x28); w.U32(e.EventId); w.I32(e.Type); w.I32(typeIndex); w.U32(e.Reserved14);
        w.U64((ulong)common); w.U64((ulong)(common + 16));
        w.Utf16(e.Name);
        w.Zeros(common - w.Position);
        if (e.Common.Length != 16 || e.TypeBlock.Length != EventTypeSize(e.Type))
            throw new InvalidDataException($"MSBB: event {e.Name} blocks have the wrong size");
        w.Bytes(e.Common); w.Bytes(e.TypeBlock);
        w.PadTo(8);
        return w.ToArray();
    }

    static byte[] WriteRegion(MsbRegion g, int index)
    {
        long nameEnd = 0x50 + 2L * (g.Name.Length + 1);
        long a = A4(nameEnd), b = a + 4, next = A8(b + 4);
        long shape = g.ShapeData.Length == 0 ? 0 : next;
        long trailing = shape == 0 ? next : shape + g.ShapeData.Length;
        if (g.ShapeData.Length != MsbRegion.ShapeSize(g.Shape))
            throw new InvalidDataException($"MSBB: region {g.Name} shape data does not match its shape");
        var w = new Writer();
        w.U64(0x50); w.U32(0); w.I32(index);
        w.Bytes(g.Header);
        w.U64((ulong)a); w.U64((ulong)b); w.U64((ulong)shape); w.U64((ulong)trailing);
        w.Utf16(g.Name);
        w.Zeros(a - w.Position); w.Bytes(g.BlockA); w.Bytes(g.BlockB);
        w.Zeros(next - w.Position);
        w.Bytes(g.ShapeData);
        w.Bytes(g.Trailing);
        w.PadTo(8);
        return w.ToArray();
    }

    static byte[] WritePart(MsbPart p, int typeIndex)
    {
        long comment = 0xD0;
        long name = comment + 2L * (p.Comment.Length + 1);
        long sib = name + 2L * (p.Name.Length + 1);
        long stringsEnd = sib + 2L * (p.SibPath.Length + 1);
        long entity = Math.Max(0x10C, A8(stringsEnd));
        long cursor = entity + 16;
        long typeAt = 0, gpAt = 0, exAt = 0;
        if (p.TypeBlock is not null)
        {
            if (p.TypeBlock.Length != PartTypeSize(p.Type)) throw new InvalidDataException($"MSBB: part {p.Name} type block size");
            typeAt = p.Type == MsbPartType.MapPiece ? cursor : A8(cursor); // map pieces are not 8-aligned here
            cursor = typeAt + p.TypeBlock.Length;
        }
        if (p.Gparam is not null) { gpAt = A8(cursor); cursor = gpAt + 32; }
        if (p.Extra is not null) { exAt = A8(cursor); cursor = exAt + 80; }

        var header = (byte[])p.Header.Clone();
        if (p.Type >= 0) BlockBytes.I32(header, 0x08, typeIndex); // type -1 parts keep theirs (section 7.4)
        BinaryPrimitives.WriteUInt64LittleEndian(header.AsSpan(0x10), (ulong)sib);

        var w = new Writer();
        w.U64((ulong)comment); w.U64((ulong)name);
        w.Bytes(header);
        w.U64((ulong)entity); w.U64((ulong)typeAt); w.U64((ulong)gpAt); w.U64((ulong)exAt);
        w.Utf16(p.Comment); w.Utf16(p.Name); w.Utf16(p.SibPath);
        w.Zeros(entity - w.Position); w.Bytes(p.Entity);
        if (p.TypeBlock is not null) { w.Zeros(typeAt - w.Position); w.Bytes(p.TypeBlock); }
        if (p.Gparam is not null) { w.Zeros(gpAt - w.Position); w.Bytes(p.Gparam); }
        if (p.Extra is not null) { w.Zeros(exAt - w.Position); w.Bytes(p.Extra); }
        w.PadTo(8);
        return w.ToArray();
    }
}
