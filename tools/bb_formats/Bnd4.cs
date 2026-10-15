namespace BBFormats;

/// <summary>One file inside a <see cref="Bnd4"/>.</summary>
public sealed class Bnd4File
{
    /// <summary>Entry flags. 0x40 in every entry in the game.</summary>
    public uint Flags { get; set; } = 0x40;
    public int Id { get; set; }
    /// <summary>Full source path, e.g. <c>N:\SPRJ\data\...\ItemLotParam.param</c>.</summary>
    public string Name { get; set; }
    public byte[] Data { get; set; }

    public Bnd4File(int id, string name, byte[] data) { Id = id; Name = name; Data = data; }

    /// <summary>The name after its last path separator.</summary>
    public string LeafName => Name[(Name.LastIndexOfAny(['\\', '/']) + 1)..];
}

/// <summary>
/// BND4 bundle (SPEC-cleanroom-bnd4.md section 3): 0x40 header, 36-byte entries, UTF-16 names, data.
/// Placement is always recomputed on write; header bytes we do not interpret are carried through.
/// </summary>
public sealed class Bnd4
{
    /// <summary>Bytes 0x04..0x0B. <c>00 00 00 00 00 00 01 00</c> in every game bundle.</summary>
    public byte[] Reserved04 { get; set; } = [0, 0, 0, 0, 0, 0, 1, 0];
    /// <summary>8-byte version string at 0x18: <c>07D7R6</c> (all kinds we use) or <c>10G29R1</c>.</summary>
    public string Version { get; set; } = "07D7R6";
    /// <summary>Format byte at 0x31: 0x74, or 0x54 in mtdbnd/shaderbnd.</summary>
    public byte Format { get; set; } = 0x74;
    /// <summary>Which DCX header template the bundle was read from; reused on write.</summary>
    public DcxTemplate DcxTemplate { get; set; } = DcxTemplate.Common;
    public List<Bnd4File> Files { get; } = [];

    public static Bnd4 Read(string path) => ReadFile(File.ReadAllBytes(path));

    /// <summary>Read a bundle that may or may not be DCX-wrapped.</summary>
    public static Bnd4 ReadFile(byte[] file)
    {
        if (!Dcx.IsDcx(file)) return Read(file);
        byte[] body = Dcx.Decompress(file, out var template);
        var bnd = Read(body);
        bnd.DcxTemplate = template;
        return bnd;
    }

    public static Bnd4 Read(byte[] data)
    {
        var r = new Reader(data, "BND4");
        if (data.Length < 0x40 || r.U32(0) != 0x34444E42)
            throw new InvalidDataException("BND4: missing BND4 signature");
        int count = checked((int)r.U32(0x0C));
        if (r.U64(0x10) != 0x40) throw new InvalidDataException("BND4: header size is not 0x40");
        ulong entrySize = r.U64(0x20);
        if (entrySize != 36) throw new InvalidDataException($"BND4: entry size {entrySize}, expected 36");
        if (r.U8(0x30) != 1) throw new InvalidDataException("BND4: names are not UTF-16 (only form in Bloodborne)");
        if (r.U8(0x32) != 0 || !r.AllZero(0x33, 0x40))
            throw new InvalidDataException("BND4: extended header / hash table present (none in Bloodborne)");

        var bnd = new Bnd4
        {
            Reserved04 = r.Slice(0x04, 8),
            Version = Text.FixedAscii(data, 0x18, 8),
            Format = r.U8(0x31),
        };
        for (int k = 0; k < count; k++)
        {
            long e = 0x40 + 36L * k;
            uint flags = r.U32(e);
            if (r.I32(e + 4) != -1) throw new InvalidDataException($"BND4: entry {k} word 2 is not -1");
            ulong stored = r.U64(e + 8), uncompressed = r.U64(e + 0x10);
            if (stored != uncompressed)
                throw new InvalidDataException($"BND4: entry {k} is compressed (never in Bloodborne)");
            uint offset = r.U32(e + 0x18);
            int id = r.I32(e + 0x1C);
            string name = r.Utf16(r.U32(e + 0x20)).Text;
            bnd.Files.Add(new Bnd4File(id, name, r.Slice(offset, (long)stored)) { Flags = flags });
        }
        return bnd;
    }

    /// <summary>Uncompressed bundle bytes. Throws if file ids are not strictly ascending.</summary>
    public byte[] Write()
    {
        for (int k = 1; k < Files.Count; k++)
            if (Files[k].Id <= Files[k - 1].Id)
                throw new InvalidDataException($"BND4: file ids must be strictly ascending ({Files[k - 1].Id} then {Files[k].Id})");

        long namesStart = 0x40 + 36L * Files.Count;
        var names = new Writer();
        var nameOffsets = new long[Files.Count];
        for (int k = 0; k < Files.Count; k++)
        {
            nameOffsets[k] = namesStart + names.Position;
            names.Utf16(Files[k].Name);
        }
        long dataStart = namesStart + names.Position;

        // Non-empty files start on a 16-byte boundary; empty files sit at the cursor unaligned.
        var offsets = new long[Files.Count];
        long cursor = dataStart;
        for (int k = 0; k < Files.Count; k++)
        {
            if (Files[k].Data.Length > 0) cursor = (cursor + 15) / 16 * 16;
            offsets[k] = cursor;
            cursor += Files[k].Data.Length;
        }

        var w = new Writer();
        w.Bytes("BND4"u8);
        if (Reserved04.Length != 8) throw new InvalidDataException("BND4: Reserved04 must be 8 bytes");
        w.Bytes(Reserved04);
        w.U32(checked((uint)Files.Count));
        w.U64(0x40);
        w.FixedAscii(Version, 8, "BND4 version");
        w.U64(36);
        w.U64(checked((ulong)dataStart));
        w.U8(1);
        w.U8(Format);
        w.Zeros(14);
        for (int k = 0; k < Files.Count; k++)
        {
            var f = Files[k];
            w.U32(f.Flags);
            w.I32(-1);
            w.U64((ulong)f.Data.Length);
            w.U64((ulong)f.Data.Length);
            w.U32(checked((uint)offsets[k]));
            w.I32(f.Id);
            w.U32(checked((uint)nameOffsets[k]));
        }
        w.Bytes(names.ToArray());
        for (int k = 0; k < Files.Count; k++)
        {
            w.Zeros(offsets[k] - w.Position);
            w.Bytes(Files[k].Data);
        }
        return w.ToArray();
    }

    /// <summary>DCX-wrapped bundle using the template it was read with.</summary>
    public byte[] WriteDcx() => Dcx.Compress(Write(), DcxTemplate);

    public void Write(string path) => File.WriteAllBytes(path, WriteDcx());

    /// <summary>The single file whose name ends with <paramref name="suffix"/> (case-insensitive), or an error.</summary>
    public Bnd4File SingleBySuffix(string suffix)
    {
        var hits = Files.Where(f => f.Name.EndsWith(suffix, StringComparison.OrdinalIgnoreCase)).ToList();
        return hits.Count == 1 ? hits[0]
            : throw new InvalidDataException($"expected one binder file ending {suffix}, found {hits.Count}");
    }

    /// <summary>The single file whose leaf name matches, or an error naming the problem.</summary>
    public Bnd4File Single(string leafName)
    {
        var hits = Files.Where(f => string.Equals(f.LeafName, leafName, StringComparison.Ordinal)).ToList();
        return hits.Count == 1 ? hits[0]
            : throw new InvalidDataException($"BND4: expected exactly one '{leafName}', found {hits.Count}");
    }
}
