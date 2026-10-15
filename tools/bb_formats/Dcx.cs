using System.Buffers.Binary;
using System.IO.Compression;

namespace BBFormats;

/// <summary>Which of the two measured DCX header templates a file used (SPEC-cleanroom-bnd4.md section 2).</summary>
public enum DcxTemplate
{
    /// <summary>Bytes 0x10..0x17 = 00 00 00 44 00 00 00 4C. 26,854 game files.</summary>
    Common,
    /// <summary>Bytes 0x10..0x17 = 00 00 00 24 00 00 00 2C. 59 game files, including 9 emevd.</summary>
    Alt,
}

/// <summary>
/// DCX "DFLT": a 0x4C-byte big-endian header and one zlib stream. Bloodborne ships no other variant.
/// Rewrites must keep the template they read; new files use <see cref="DcxTemplate.Common"/>.
/// </summary>
public static class Dcx
{
    static readonly byte[] Prefix = Convert.FromHexString("44435800000100000000001800000024");
    static readonly byte[] CommonMid = Convert.FromHexString("000000440000004C");
    static readonly byte[] AltMid = Convert.FromHexString("000000240000002C");
    static readonly byte[] Dcs = Convert.FromHexString("44435300");
    static readonly byte[] Tail = Convert.FromHexString(
        "4443500044464C540000002009000000000000000000000000000000000101004443410000000008");

    public static bool IsDcx(ReadOnlySpan<byte> file) => file.Length >= 4 && file[..4].SequenceEqual("DCX\0"u8);

    public static byte[] Decompress(byte[] file) => Decompress(file, out _);

    public static byte[] Decompress(byte[] file, out DcxTemplate template)
    {
        if (file.Length < 0x4C || !IsDcx(file))
            throw new InvalidDataException("DCX: not a DCX file");
        var span = file.AsSpan();
        if (!span[..0x10].SequenceEqual(Prefix) || !span[0x18..0x1C].SequenceEqual(Dcs) || !span[0x24..0x4C].SequenceEqual(Tail))
            throw new InvalidDataException("DCX: header is not the Bloodborne DFLT layout");
        if (span[0x10..0x18].SequenceEqual(CommonMid)) template = DcxTemplate.Common;
        else if (span[0x10..0x18].SequenceEqual(AltMid)) template = DcxTemplate.Alt;
        else throw new InvalidDataException("DCX: unknown header template at 0x10");

        uint usize = BinaryPrimitives.ReadUInt32BigEndian(span[0x1C..]);
        uint csize = BinaryPrimitives.ReadUInt32BigEndian(span[0x20..]);
        if (0x4CL + csize != file.Length)
            throw new InvalidDataException($"DCX: compressed size {csize} does not end at the file end");

        using var input = new MemoryStream(file, 0x4C, (int)csize, writable: false);
        using var zlib = new ZLibStream(input, CompressionMode.Decompress);
        var body = new byte[usize];
        int read = 0;
        while (read < body.Length)
        {
            int n = zlib.Read(body, read, body.Length - read);
            if (n == 0) throw new InvalidDataException($"DCX: stream ended after {read} of {usize} bytes");
            read += n;
        }
        if (zlib.ReadByte() != -1)
            throw new InvalidDataException("DCX: stream decodes to more than the declared size");
        return body;
    }

    /// <summary>
    /// Wrap <paramref name="body"/>. The compressed bytes will not match FromSoftware's (no stock zlib
    /// setting does); identity is defined on the decompressed body.
    /// </summary>
    public static byte[] Compress(byte[] body, DcxTemplate template = DcxTemplate.Common)
    {
        using var compressed = new MemoryStream();
        using (var zlib = new ZLibStream(compressed, CompressionLevel.SmallestSize, leaveOpen: true))
            zlib.Write(body);
        byte[] stream = compressed.ToArray();
        if (stream.Length < 2 || stream[0] != 0x78)
            throw new InvalidOperationException("DCX: zlib produced no stream header");
        stream[1] = 0xDA; // level-9 flag byte; FCHECK still holds because 0x78DA % 31 == 0

        var file = new byte[0x4C + stream.Length];
        Prefix.CopyTo(file, 0);
        (template == DcxTemplate.Common ? CommonMid : AltMid).CopyTo(file, 0x10);
        Dcs.CopyTo(file, 0x18);
        BinaryPrimitives.WriteUInt32BigEndian(file.AsSpan(0x1C), checked((uint)body.Length));
        BinaryPrimitives.WriteUInt32BigEndian(file.AsSpan(0x20), checked((uint)stream.Length));
        Tail.CopyTo(file, 0x24);
        stream.CopyTo(file, 0x4C);
        return file;
    }
}
