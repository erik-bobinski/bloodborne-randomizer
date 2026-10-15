using BBFormats;

internal static class EventAccess
{
    /// <summary>The file's bytes in the container it was read from (DCX when it was compressed).</summary>
    internal static byte[] Bytes(Emevd file) => file.DcxTemplate is null ? file.Write() : file.WriteDcx();

    /// <summary>An isolated copy, so a failed validation cannot alter the caller's loaded file.</summary>
    internal static Emevd Copy(Emevd file)
    {
        var copy = Emevd.Read(file.Write());
        copy.DcxTemplate = file.DcxTemplate;
        return copy;
    }
}
