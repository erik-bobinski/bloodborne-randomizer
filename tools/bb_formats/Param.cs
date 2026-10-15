using System.Buffers.Binary;
using System.Text;
using System.Text.RegularExpressions;

namespace BBFormats;

/// <summary>One field descriptor of a <see cref="Paramdef"/> (SPEC-cleanroom-param.md section 3.2).</summary>
public sealed class ParamdefField
{
    public string DisplayName { get; set; } = "";
    /// <summary>Storage type: s8 u8 s16 u16 s32 u32 f32 dummy8 fixstr fixstrW.</summary>
    public string StorageType { get; set; } = "s32";
    public string DisplayFormat { get; set; } = "%d";
    public float Default { get; set; }
    public float Minimum { get; set; }
    public float Maximum { get; set; }
    public float Step { get; set; } = 1;
    public int EditFlags { get; set; }
    /// <summary>Field size in bytes, or the storage unit size for a bitfield.</summary>
    public int ByteCount { get; set; } = 4;
    public string? Description { get; set; }
    /// <summary>Storage type, or an enum name such as ON_OFF.</summary>
    public string TypeName { get; set; } = "s32";
    /// <summary>Field name used everywhere else, e.g. <c>lotItemId01</c>, <c>disableGuard:1</c>, <c>pad[3]</c>.</summary>
    public string InternalName { get; set; } = "";
    public int SortId { get; set; }

    /// <summary>A plain scalar field: s8 u8 s16 u16 s32 u32 f32.</summary>
    public static ParamdefField Scalar(string storageType, string name) => new()
    {
        DisplayName = name, StorageType = storageType, TypeName = storageType, InternalName = name,
        DisplayFormat = storageType == "f32" ? "%f" : "%d", Maximum = 1_000_000_000,
        ByteCount = storageType switch
        {
            "s8" or "u8" => 1, "s16" or "u16" => 2, "s32" or "u32" or "f32" => 4,
            _ => throw new ArgumentException($"not a scalar storage type: {storageType}"),
        },
    };
}

/// <summary>PARAMDEF: field layout for one param type (SPEC-cleanroom-param.md section 3).</summary>
public sealed class Paramdef
{
    public ushort DataVersion { get; set; }
    public string ParamType { get; set; } = "";
    /// <summary>True: display names and descriptions are UTF-16 (102 game defs). False: Shift-JIS (24).</summary>
    public bool UnicodeText { get; set; } = true;
    public List<ParamdefField> Fields { get; } = [];

    public static Paramdef Read(byte[] data)
    {
        var r = new Reader(data, "PARAMDEF");
        if (r.U32(0) != data.Length) throw new InvalidDataException("PARAMDEF: size field disagrees with length");
        if (r.U16(4) != 0xFF || r.U16(0x0A) != 0xD0 || r.U8(0x2C) != 0 || r.U8(0x2E) != 0xC9 || r.U8(0x2F) != 0 || r.U64(0x30) != 0x38)
            throw new InvalidDataException("PARAMDEF: not the Bloodborne format-201 layout");
        var def = new Paramdef
        {
            DataVersion = r.U16(6),
            ParamType = Text.FixedAscii(data, 0x0C, 32),
            UnicodeText = r.U8(0x2D) == 1,
        };
        int count = r.U16(8);
        for (int k = 0; k < count; k++)
        {
            long o = 0x38 + 0xD0L * k;
            ulong desc = r.U64(o + 0x68);
            def.Fields.Add(new ParamdefField
            {
                DisplayName = def.UnicodeText
                    ? Encoding.Unicode.GetString(data, (int)o, 64).Split('\0')[0]
                    : Text.ShiftJis.GetString(data, (int)o, 64).Split('\0')[0],
                StorageType = Text.FixedAscii(data, (int)o + 0x40, 8),
                DisplayFormat = Text.FixedAscii(data, (int)o + 0x48, 8),
                Default = BitConverter.Int32BitsToSingle(r.I32(o + 0x50)),
                Minimum = BitConverter.Int32BitsToSingle(r.I32(o + 0x54)),
                Maximum = BitConverter.Int32BitsToSingle(r.I32(o + 0x58)),
                Step = BitConverter.Int32BitsToSingle(r.I32(o + 0x5C)),
                EditFlags = r.I32(o + 0x60),
                ByteCount = r.I32(o + 0x64),
                Description = desc == 0 ? null : (def.UnicodeText ? r.Utf16((long)desc).Text : r.ShiftJis((long)desc).Text),
                TypeName = Text.FixedAscii(data, (int)o + 0x70, 32),
                InternalName = Text.FixedAscii(data, (int)o + 0x90, 32),
                SortId = r.I32(o + 0xB0),
            });
        }
        return def;
    }

