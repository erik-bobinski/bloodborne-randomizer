using System.Globalization;
using System.Text;
using BBFormats;

if (args.Length != 3)
{
    Console.Error.WriteLine(
        "usage: BBObjActMiner <gameparam.parambnd.dcx> <paramdef.paramdefbnd.dcx> <output.tsv>");
    return 2;
}

string gamePath = Path.GetFullPath(args[0]);
string defsPath = Path.GetFullPath(args[1]);
string outputPath = Path.GetFullPath(args[2]);

Bnd4 game = Bnd4.Read(gamePath);
Bnd4 defs = Bnd4.Read(defsPath);
Param param = Param.Read(RequireSingleFile(game, "ObjActParam.param").Data);
ParamLayout layout = param.Layout(ReadMatchingDefinition(defs, param));

string[] fields = layout.Cells.Select(cell => cell.Name).Distinct(StringComparer.Ordinal).ToArray();
var output = new StringBuilder();
output.Append("row_id\trow_name");
foreach (string field in fields)
    output.Append('\t').Append(field);
output.Append('\n');
foreach (ParamRow row in param.Rows.OrderBy(row => row.Id))
{
    output.Append(row.Id).Append('\t').Append(Clean(row.Name));
    foreach (string field in fields)
        output.Append('\t').Append(Format(layout.Get(row, layout.Cells.First(c => c.Name == field))));
    output.Append('\n');
}
Directory.CreateDirectory(Path.GetDirectoryName(outputPath)!);
File.WriteAllText(outputPath, output.ToString(), new UTF8Encoding(false));
Console.WriteLine($"rows={param.Rows.Count} fields={fields.Length} output={outputPath}");
return 0;

static string Clean(string? value) => (value ?? "").Replace('\t', ' ').Replace('\r', ' ').Replace('\n', ' ');

static string Format(object? value) => value switch
{
    null => "",
    byte[] bytes => Convert.ToHexString(bytes),
    IFormattable formattable => formattable.ToString(null, CultureInfo.InvariantCulture),
    _ => Clean(value.ToString()),
};

static Bnd4File RequireSingleFile(Bnd4 binder, string suffix)
{
    List<Bnd4File> matches = binder.Files.Where(file => file.Name.EndsWith(suffix, StringComparison.OrdinalIgnoreCase)).ToList();
    if (matches.Count != 1)
        throw new InvalidDataException($"expected one binder file ending {suffix}, found {matches.Count}");
    return matches[0];
}

static Paramdef ReadMatchingDefinition(Bnd4 binder, Param param)
{
    var candidates = new List<Paramdef>();
    foreach (Bnd4File file in binder.Files)
    {
        if (!file.Name.EndsWith(".paramdef", StringComparison.OrdinalIgnoreCase))
            continue;
        Paramdef definition = Paramdef.Read(file.Data);
        if (definition.ParamType == param.ParamType && definition.DataVersion == param.DataVersion
            && (param.Rows.Count == 0 || new ParamLayout(definition).RowSize == param.RowSize))
            candidates.Add(definition);
    }
    if (candidates.Count != 1)
        throw new InvalidDataException(
            $"expected one matching PARAMDEF for {param.ParamType}, found {candidates.Count}");
    return candidates[0];
}
