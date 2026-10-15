namespace BBFormats;

/// <summary>What an event does when it finishes (SPEC-cleanroom-emevd.md section 3.3). Stored as one byte.</summary>
public enum EmevdRest : byte { Default = 0, Restart = 1, End = 2 }

public sealed class EmevdInstruction
{
    public int Bank { get; set; }
    public int Id { get; set; }
    /// <summary>Raw argument bytes. Length must be a multiple of 4.</summary>
    public byte[] Args { get; set; }

    public EmevdInstruction(int bank, int id, byte[]? args = null) { Bank = bank; Id = id; Args = args ?? []; }
}

/// <summary>Copies bytes from the event's call arguments into one of its instructions' arguments.</summary>
public sealed record EmevdParameter(long InstructionIndex, long TargetStartByte, long SourceStartByte, int ByteCount, int Reserved = 0);

public sealed class EmevdEvent
{
    public long Id { get; set; }
    public EmevdRest Rest { get; set; }
    public List<EmevdInstruction> Instructions { get; } = [];
    public List<EmevdParameter> Parameters { get; } = [];

    /// <summary>
    /// The parameter offset a parameterless event was read with. Vanilla stores the "none" marker
    /// everywhere except one Chalice event that stores 0; keeping it makes round trips exact.
    /// </summary>
    public ulong? ParameterlessOffset { get; set; }

    public EmevdEvent(long id, EmevdRest rest = EmevdRest.Default) { Id = id; Rest = rest; }
}

/// <summary>
/// EMEVD event script container (SPEC-cleanroom-emevd.md). Argument meaning is out of scope:
/// instructions carry raw argument bytes.
/// </summary>
public sealed class Emevd
{
    /// <summary>"No parameters" / "no arguments" marker: FF FF FF FF 00 00 00 00.</summary>
    const ulong None32 = 0xFFFFFFFF;
    /// <summary>Instruction offset of an event with no instructions (vanilla has none).</summary>
    const ulong NoInstructions = ulong.MaxValue;

    /// <summary>Bytes 0x04..0x07: <c>00 FF 00 00</c> in every game file.</summary>
    public byte[] Flags { get; set; } = [0, 0xFF, 0, 0];
    public uint Version { get; set; } = 0xCC;
    public List<EmevdEvent> Events { get; } = [];
    /// <summary>Byte offsets into <see cref="Strings"/>.</summary>
    public List<ulong> LinkedFileOffsets { get; } = [];
    /// <summary>Opaque UTF-16 string blob (labels and linked paths). Copy through unchanged.</summary>
    public byte[] Strings { get; set; } = [];
    /// <summary>DCX template the file was read with, when it was DCX-wrapped.</summary>
    public DcxTemplate? DcxTemplate { get; set; }

    public static Emevd ReadFile(byte[] file)
    {
        if (!Dcx.IsDcx(file)) return Read(file);
        var e = Read(Dcx.Decompress(file, out var template));
        e.DcxTemplate = template;
        return e;
    }

    public static Emevd Read(string path) => ReadFile(File.ReadAllBytes(path));

    public static Emevd Read(byte[] data)
    {
        var r = new Reader(data, "EMEVD");
        if (r.U32(0) != 0x00445645) throw new InvalidDataException("EMEVD: missing EVD signature");
        var e = new Emevd { Flags = r.Slice(4, 4), Version = r.U32(8) };
        if (r.U32(12) != data.Length) throw new InvalidDataException("EMEVD: size field disagrees with length");
        (ulong Count, ulong Offset) Section(int k) => (r.U64(0x10 + 16 * k), r.U64(0x18 + 16 * k));
        var events = Section(0); var instrs = Section(1); var unusedA = Section(2); var unusedB = Section(3);
        var parms = Section(4); var links = Section(5); var args = Section(6); var strings = Section(7);
        if (unusedA.Count != 0 || unusedB.Count != 0)
            throw new InvalidDataException("EMEVD: layer tables are not empty (never in Bloodborne)");

        for (ulong k = 0; k < events.Count; k++)
        {
            long at = (long)(events.Offset + 48 * k);
            ulong ic = r.U64(at + 8), io = r.U64(at + 0x10), pc = r.U64(at + 0x18), po = r.U64(at + 0x20);
            byte rest = r.U8(at + 0x28);
            if (rest > 2 || !r.AllZero(at + 0x29, at + 0x30))
                throw new InvalidDataException($"EMEVD: event {k} has invalid rest behaviour bytes");
            var ev = new EmevdEvent(r.I64(at), (EmevdRest)rest);
            for (ulong i = 0; i < ic; i++)
            {
                long ins = (long)(instrs.Offset + io + 32 * i);
                ulong len = r.U64(ins + 8), off = r.U64(ins + 0x10);
                if (r.I32(ins + 0x18) != -1 || r.U32(ins + 0x1C) != 0)
                    throw new InvalidDataException($"EMEVD: event {k} instruction {i} has a layer (never in Bloodborne)");
                ev.Instructions.Add(new EmevdInstruction(r.I32(ins), r.I32(ins + 4),
                    len == 0 ? [] : r.Slice((long)(args.Offset + off), (long)len)));
            }
            if (pc == 0) ev.ParameterlessOffset = po;
            for (ulong p = 0; p < pc; p++)
            {
                long pa = (long)(parms.Offset + po + 32 * p);
                ev.Parameters.Add(new EmevdParameter(r.I64(pa), r.I64(pa + 8), r.I64(pa + 0x10), r.I32(pa + 0x18), r.I32(pa + 0x1C)));
            }
            e.Events.Add(ev);
        }
        for (ulong k = 0; k < links.Count; k++) e.LinkedFileOffsets.Add(r.U64((long)(links.Offset + 8 * k)));
        e.Strings = r.Slice((long)strings.Offset, (long)strings.Count);
        return e;
    }