    /// <summary>
    /// The one paramdef in <paramref name="defs"/> matching <paramref name="param"/> by type string, data
    /// version and row size (SPEC-cleanroom-param.md section 5). Throws on none or several.
    /// </summary>
    public static Paramdef FindFor(Bnd4 defs, Param param)
    {
        var candidates = defs.Files
            .Where(f => f.Name.EndsWith(".paramdef", StringComparison.OrdinalIgnoreCase))
            .Select(f => Read(f.Data))
            .Where(d => d.ParamType == param.ParamType && d.DataVersion == param.DataVersion
                && (param.Rows.Count == 0 || new ParamLayout(d).RowSize == param.RowSize))
            .ToList();
        return candidates.Count == 1 ? candidates[0]
            : throw new InvalidDataException($"expected one matching PARAMDEF for {param.ParamType}, found {candidates.Count}");
    }

    /// <summary>Header, field table, descriptions in field order, zero pad to a multiple of 4.</summary>
    public byte[] Write()
    {
        long descStart = 0x38 + 0xD0L * Fields.Count;
        var desc = new Writer();
        var fields = new Writer();
        foreach (var f in Fields)
        {
            byte[] display = (UnicodeText ? Encoding.Unicode : Text.ShiftJis).GetBytes(f.DisplayName);
            if (display.Length > 64) throw new InvalidDataException($"PARAMDEF: display name of {f.InternalName} exceeds 64 bytes");
            fields.Bytes(display); fields.Zeros(64 - display.Length);
            fields.FixedAscii(f.StorageType, 8, "storage type");
            fields.FixedAscii(f.DisplayFormat, 8, "display format");
            fields.I32(BitConverter.SingleToInt32Bits(f.Default));
            fields.I32(BitConverter.SingleToInt32Bits(f.Minimum));
            fields.I32(BitConverter.SingleToInt32Bits(f.Maximum));
            fields.I32(BitConverter.SingleToInt32Bits(f.Step));
            fields.I32(f.EditFlags);
            fields.I32(f.ByteCount);
            if (f.Description is null) fields.U64(0);
            else
            {
                fields.U64(checked((ulong)(descStart + desc.Position)));
                if (UnicodeText) desc.Utf16(f.Description); else desc.ShiftJis(f.Description);
            }
            fields.FixedAscii(f.TypeName, 32, "type name");
            fields.FixedAscii(f.InternalName, 32, "internal name");
            fields.I32(f.SortId);
            fields.Zeros(28);
        }
        long end = descStart + desc.Position;
        long size = (end + 3) / 4 * 4;
        var w = new Writer();
        w.U32(checked((uint)size));
        w.U16(0xFF);
        w.U16(DataVersion);
        w.U16(checked((ushort)Fields.Count));
        w.U16(0xD0);
        w.FixedAscii(ParamType, 32, "param type");
        w.U8(0); w.U8(UnicodeText ? (byte)1 : (byte)0); w.U8(0xC9); w.U8(0);
        w.U64(0x38);
        w.Bytes(fields.ToArray());
        w.Bytes(desc.ToArray());
        w.Zeros(size - end);
        return w.ToArray();
    }
}

