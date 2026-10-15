namespace BBFormats;

/// <summary>
/// FMG message table, version 2 (SPEC-cleanroom-fmg-luainfo.md section 2).
/// An id maps to text, or to <c>null</c> for "present with null text", which is not the same as absent.
/// </summary>
public sealed class Fmg
{
    /// <summary>All entries, ascending by id. A null value is a present entry with null text.</summary>
    public SortedDictionary<int, string?> Entries { get; } = [];

    /// <summary>Text for <paramref name="id"/>; null if the entry is absent or has null text.</summary>
    public string? this[int id]
    {
        get => Entries.TryGetValue(id, out var s) ? s : null;
        set => Entries[id] = value;
    }

    public static Fmg Read(byte[] data)
    {
        var r = new Reader(data, "FMG");
        if (r.U8(0) != 0 || r.U8(1) != 0 || r.U8(2) != 2 || r.U8(3) != 0)
            throw new InvalidDataException("FMG: not a little-endian version-2 FMG");
        if (r.U32(8) != 1) throw new InvalidDataException("FMG: text is not UTF-16");
        int groups = checked((int)r.U32(0x0C));
        int count = checked((int)r.U32(0x10));
        long offsets = (long)r.U64(0x18);
        if (offsets != 0x28 + 16L * groups) throw new InvalidDataException("FMG: string-offset table is not after the groups");

        var fmg = new Fmg();
        int seen = 0;
        for (int g = 0; g < groups; g++)
        {
            long at = 0x28 + 16L * g;
            int firstIndex = r.I32(at), first = r.I32(at + 4), last = r.I32(at + 8);
            if (firstIndex != seen || last < first) throw new InvalidDataException($"FMG: group {g} is malformed");
            for (int id = first; id <= last; id++, seen++)
            {
                ulong o = r.U64(offsets + 8L * (id - first + firstIndex));
                fmg.Entries[id] = o == 0 ? null : r.Utf16((long)o).Text;
            }
        }
        if (seen != count) throw new InvalidDataException($"FMG: groups cover {seen} entries, header says {count}");
        return fmg;
    }

    /// <summary>
    /// Canonical FMG, ending exactly after the last string with no padding. That is what our old
    /// writer produced (A/B-tested against its toast output); vanilla tails vary and the game loads both.
    /// </summary>
    public byte[] Write()
    {
        var ids = Entries.Keys.ToList();
        var groups = new List<(int FirstIndex, int First, int Last)>();
        for (int k = 0; k < ids.Count; k++)
        {
            if (groups.Count > 0 && ids[k] == groups[^1].Last + 1) groups[^1] = groups[^1] with { Last = ids[k] };
            else groups.Add((k, ids[k], ids[k]));
        }

        long offsets = 0x28 + 16L * groups.Count;
        long textStart = offsets + 8L * ids.Count;
        var text = new Writer();
        var table = new Writer();
        foreach (var s in Entries.Values)
        {
            if (s is null) { table.U64(0); continue; }
            table.U64(checked((ulong)(textStart + text.Position)));
            text.Utf16(s);
        }

        var body = new Writer();
        foreach (var g in groups) { body.I32(g.FirstIndex); body.I32(g.First); body.I32(g.Last); body.I32(0); }
        body.Bytes(table.ToArray());
        body.Bytes(text.ToArray());
        long size = 0x28 + body.Position;

        var w = new Writer();
        w.Bytes([0, 0, 2, 0]);
        w.U32(checked((uint)size));
        w.Bytes([1, 0, 0, 0]);
        w.U32((uint)groups.Count);
        w.U32((uint)ids.Count);
        w.U32(0xFF);
        w.U64((ulong)offsets);
        w.U64(0);
        w.Bytes(body.ToArray());
        return w.ToArray();
    }
}