    public byte[] Write()
    {
        var ev = new Writer(); var ins = new Writer(); var args = new Writer(); var par = new Writer();
        ulong ni = 0, np = 0;
        foreach (var e in Events)
        {
            ulong io = e.Instructions.Count == 0 ? NoInstructions : 32 * ni;
            ulong po = e.Parameters.Count > 0 ? 32 * np : e.ParameterlessOffset ?? None32;
            ev.I64(e.Id); ev.U64((ulong)e.Instructions.Count); ev.U64(io);
            ev.U64((ulong)e.Parameters.Count); ev.U64(po);
            ev.U8((byte)e.Rest); ev.Zeros(7);
            foreach (var i in e.Instructions)
            {
                if (i.Args.Length % 4 != 0)
                    throw new InvalidDataException($"EMEVD: event {e.Id} instruction {i.Bank}[{i.Id}] args are not a multiple of 4 bytes");
                ins.I32(i.Bank); ins.I32(i.Id); ins.U64((ulong)i.Args.Length);
                ins.U64(i.Args.Length == 0 ? None32 : (ulong)args.Position);
                ins.I32(-1); ins.U32(0);
                args.Bytes(i.Args);
            }
            foreach (var p in e.Parameters)
            {
                if (p.InstructionIndex < 0 || p.InstructionIndex >= e.Instructions.Count)
                    throw new InvalidDataException($"EMEVD: event {e.Id} parameter names instruction {p.InstructionIndex}");
                par.I64(p.InstructionIndex); par.I64(p.TargetStartByte); par.I64(p.SourceStartByte);
                par.I32(p.ByteCount); par.I32(p.Reserved);
            }
            ni += (ulong)e.Instructions.Count; np += (ulong)e.Parameters.Count;
        }
        args.PadTo(16);

        long insOff = 0x90 + ev.Position, argOff = insOff + ins.Position, parOff = argOff + args.Position;
        long linkOff = parOff + par.Position, strOff = linkOff + 8L * LinkedFileOffsets.Count;
        long end = strOff + Strings.Length;
        var w = new Writer();
        w.Bytes("EVD\0"u8);
        w.Bytes(Flags);
        w.U32(Version);
        w.U32(checked((uint)end));
        void Pair(ulong count, long offset) { w.U64(count); w.U64((ulong)offset); }
        Pair((ulong)Events.Count, 0x90); Pair(ni, insOff); Pair(0, argOff); Pair(0, argOff);
        Pair(np, parOff); Pair((ulong)LinkedFileOffsets.Count, linkOff); Pair((ulong)args.Position, argOff);
        Pair((ulong)Strings.Length, strOff);
        w.Bytes(ev.ToArray()); w.Bytes(ins.ToArray()); w.Bytes(args.ToArray()); w.Bytes(par.ToArray());
        foreach (var l in LinkedFileOffsets) w.U64(l);
        w.Bytes(Strings);
        return w.ToArray();
    }

    /// <summary>Write, DCX-wrapped with the template the file was read with (Common for new files).</summary>
    public byte[] WriteDcx() => Dcx.Compress(Write(), DcxTemplate ?? BBFormats.DcxTemplate.Common);

    /// <summary>
    /// Write to <paramref name="path"/> in the container the file came in: DCX with its template if it was
    /// read from DCX, otherwise uncompressed (our synthetic fixtures are uncompressed EVD).
    /// </summary>
    public void Write(string path) => File.WriteAllBytes(path, DcxTemplate is null ? Write() : WriteDcx());
}
