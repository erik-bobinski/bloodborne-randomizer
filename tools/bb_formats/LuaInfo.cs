namespace BBFormats;

/// <summary>One registered AI goal (SPEC-cleanroom-fmg-luainfo.md section 3.2).</summary>
public sealed record LuaGoal(int Id, string Name, bool BattleInterrupt, bool LogicInterrupt, string? LogicInterruptName = null);

/// <summary>
/// <c>.luainfo</c>: the goal table of an AI script bundle. Goal order is significant and unsorted in
/// the game (aiCommon starts 2000, 2, 2019); append, never re-sort.
/// </summary>
public sealed class LuaInfo
{
    public List<LuaGoal> Goals { get; } = [];

    public static LuaInfo Read(byte[] data)
    {
        var r = new Reader(data, "LUAINFO");
        if (r.U32(0) != 0x4941554C || r.U32(4) != 1 || r.U32(12) != 0)
            throw new InvalidDataException("LUAINFO: not a version-1 LUAI file");
        int count = checked((int)r.U32(8));
        var info = new LuaInfo();
        for (int k = 0; k < count; k++)
        {
            long g = 0x10 + 24L * k;
            byte battle = r.U8(g + 4), logic = r.U8(g + 5);
            if (battle > 1 || logic > 1 || r.U16(g + 6) != 0)
                throw new InvalidDataException($"LUAINFO: goal {k} has invalid flag bytes");
            ulong logicName = r.U64(g + 0x10);
            info.Goals.Add(new LuaGoal(r.I32(g), r.Utf16((long)r.U64(g + 8)).Text, battle == 1, logic == 1,
                logicName == 0 ? null : r.Utf16((long)logicName).Text));
        }
        return info;
    }

    /// <summary>Goals, then strings in goal order (name, then logic-interrupt name), zero-padded to 16.</summary>
    public byte[] Write()
    {
        long textStart = 0x10 + 24L * Goals.Count;
        var text = new Writer();
        var table = new Writer();
        foreach (var g in Goals)
        {
            long name = textStart + text.Position;
            text.Utf16(g.Name);
            long logic = 0;
            if (g.LogicInterruptName is not null)
            {
                logic = textStart + text.Position;
                text.Utf16(g.LogicInterruptName);
            }
            table.I32(g.Id);
            table.U8(g.BattleInterrupt ? (byte)1 : (byte)0);
            table.U8(g.LogicInterrupt ? (byte)1 : (byte)0);
            table.U16(0);
            table.U64((ulong)name);
            table.U64((ulong)logic);
        }
        var w = new Writer();
        w.Bytes("LUAI"u8);
        w.U32(1);
        w.U32((uint)Goals.Count);
        w.U32(0);
        w.Bytes(table.ToArray());
        w.Bytes(text.ToArray());
        w.PadTo(16);
        return w.ToArray();
    }
}

/// <summary><c>.luagnl</c>: the global-name list of an AI script bundle. Order is significant.</summary>
public sealed class LuaGnl
{
    public List<string> Globals { get; } = [];

    public static LuaGnl Read(byte[] data)
    {
        var r = new Reader(data, "LUAGNL");
        var gnl = new LuaGnl();
        for (long o = 0; ; o += 8)
        {
            ulong at = r.U64(o);
            if (at == 0) break;
            gnl.Globals.Add(r.Utf16((long)at).Text);
        }
        return gnl;
    }

    /// <summary>Offset table, a terminating 0, the names, zero-padded to 16.</summary>
    public byte[] Write()
    {
        long textStart = 8L * (Globals.Count + 1);
        var text = new Writer();
        var w = new Writer();
        foreach (var s in Globals)
        {
            w.U64(checked((ulong)(textStart + text.Position)));
            text.Utf16(s);
        }
        w.U64(0);
        w.Bytes(text.ToArray());
        w.PadTo(16);
        return w.ToArray();
    }
}
