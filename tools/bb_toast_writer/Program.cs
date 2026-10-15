using System.Text.Json;
using System.Text.Json.Serialization;
using BBFormats;

if (args.Length != 8 || (args[6] != "--probe-confirmed" && args[6] != "--canary") || args[7] != "--apply")
{
    Console.Error.WriteLine(
        "usage: BBToastWriter <toast-plan.json> <input-gameparam> <paramdef> "
        + "<input-item.msgbnd.dcx> <output-gameparam> <output-item.msgbnd.dcx> "
        + "(--probe-confirmed | --canary) --apply");
    Console.Error.WriteLine(
        "--canary tests an inert plan during gameplay; --probe-confirmed requires a promoted plan.");
    return 2;
}

string planPath = Path.GetFullPath(args[0]);
string inputGameparam = Path.GetFullPath(args[1]);
string paramdefPath = Path.GetFullPath(args[2]);
string inputMsgbnd = Path.GetFullPath(args[3]);
string outputGameparam = Path.GetFullPath(args[4]);
string outputMsgbnd = Path.GetFullPath(args[5]);
foreach ((string input, string output) in new[] {
    (inputGameparam, outputGameparam), (inputMsgbnd, outputMsgbnd) })
{
    if (StringComparer.OrdinalIgnoreCase.Equals(input, output))
        throw new InvalidDataException("input and output paths must differ");
    if (File.Exists(output))
        throw new IOException($"refusing to overwrite existing output: {output}");
}

ToastPlan plan = JsonSerializer.Deserialize<ToastPlan>(File.ReadAllText(planPath))
    ?? throw new InvalidDataException("toast plan is empty");
if (plan.Format != "bb-toast-placeholder-plan-v1")
    throw new InvalidDataException($"unsupported toast plan format {plan.Format}");
bool canary = args[6] == "--canary";
if (canary && plan.Enabled)
    throw new InvalidDataException("a canary requires an inert plan");
if (!plan.Enabled && !canary)
    throw new InvalidDataException(
        "toast plan is inert: promote enabled only with a reviewed runtime-read and popup-not-modal witness");
if (plan.SourceGoodsId != 1000)
    throw new InvalidDataException("the reviewed clone source must remain Blood Vial goods 1000");
if (plan.Entries.Count == 0)
    throw new InvalidDataException("toast plan has no entries");
if (plan.Entries.Any(entry => entry.GoodsId < 900000 || entry.GoodsId > 900999))
    throw new InvalidDataException("toast plan claims a goods id outside 900000..900999");
if (plan.Entries.Select(entry => entry.GoodsId).Distinct().Count() != plan.Entries.Count
    || plan.Entries.Select(entry => entry.ItemLotId).Distinct().Count() != plan.Entries.Count)
    throw new InvalidDataException("toast plan repeats a goods id or ItemLotParam row");
if (plan.Entries.Any(entry => entry.DisplayName.Length is < 1 or > 48))
    throw new InvalidDataException("toast display names must contain 1..48 characters");

WriteGameparam(plan, inputGameparam, paramdefPath, outputGameparam);
WriteMessageBinder(plan, inputMsgbnd, outputMsgbnd);
Verify(plan, outputGameparam, paramdefPath, outputMsgbnd);
Console.WriteLine(
    $"toast_placeholders={plan.Entries.Count} gameparam={outputGameparam} msgbnd={outputMsgbnd}");
return 0;