/// <summary>Where one field lives in a row. <see cref="BitOffset"/> is null for non-bitfields.</summary>
public sealed record ParamCell(string Name, string StorageType, int Offset, int Size, int? BitOffset, int? Bits);

/// <summary>
/// Row layout computed from a paramdef (SPEC-cleanroom-param.md section 4): fields in order, no implicit
/// alignment, bitfields packed least-significant bit first into units of their declared size.
/// </summary>
public sealed class ParamLayout
{
    static readonly Regex Bitfield = new(@"^\s*(.*?)\s*:\s*(\d+)\s*$", RegexOptions.CultureInvariant);
    static readonly Regex ArraySuffix = new(@"\[\d+\]$", RegexOptions.CultureInvariant);

    /// <summary>Field name as our tools and exports use it: <c>pad[3]</c> becomes <c>pad</c>.</summary>
    static string BareName(string internalName) => ArraySuffix.Replace(internalName.Trim(), "");

    public IReadOnlyList<ParamCell> Cells { get; }
    public int RowSize { get; }
    readonly Dictionary<string, ParamCell?> byName = new(StringComparer.Ordinal);

    public ParamLayout(Paramdef def)
    {
        var cells = new List<ParamCell>();
        int cursor = 0;
        (int Start, int Size, int Used)? unit = null;
        foreach (var f in def.Fields)
        {
            var m = Bitfield.Match(f.InternalName);
            if (m.Success)
            {
                int bits = int.Parse(m.Groups[2].Value);
                if (unit is { } u && u.Size == f.ByteCount && u.Used + bits <= 8 * u.Size)
                {
                    cells.Add(new ParamCell(m.Groups[1].Value, f.StorageType, u.Start, u.Size, u.Used, bits));
                    unit = (u.Start, u.Size, u.Used + bits);
                }
                else
                {
                    cells.Add(new ParamCell(m.Groups[1].Value, f.StorageType, cursor, f.ByteCount, 0, bits));
                    unit = (cursor, f.ByteCount, bits);
                    cursor += f.ByteCount;
                }
            }
            else
            {
                unit = null;
                cells.Add(new ParamCell(BareName(f.InternalName), f.StorageType, cursor, f.ByteCount, null, null));
                cursor += f.ByteCount;
            }
        }
        Cells = cells;
        RowSize = cursor;
        // A name used twice (padding fields often are) resolves to null and refuses lookup.
        foreach (var c in cells) byName[c.Name] = byName.ContainsKey(c.Name) ? null : c;
    }

    public ParamCell Cell(string name) =>
        byName.TryGetValue(name, out var c)
            ? c ?? throw new InvalidDataException($"PARAM: field '{name}' is ambiguous (declared more than once)")
            : throw new KeyNotFoundException($"PARAM: no field named '{name}'");

    public bool HasCell(string name) => byName.TryGetValue(name, out var c) && c is not null;

    /// <summary>Typed value: sbyte, byte, short, ushort, int, uint, float; uint for bitfields; byte[] otherwise.</summary>
    public object Get(ParamRow row, string name) => Get(row, Cell(name));

    public object Get(ParamRow row, ParamCell c)
    {
        var s = row.Data.AsSpan(c.Offset, c.Size);
        if (c.BitOffset is int bit)
        {
            ulong raw = 0;
            for (int i = c.Size - 1; i >= 0; i--) raw = (raw << 8) | s[i];
            return (uint)((raw >> bit) & ((1UL << c.Bits!.Value) - 1));
        }
        return c.StorageType switch
        {
            "s8" => (sbyte)s[0],
            "u8" => s[0],
            "s16" => BinaryPrimitives.ReadInt16LittleEndian(s),
            "u16" => BinaryPrimitives.ReadUInt16LittleEndian(s),
            "s32" => BinaryPrimitives.ReadInt32LittleEndian(s),
            "u32" => BinaryPrimitives.ReadUInt32LittleEndian(s),
            "f32" => BinaryPrimitives.ReadSingleLittleEndian(s),
            _ => s.ToArray(),
        };
    }

