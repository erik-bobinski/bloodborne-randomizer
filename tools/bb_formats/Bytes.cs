using System.Buffers.Binary;
using System.Text;

namespace BBFormats;

/// <summary>Little-endian reads over a byte array, with bounds checks that name the format.</summary>
internal readonly struct Reader
{
    readonly byte[] data;
    readonly string format;

    public Reader(byte[] data, string format) { this.data = data; this.format = format; }

    public int Length => data.Length;

    ReadOnlySpan<byte> At(long offset, int count)
    {
        if (offset < 0 || offset + count > data.Length)
            throw new InvalidDataException($"{format}: read of {count} bytes at 0x{offset:X} is past the end (length 0x{data.Length:X})");
        return data.AsSpan((int)offset, count);
    }

    public byte U8(long o) => At(o, 1)[0];
    public ushort U16(long o) => BinaryPrimitives.ReadUInt16LittleEndian(At(o, 2));
    public short I16(long o) => BinaryPrimitives.ReadInt16LittleEndian(At(o, 2));
    public uint U32(long o) => BinaryPrimitives.ReadUInt32LittleEndian(At(o, 4));
    public int I32(long o) => BinaryPrimitives.ReadInt32LittleEndian(At(o, 4));
    public ulong U64(long o) => BinaryPrimitives.ReadUInt64LittleEndian(At(o, 8));
    public long I64(long o) => BinaryPrimitives.ReadInt64LittleEndian(At(o, 8));
    public uint U32BE(long o) => BinaryPrimitives.ReadUInt32BigEndian(At(o, 4));
    public byte[] Slice(long o, long count) => At(o, checked((int)count)).ToArray();

    /// <summary>NUL-terminated UTF-16LE starting at <paramref name="o"/>. Returns the text and the offset after the terminator.</summary>
    public (string Text, long End) Utf16(long o)
    {
        for (long i = o; i + 1 < data.Length; i += 2)
            if (data[i] == 0 && data[i + 1] == 0)
                return (Encoding.Unicode.GetString(data, (int)o, (int)(i - o)), i + 2);
        throw new InvalidDataException($"{format}: unterminated UTF-16 string at 0x{o:X}");
    }

    /// <summary>NUL-terminated Shift-JIS starting at <paramref name="o"/>.</summary>
    public (string Text, long End) ShiftJis(long o)
    {
        int i = Array.IndexOf(data, (byte)0, (int)o);
        if (i < 0) throw new InvalidDataException($"{format}: unterminated Shift-JIS string at 0x{o:X}");
        return (Text.ShiftJis.GetString(data, (int)o, i - (int)o), i + 1);
    }

    public bool AllZero(long from, long to)
    {
        for (long i = from; i < to; i++) if (data[i] != 0) return false;
        return true;
    }
}

/// <summary>Growable little-endian writer.</summary>
internal sealed class Writer
{
    readonly MemoryStream stream = new();

    public long Position => stream.Length;

    public void U8(byte v) => stream.WriteByte(v);
    public void U16(ushort v) { Span<byte> b = stackalloc byte[2]; BinaryPrimitives.WriteUInt16LittleEndian(b, v); stream.Write(b); }
    public void I16(short v) { Span<byte> b = stackalloc byte[2]; BinaryPrimitives.WriteInt16LittleEndian(b, v); stream.Write(b); }
    public void U32(uint v) { Span<byte> b = stackalloc byte[4]; BinaryPrimitives.WriteUInt32LittleEndian(b, v); stream.Write(b); }
    public void I32(int v) { Span<byte> b = stackalloc byte[4]; BinaryPrimitives.WriteInt32LittleEndian(b, v); stream.Write(b); }
    public void U64(ulong v) { Span<byte> b = stackalloc byte[8]; BinaryPrimitives.WriteUInt64LittleEndian(b, v); stream.Write(b); }
    public void I64(long v) { Span<byte> b = stackalloc byte[8]; BinaryPrimitives.WriteInt64LittleEndian(b, v); stream.Write(b); }
    public void Bytes(ReadOnlySpan<byte> b) => stream.Write(b);
    public void Zeros(long count) { for (long i = 0; i < count; i++) stream.WriteByte(0); }
    public void PadTo(int alignment) => Zeros((alignment - Position % alignment) % alignment);
    public void Utf16(string s) { Bytes(Encoding.Unicode.GetBytes(s)); U16(0); }
    public void ShiftJis(string s) { Bytes(Text.ShiftJis.GetBytes(s)); U8(0); }

    /// <summary>Fixed-width ASCII field, zero-padded. Throws if the text does not fit.</summary>
    public void FixedAscii(string s, int width, string what)
    {
        byte[] b = Encoding.ASCII.GetBytes(s);
        if (b.Length > width) throw new InvalidDataException($"{what} '{s}' is longer than {width} bytes");
        Bytes(b);
        Zeros(width - b.Length);
    }

    public byte[] ToArray() => stream.ToArray();
}

internal static class Text
{
    static Encoding? shiftJis;

    public static Encoding ShiftJis
    {
        get
        {
            if (shiftJis is null)
            {
                Encoding.RegisterProvider(CodePagesEncodingProvider.Instance);
                shiftJis = Encoding.GetEncoding(932);
            }
            return shiftJis;
        }
    }

    /// <summary>A fixed-width ASCII field up to its first NUL.</summary>
    public static string FixedAscii(byte[] data, int offset, int width)
    {
        int end = Array.IndexOf(data, (byte)0, offset, width);
        return Encoding.ASCII.GetString(data, offset, (end < 0 ? offset + width : end) - offset);
    }
}