static void WriteGameparam(ToastPlan plan, string inputPath, string paramdefPath, string outputPath)
{
    Bnd4 game = Bnd4.Read(inputPath);
    Bnd4 defs = Bnd4.Read(paramdefPath);
    ParamTable goods = ParamTable.Open(game, defs, "EquipParamGoods.param");
    ParamTable lots = ParamTable.Open(game, defs, "ItemLotParam.param");
    ParamRow source = goods.RowOrNull(plan.SourceGoodsId)
        ?? throw new InvalidDataException("EquipParamGoods has no Blood Vial row 1000");
    if (goods.Rows.Any(row => row.Id is >= 900000 and <= 900999))
        throw new InvalidDataException("claimed toast goods range collides with the input gameparam");

    foreach (ToastEntry entry in plan.Entries)
    {
        ParamRow clone = source.Clone(entry.GoodsId, entry.DisplayName);
        // The source row is the non-modal, stackable Vial shape. These are the
        // two safety-critical fields; refuse drift instead of inheriting hope.
        if (Convert.ToInt32(RequireCell(goods, clone, "yesNoDialogMessageId")) != 0
            || Convert.ToByte(RequireCell(goods, clone, "isOnlyOne")) != 0)
            throw new InvalidDataException("Blood Vial clone source is no longer non-modal/stackable");
        goods.Rows.Add(clone);

        ParamRow lot = lots.RowOrNull(entry.ItemLotId)
            ?? throw new InvalidDataException($"missing ItemLotParam row {entry.ItemLotId}");
        List<int> slots = Enumerable.Range(1, 8).Where(slot =>
            Convert.ToInt32(RequireCell(lots, lot, $"lotItemCategory{slot:00}")) == 4
            && Convert.ToInt32(RequireCell(lots, lot, $"lotItemId{slot:00}")) == plan.SourceGoodsId
        ).ToList();
        if (slots.Count != 1)
            throw new InvalidDataException(
                $"lot {entry.ItemLotId} has {slots.Count} Blood Vial placeholder slots, expected one");
        lots[lot, $"lotItemId{slots[0]:00}"] = entry.GoodsId;
    }
    goods.Save();
    lots.Save();
    Directory.CreateDirectory(Path.GetDirectoryName(outputPath)!);
    game.Write(outputPath);
}

static void WriteMessageBinder(ToastPlan plan, string inputPath, string outputPath)
{
    Bnd4 binder = Bnd4.Read(inputPath);
    Bnd4File namesFile = binder.SingleBySuffix("アイテム名.fmg");
    Fmg names = Fmg.Read(namesFile.Data);
    if (names.Entries.Keys.Any(id => id is >= 900000 and <= 900999))
        throw new InvalidDataException("claimed toast FMG range collides with item names");
    foreach (ToastEntry entry in plan.Entries)
        names[entry.GoodsId] = entry.DisplayName;
    namesFile.Data = names.Write();
    Directory.CreateDirectory(Path.GetDirectoryName(outputPath)!);
    binder.Write(outputPath);
}

static void Verify(ToastPlan plan, string gameparamPath, string paramdefPath, string msgbndPath)
{
    Bnd4 game = Bnd4.Read(gameparamPath);
    Bnd4 defs = Bnd4.Read(paramdefPath);
    ParamTable goods = ParamTable.Open(game, defs, "EquipParamGoods.param");
    ParamTable lots = ParamTable.Open(game, defs, "ItemLotParam.param");
    Fmg names = Fmg.Read(Bnd4.Read(msgbndPath).SingleBySuffix("アイテム名.fmg").Data);
    foreach (ToastEntry entry in plan.Entries)
    {
        ParamRow row = goods.RowOrNull(entry.GoodsId)
            ?? throw new InvalidDataException($"output omitted goods {entry.GoodsId}");
        if (Convert.ToInt32(RequireCell(goods, row, "yesNoDialogMessageId")) != 0
            || Convert.ToByte(RequireCell(goods, row, "isOnlyOne")) != 0)
            throw new InvalidDataException($"goods {entry.GoodsId} is not a safe popup dummy");
        if (names[entry.GoodsId] != entry.DisplayName)
            throw new InvalidDataException($"FMG omitted or changed goods {entry.GoodsId}");
        ParamRow lot = lots.Row(entry.ItemLotId);
        if (!Enumerable.Range(1, 8).Any(slot =>
            Convert.ToInt32(RequireCell(lots, lot, $"lotItemCategory{slot:00}")) == 4
            && Convert.ToInt32(RequireCell(lots, lot, $"lotItemId{slot:00}")) == entry.GoodsId))
            throw new InvalidDataException($"lot {entry.ItemLotId} does not award goods {entry.GoodsId}");
    }
}

static object RequireCell(ParamTable table, ParamRow row, string name) => table.Has(name)
    ? table[row, name]
    : throw new InvalidDataException($"row {row.Id} has no field {name}");

sealed record ToastPlan(
    [property: JsonPropertyName("format")] string Format,
    [property: JsonPropertyName("enabled")] bool Enabled,
    [property: JsonPropertyName("source_goods_id")] int SourceGoodsId,
    [property: JsonPropertyName("entries")] List<ToastEntry> Entries);
sealed record ToastEntry(
    [property: JsonPropertyName("location_key")] string LocationKey,
    [property: JsonPropertyName("location_id")] long LocationId,
    [property: JsonPropertyName("item_lot_id")] int ItemLotId,
    [property: JsonPropertyName("goods_id")] int GoodsId,
    [property: JsonPropertyName("display_name")] string DisplayName);