    /// <summary>Set a value; integers are range-checked against the field's storage or bit width.</summary>
    public void Set(ParamRow row, string name, object value) => Set(row, Cell(name), value);

    public void Set(ParamRow row, ParamCell c, object value)
    {
        var s = row.Data.AsSpan(c.Offset, c.Size);
        if (c.BitOffset is int bit)
        {
            ulong v = Convert.ToUInt64(value);
            ulong mask = (1UL << c.Bits!.Value) - 1;
            if (v > mask) throw new ArgumentOutOfRangeException(nameof(value), $"{c.Name} holds {c.Bits} bits");
            ulong raw = 0;
            for (int i = c.Size - 1; i >= 0; i--) raw = (raw << 8) | s[i];
            raw = (raw & ~(mask << bit)) | (v << bit);
            for (int i = 0; i < c.Size; i++) { s[i] = (byte)raw; raw >>= 8; }
            return;
        }
        switch (c.StorageType)
        {
            case "s8": s[0] = (byte)checked(Convert.ToSByte(value)); break;
            case "u8": s[0] = Convert.ToByte(value); break;
            case "s16": BinaryPrimitives.WriteInt16LittleEndian(s, Convert.ToInt16(value)); break;
            case "u16": BinaryPrimitives.WriteUInt16LittleEndian(s, Convert.ToUInt16(value)); break;
            case "s32": BinaryPrimitives.WriteInt32LittleEndian(s, Convert.ToInt32(value)); break;
            case "u32": BinaryPrimitives.WriteUInt32LittleEndian(s, Convert.ToUInt32(value)); break;
            case "f32": BinaryPrimitives.WriteSingleLittleEndian(s, Convert.ToSingle(value)); break;
            default:
                var bytes = (byte[])value;
                if (bytes.Length != c.Size) throw new ArgumentException($"{c.Name} is {c.Size} bytes");
                bytes.CopyTo(s);
                break;
        }
    }
}

/// <summary>One param row. <see cref="Name"/> null means "no name" (offset 0), which is not the same as "".</summary>
public sealed class ParamRow
{
    public int Id { get; set; }
    public string? Name { get; set; }
    public byte[] Data { get; set; }
    /// <summary>The layout this row was bound to by <see cref="Param.Bind"/>; null until then.</summary>
    public ParamLayout? Layout { get; internal set; }

    public ParamRow(int id, string? name, byte[] data) { Id = id; Name = name; Data = data; }

    /// <summary>A copy of this row's bytes under a new id and name, keeping its binding.</summary>
    public ParamRow Clone(int id, string? name) => new(id, name, (byte[])Data.Clone()) { Layout = Layout };

    ParamLayout Bound => Layout ?? throw new InvalidOperationException($"PARAM row {Id} is not bound to a paramdef");

    /// <summary>A field's value by name (see <see cref="ParamLayout.Get(ParamRow, string)"/> for types).</summary>
    public object this[string field]
    {
        get => Bound.Get(this, field);
        set => Bound.Set(this, field, value);
    }

    public bool Has(string field) => Bound.HasCell(field);

    /// <summary>Every field with its value, in paramdef order.</summary>
    public IEnumerable<(string Name, object Value)> Values() => Bound.Cells.Select(c => (c.Name, Bound.Get(this, c)));
}

/// <summary>
/// PARAM table (SPEC-cleanroom-param.md section 2). Row order and duplicate ids are preserved exactly:
/// vanilla ids are unsorted in 34 params and duplicated in 12.
/// </summary>
public sealed class Param
{
    /// <summary>Header u16 at 0x06 (0, 1 or 2); meaning unknown, preserved.</summary>
    public ushort Header06 { get; set; }
    /// <summary>Must equal the matching paramdef's data version.</summary>
    public ushort DataVersion { get; set; }
    public string ParamType { get; set; } = "";
    /// <summary>True: row names are UTF-16 (flag byte 0x07). False: Shift-JIS (0x06).</summary>
    public bool UnicodeNames { get; set; } = true;
    public int RowSize { get; set; }
    public List<ParamRow> Rows { get; } = [];

    public static Param Read(byte[] data)
    {
        var r = new Reader(data, "PARAM");
        if (r.U16(4) != 0 || r.U8(0x2C) != 0 || r.U8(0x2D) != 4 || r.U8(0x2F) != 0 || r.U64(0x38) != 0)
            throw new InvalidDataException("PARAM: not the Bloodborne 64-bit layout");
        byte flags = r.U8(0x2E);
        if (flags is not (6 or 7)) throw new InvalidDataException($"PARAM: unknown format byte 0x{flags:X2}");
        int count = r.U16(0x0A);
        long dataOff = (long)r.U64(0x30), namesOff = r.U32(0);
        if (dataOff != 0x40 + 24L * count) throw new InvalidDataException("PARAM: row data does not follow the row table");
        var p = new Param
        {
            Header06 = r.U16(6),
            DataVersion = r.U16(8),
            ParamType = Text.FixedAscii(data, 0x0C, 32),
            UnicodeNames = (flags & 1) == 1,
        };
        p.RowSize = count == 0 ? 0 : count == 1 ? (int)(namesOff - dataOff) : (int)(r.U64(0x40 + 24 + 8) - r.U64(0x40 + 8));
        for (int k = 0; k < count; k++)
        {
            long at = 0x40 + 24L * k;
            long rowData = (long)r.U64(at + 8);
            ulong name = r.U64(at + 0x10);
            string? text = name == 0 ? null : p.UnicodeNames ? r.Utf16((long)name).Text : r.ShiftJis((long)name).Text;
            p.Rows.Add(new ParamRow(r.I32(at), text, r.Slice(rowData, p.RowSize)));
        }
        return p;
    }

    /// <summary>
    /// Canonical layout: header, row table, row data, names; no trailing pad. Callers that did not change
    /// a param should copy its original bytes instead (that is what keeps untouched files identical).
    /// </summary>
    public byte[] Write()
    {
        foreach (var row in Rows)
            if (row.Data.Length != RowSize)
                throw new InvalidDataException($"PARAM {ParamType}: row {row.Id} is {row.Data.Length} bytes, expected {RowSize}");
        long dataOff = 0x40 + 24L * Rows.Count;
        long namesOff = dataOff + (long)RowSize * Rows.Count;
        var names = new Writer();
        var table = new Writer();
        for (int k = 0; k < Rows.Count; k++)
        {
            var row = Rows[k];
            long nameAt = 0;
            if (row.Name is not null)
            {
                nameAt = namesOff + names.Position;
                if (UnicodeNames) names.Utf16(row.Name); else names.ShiftJis(row.Name);
            }
            table.I32(row.Id); table.U32(0); table.U64((ulong)(dataOff + (long)RowSize * k)); table.U64((ulong)nameAt);
        }
        var w = new Writer();
        w.U32(checked((uint)namesOff));
        w.U16(0);
        w.U16(Header06);
        w.U16(DataVersion);
        w.U16(checked((ushort)Rows.Count));
        w.FixedAscii(ParamType, 32, "param type");
        w.U8(0); w.U8(4); w.U8(UnicodeNames ? (byte)7 : (byte)6); w.U8(0);
        w.U64((ulong)dataOff);
        w.U64(0);
        w.Bytes(table.ToArray());
        foreach (var row in Rows) w.Bytes(row.Data);
        w.Bytes(names.ToArray());
        return w.ToArray();
    }

    /// <summary>The one row with this id; throws on none or on a duplicate id (never picks one silently).</summary>
    public ParamRow Row(int id)
    {
        ParamRow? found = null;
        foreach (var row in Rows)
            if (row.Id == id)
            {
                if (found is not null) throw new InvalidDataException($"PARAM {ParamType}: id {id} appears more than once");
                found = row;
            }
        return found ?? throw new KeyNotFoundException($"PARAM {ParamType}: no row {id}");
    }

    /// <summary>Like <see cref="Row"/> but null when absent. Still throws on a duplicate.</summary>
    public ParamRow? RowOrNull(int id)
    {
        try { return Row(id); } catch (KeyNotFoundException) { return null; }
    }

    /// <summary>
    /// Check this param against <paramref name="def"/> and bind every row to it, so rows support
    /// <c>row["field"]</c>. Rows added later should be clones of bound rows or bound with <see cref="BindRow"/>.
    /// </summary>
    public ParamLayout Bind(Paramdef def)
    {
        var layout = Layout(def);
        BoundLayout = layout;
        foreach (var row in Rows) row.Layout = layout;
        return layout;
    }

    /// <summary>The layout set by <see cref="Bind"/>, if any.</summary>
    public ParamLayout? BoundLayout { get; private set; }

    /// <summary>Bind a new row to this param's layout.</summary>
    public ParamRow BindRow(ParamRow row)
    {
        row.Layout = BoundLayout ?? throw new InvalidOperationException($"PARAM {ParamType} is not bound");
        return row;
    }

    /// <summary>Check this param against its definition (type string, data version, row size).</summary>
    public ParamLayout Layout(Paramdef def)
    {
        if (!string.Equals(def.ParamType, ParamType, StringComparison.Ordinal))
            throw new InvalidDataException($"PARAM type {ParamType} does not match paramdef {def.ParamType}");
        if (def.DataVersion != DataVersion)
            throw new InvalidDataException($"PARAM {ParamType}: data version {DataVersion} != paramdef {def.DataVersion}");
        var layout = new ParamLayout(def);
        if (Rows.Count > 0 && layout.RowSize != RowSize)
            throw new InvalidDataException($"PARAM {ParamType}: paramdef row size {layout.RowSize} != file row size {RowSize}");
        return layout;
    }
}

/// <summary>
/// A param opened against its paramdef, with cells addressed by field name. The usual way our tools
/// read and edit params.
/// </summary>
public sealed class ParamTable
{
    public Param Param { get; }
    public ParamLayout Layout { get; }
    public Bnd4File? File { get; }

    public ParamTable(Param param, Paramdef def, Bnd4File? file = null)
    {
        Param = param;
        Layout = param.Layout(def);
        File = file;
    }

    /// <summary>Open the single param in <paramref name="game"/> whose name ends with <paramref name="suffix"/>.</summary>
    public static ParamTable Open(Bnd4 game, Bnd4 defs, string suffix)
    {
        var file = game.SingleBySuffix(suffix);
        var param = Param.Read(file.Data);
        return new ParamTable(param, Paramdef.FindFor(defs, param), file);
    }

    public List<ParamRow> Rows => Param.Rows;
    public ParamRow Row(int id) => Param.Row(id);
    public ParamRow? RowOrNull(int id) => Param.RowOrNull(id);
    public bool Has(string field) => Layout.HasCell(field);

    public object this[ParamRow row, string field]
    {
        get => Layout.Get(row, field);
        set => Layout.Set(row, field, value);
    }

    public int Int(ParamRow row, string field) => Convert.ToInt32(Layout.Get(row, field));

    /// <summary>Re-encode the param into its bundle file (only call after an edit).</summary>
    public void Save()
    {
        if (File is null) throw new InvalidOperationException("ParamTable was not opened from a bundle file");
        File.Data = Param.Write();
    }
}
