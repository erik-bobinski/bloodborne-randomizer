using System.Text.Json;
using System.Text.Json.Serialization;
using SoulsFormats;

if (args.Length == 3 && args[0] == "--suppression-lot-names")
{
    string source = Path.GetFullPath(args[1]);
    string destination = Path.GetFullPath(args[2]);
    if (StringComparer.OrdinalIgnoreCase.Equals(source, destination) || File.Exists(destination))
        throw new IOException("refusing to overwrite a suppression input or existing output");
    BND4 binder = BND4.Read(source);
    PARAM lots = PARAM.Read(RequireSingleFile(binder, "ItemLotParam.param").Bytes);
    var names = lots.Rows.GroupBy(row => row.ID)
        .ToDictionary(group => group.Key.ToString(), group => group.Select(row => row.Name).Distinct().ToArray());
    File.WriteAllText(destination, JsonSerializer.Serialize(names));
    return 0;
}

if (args.Length == 7 && args[0] == "--standalone-items" && args[6] == "--apply")
{
    StandaloneItems.Write(args[1], args[2], args[3], args[4], args[5]);
    return 0;
}

if (args.Length == 3 && args[0] == "--inspect-starting-attire")
{
    InspectStartingAttire(args[1], args[2]);
    return 0;
}

if (args.Length == 3 && args[0] == "--inspect-starting-attire-catalog")
{
    InspectStartingAttireCatalog(args[1], args[2]);
    return 0;
}

if (args.Length == 4 && args[0] == "--audit-starting-attire-catalog")
{
    AuditStartingAttireCatalog(args[1], args[2], args[3]);
    return 0;
}

if (args.Length == 9 && args[0] == "--write-starting-attire-canary" && args[8] == "--apply")
{
    WriteStartingAttireCanary(args[1], args[2], args[3], args[4..8]);
    return 0;
}

if (args.Length == 3 && args[0] == "--inspect-shops")
{
    InspectShops(args[1], args[2]);
    return 0;
}

if (args.Length == 4 && args[0] == "--audit-shop-gates")
{
    AuditShopGates(args[1], args[2], args[3]);
    return 0;
}

if (args.Length == 6 && args[0] == "--seed-weapons" && args[5] == "--apply")
{
    WriteSeedWeapons(args[1], args[2], args[3], args[4]);
    return 0;
}

if (args.Length != 5 || args[4] != "--apply")
{
    Console.Error.WriteLine(
        "usage: BBSuppressionWriter <plan.json> <gameparam.parambnd.dcx> "
        + "<paramdef.paramdefbnd.dcx> <output.parambnd.dcx> --apply");
    Console.Error.WriteLine("Refuses to write without the explicit --apply argument.");
    return 2;
}

string planPath = Path.GetFullPath(args[0]);
string inputPath = Path.GetFullPath(args[1]);
string paramdefPath = Path.GetFullPath(args[2]);
string outputPath = Path.GetFullPath(args[3]);
if (StringComparer.OrdinalIgnoreCase.Equals(inputPath, outputPath))
    throw new InvalidDataException("input and output paths must differ");
if (File.Exists(outputPath))
    throw new IOException($"refusing to overwrite existing output: {outputPath}");

Plan plan = JsonSerializer.Deserialize<Plan>(File.ReadAllText(planPath))
    ?? throw new InvalidDataException("plan is empty");
if (plan.Format != "bb-vanilla-suppression-plan-v2")
    throw new InvalidDataException($"unsupported plan format {plan.Format}");
if (!Int32.TryParse(plan.Placeholder.GoodsId, out int placeholderGoods))
    throw new InvalidDataException("placeholder goods id is not a 32-bit integer");
if (plan.Placeholder.Quantity < 1)
    throw new InvalidDataException("placeholder quantity must be positive");
if (plan.Edits.Count == 0)
    throw new InvalidDataException("plan contains no edits");

BND4 game = BND4.Read(inputPath);
BND4 defs = BND4.Read(paramdefPath);
BinderFile itemLotFile = RequireSingleFile(game, "ItemLotParam.param");
PARAM itemLots = PARAM.Read(itemLotFile.Bytes);
PARAMDEF definition = ReadMatchingDefinition(defs, itemLots);
itemLots.ApplyParamdef(definition);
BinderFile goodsFile = RequireSingleFile(game, "EquipParamGoods.param");
PARAM goods = PARAM.Read(goodsFile.Bytes);
PARAMDEF goodsDefinition = ReadMatchingDefinition(defs, goods);
goods.ApplyParamdef(goodsDefinition);

var originalFiles = game.Files.Select(file =>
    new FileState(file.ID, file.Name, (byte[])file.Bytes.Clone())).ToList();
var originalRows = itemLots.Rows.Select(RowState.Capture).ToList();
var originalGoodsRows = goods.Rows.Select(RowState.Capture).ToList();
var changes = new List<Applied>();

// Resolve and validate every suppression row before changing ItemLotParam.
// All edits remain in memory until both parameter sets pass validation.
foreach (Edit edit in plan.Edits)
{
    if (!Int32.TryParse(edit.ItemLotId, out int lotId)
        || !Int32.TryParse(edit.ItemCategory, out int itemCategory)
        || !Int32.TryParse(edit.GoodsId, out int goodsId)
        || !Int32.TryParse(edit.AcquisitionFlag, out int expectedFlag))
        throw new InvalidDataException($"{edit.ItemKey}: plan contains a non-integer field");
    List<PARAM.Row> lotRows = itemLots.Rows.Where(row => row.ID == lotId).ToList();
    if (lotRows.Count != 1)
        throw new InvalidDataException(
            $"{edit.ItemKey}: expected one ItemLotParam row {lotId}, found {lotRows.Count}");
    PARAM.Row row = lotRows[0];
    int actualFlag = Convert.ToInt32(RequireCell(row, "getItemFlagId").Value);
    if (actualFlag != expectedFlag)
        throw new InvalidDataException(
            $"{edit.ItemKey}: row {lotId} flag is {actualFlag}, plan says {expectedFlag}");
    var matchingSlots = Enumerable.Range(1, 8).Where(slot =>
        Convert.ToInt32(RequireCell(row, $"lotItemCategory{slot:00}").Value) == itemCategory
        && Convert.ToInt32(RequireCell(row, $"lotItemId{slot:00}").Value) == goodsId).ToList();
    if (matchingSlots.Count != 1)
        throw new InvalidDataException(
            $"{edit.ItemKey}: row {lotId} has {matchingSlots.Count} matching "
            + $"category {itemCategory} item slots");
    changes.Add(new Applied(
        edit.ItemKey, lotId, matchingSlots[0], itemCategory, goodsId, expectedFlag));
}
if (changes.Select(change => change.LotId).Distinct().Count() != changes.Count)
    throw new InvalidDataException("plan edits the same ItemLotParam row more than once");

foreach (Applied change in changes)
{
    PARAM.Row row = itemLots.Rows.Single(row => row.ID == change.LotId);
    RequireCell(row, $"lotItemCategory{change.Slot:00}").Value = 4;
    RequireCell(row, $"lotItemId{change.Slot:00}").Value = placeholderGoods;
    RequireCell(row, $"lotItemNum{change.Slot:00}").Value = plan.Placeholder.Quantity;
}

List<HunterToolRequirement> hunterTools = HunterToolRequirements();
string[] requirementFields = ["properStrength", "properAgility", "properMagic", "properFaith"];
foreach (HunterToolRequirement tool in hunterTools)
{
    List<PARAM.Row> matches = goods.Rows.Where(row => row.ID == tool.GoodsId).ToList();
    if (matches.Count != 1)
        throw new InvalidDataException(
            $"{tool.Name}: expected one EquipParamGoods row {tool.GoodsId}, found {matches.Count}");
    PARAM.Row row = matches[0];
    int[] actual = requirementFields.Select(field => Convert.ToInt32(RequireCell(row, field).Value)).ToArray();
    if (!actual.SequenceEqual(tool.OriginalRequirements))
        throw new InvalidDataException(
            $"{tool.Name}: requirement provenance changed for EquipParamGoods {tool.GoodsId}: "
            + $"expected [{String.Join(',', tool.OriginalRequirements)}], found [{String.Join(',', actual)}]");
    foreach (string field in requirementFields)
        RequireCell(row, field).Value = (byte)0;
}
goodsFile.Bytes = goods.Write();

itemLotFile.Bytes = itemLots.Write();
Directory.CreateDirectory(Path.GetDirectoryName(outputPath)!);
game.Write(outputPath);

VerifyOutput(
    outputPath, definition, goodsDefinition, originalFiles, originalRows,
    originalGoodsRows, changes, hunterTools,
    placeholderGoods, plan.Placeholder.Quantity);
Console.WriteLine(
    $"suppressed={changes.Count} hunter_tool_requirements_removed={hunterTools.Count} "
    + $"placeholder_goods={placeholderGoods} output={outputPath}");
foreach (Applied change in changes)
    Console.WriteLine(
        $"  lot={change.LotId} slot={change.Slot:00} "
        + $"category:item={change.ItemCategory}:{change.GoodsId}->4:{placeholderGoods} "
        + $"flag={change.AcquisitionFlag} unchanged key={change.ItemKey}");
return 0;

static void InspectStartingAttire(string inputPath, string paramdefPath)
{
    BND4 game = BND4.Read(Path.GetFullPath(inputPath));
    BND4 defs = BND4.Read(Path.GetFullPath(paramdefPath));
    BinderFile initFile = RequireSingleFile(game, "CharaInitParam.param");
    PARAM init = PARAM.Read(initFile.Bytes);
    init.ApplyParamdef(ReadMatchingDefinition(defs, init));
    string[] attireFields = ["equip_Helm", "equip_Armer", "equip_Gaunt", "equip_Leg"];
    var referenced = new HashSet<int>();
    foreach (PARAM.Row row in init.Rows.Where(row =>
                 (row.ID >= 2000 && row.ID <= 2009) || (row.ID >= 3000 && row.ID <= 3009)))
    {
        int[] values = attireFields.Select(field => Convert.ToInt32(RequireCell(row, field).Value)).ToArray();
        foreach (int value in values.Where(value => value > 0))
            referenced.Add(value);
        Console.WriteLine($"CHARA_INIT\t{row.ID}\t{row.Name}\t{String.Join(';', attireFields.Zip(values).Select(pair => $"{pair.First}={pair.Second}"))}");
    }

    BinderFile protectorFile = RequireSingleFile(game, "EquipParamProtector.param");
    PARAM protectors = PARAM.Read(protectorFile.Bytes);
    protectors.ApplyParamdef(ReadMatchingDefinition(defs, protectors));
    string[] slotFields = ["headEquip", "bodyEquip", "armEquip", "legEquip"];
    foreach (PARAM.Row row in protectors.Rows.Where(row => referenced.Contains(row.ID)))
    {
        Console.WriteLine($"PROTECTOR\t{row.ID}\t{row.Name}\t{String.Join(';', slotFields.Select(field => $"{field}={RequireCell(row, field).Value}"))}");
    }
}

static void InspectStartingAttireCatalog(string inputPath, string paramdefPath)
{
    BND4 game = BND4.Read(Path.GetFullPath(inputPath));
    BND4 defs = BND4.Read(Path.GetFullPath(paramdefPath));
    PARAM protectors = PARAM.Read(RequireSingleFile(game, "EquipParamProtector.param").Bytes);
    protectors.ApplyParamdef(ReadMatchingDefinition(defs, protectors));
    string[] slotFields = ["headEquip", "bodyEquip", "armEquip", "legEquip"];
    foreach (PARAM.Row row in protectors.Rows)
    {
        int[] flags = slotFields.Select(field => Convert.ToInt32(RequireCell(row, field).Value)).ToArray();
        if (flags.Count(value => value == 1) != 1 || flags.Any(value => value is not (0 or 1)))
            continue;
        int slot = Array.IndexOf(flags, 1);
        Console.WriteLine($"PROTECTOR\t{row.ID}\t{slotFields[slot]}\t{row.Name}");
    }
}

static void AuditStartingAttireCatalog(string catalogPath, string inputPath, string paramdefPath)
{
    string[] lines = File.ReadAllLines(Path.GetFullPath(catalogPath));
    const string header = "set_key\tprotector_id\tslot\tname\tgrant_descriptor";
    if (lines.Length < 5 || lines[0] != header)
        throw new InvalidDataException("starting-attire catalog has an invalid header or no complete set");
    var rows = lines.Skip(1).Select(line => line.Split('\t')).ToList();
    if (rows.Any(row => row.Length != 5))
        throw new InvalidDataException("starting-attire catalog row does not contain five fields");

    BND4 game = BND4.Read(Path.GetFullPath(inputPath));
    BND4 defs = BND4.Read(Path.GetFullPath(paramdefPath));
    PARAM protectors = PARAM.Read(RequireSingleFile(game, "EquipParamProtector.param").Bytes);
    protectors.ApplyParamdef(ReadMatchingDefinition(defs, protectors));
    string[] slots = ["head", "body", "arms", "legs"];
    string[] slotFields = ["headEquip", "bodyEquip", "armEquip", "legEquip"];
    foreach (IGrouping<string, string[]> set in rows.GroupBy(row => row[0]))
    {
        List<string[]> pieces = set.ToList();
        if (pieces.Count != 4 || !pieces.Select(row => row[2]).SequenceEqual(slots))
            throw new InvalidDataException($"{set.Key}: expected one ordered piece for every attire slot");
        foreach (string[] piece in pieces)
        {
            if (!Int32.TryParse(piece[1], out int id) || piece[4] != $"1:{id}:1")
                throw new InvalidDataException($"{set.Key}: invalid protector/grant descriptor {piece[1]}/{piece[4]}");
            List<PARAM.Row> matches = protectors.Rows.Where(row => row.ID == id).ToList();
            if (matches.Count != 1)
                throw new InvalidDataException($"{set.Key}: expected one EquipParamProtector row {id}");
            int expectedSlot = Array.IndexOf(slots, piece[2]);
            for (int slot = 0; slot < slots.Length; slot++)
            {
                int actual = Convert.ToInt32(RequireCell(matches[0], slotFields[slot]).Value);
                if (actual != (slot == expectedSlot ? 1 : 0))
                    throw new InvalidDataException(
                        $"{set.Key}: protector {id} is not exclusively a {piece[2]} row");
            }
        }
    }
    if (rows.Select(row => row[1]).Distinct().Count() != rows.Count)
        throw new InvalidDataException("starting-attire catalog repeats a protector id");
    Console.WriteLine($"starting_attire_sets={rows.Count / 4} pieces={rows.Count} catalog={catalogPath}");
}

static void WriteStartingAttireCanary(string inputPath, string paramdefPath,
                                      string outputPath, string[] rawProtectorIds)
{
    inputPath = Path.GetFullPath(inputPath);
    outputPath = Path.GetFullPath(outputPath);
    if (StringComparer.OrdinalIgnoreCase.Equals(inputPath, outputPath))
        throw new InvalidDataException("input and output paths must differ");
    if (File.Exists(outputPath))
        throw new IOException($"refusing to overwrite existing output: {outputPath}");
    if (rawProtectorIds.Length != 4
        || rawProtectorIds.Any(value => !Int32.TryParse(value, out int id) || id <= 0))
        throw new InvalidDataException("starting attire requires four positive protector ids");

    string[] attireFields = ["equip_Helm", "equip_Armer", "equip_Gaunt", "equip_Leg"];
    string[] slotFields = ["headEquip", "bodyEquip", "armEquip", "legEquip"];
    int[] protectorIds = rawProtectorIds.Select(Int32.Parse).ToArray();
    BND4 game = BND4.Read(inputPath);
    BND4 defs = BND4.Read(Path.GetFullPath(paramdefPath));
    BinderFile initFile = RequireSingleFile(game, "CharaInitParam.param");
    PARAM init = PARAM.Read(initFile.Bytes);
    PARAMDEF initDefinition = ReadMatchingDefinition(defs, init);
    init.ApplyParamdef(initDefinition);
    BinderFile protectorFile = RequireSingleFile(game, "EquipParamProtector.param");
    PARAM protectors = PARAM.Read(protectorFile.Bytes);
    protectors.ApplyParamdef(ReadMatchingDefinition(defs, protectors));

    for (int index = 0; index < protectorIds.Length; index++)
    {
        List<PARAM.Row> matches = protectors.Rows.Where(row => row.ID == protectorIds[index]).ToList();
        if (matches.Count != 1)
            throw new InvalidDataException(
                $"expected one EquipParamProtector row {protectorIds[index]}, found {matches.Count}");
        PARAM.Row row = matches[0];
        for (int slot = 0; slot < slotFields.Length; slot++)
        {
            int actual = Convert.ToInt32(RequireCell(row, slotFields[slot]).Value);
            int expected = slot == index ? 1 : 0;
            if (actual != expected)
                throw new InvalidDataException(
                    $"protector {protectorIds[index]} is not exclusively a {slotFields[index]} row");
        }
    }

    List<PARAM.Row> initialRows = init.Rows.Where(row => row.ID is >= 2000 and <= 2009).ToList();
    if (initialRows.Count != 10)
        throw new InvalidDataException($"expected ten initial-character rows, found {initialRows.Count}");
    var originalFiles = game.Files.Select(file =>
        new FileState(file.ID, file.Name, (byte[])file.Bytes.Clone())).ToList();
    var originalRows = init.Rows.Select(RowState.Capture).ToList();
    foreach (PARAM.Row row in initialRows)
        for (int index = 0; index < attireFields.Length; index++)
            RequireCell(row, attireFields[index]).Value = protectorIds[index];

    initFile.Bytes = init.Write();
    Directory.CreateDirectory(Path.GetDirectoryName(outputPath)!);
    game.Write(outputPath);

    BND4 check = BND4.Read(outputPath);
    BinderFile checkedInitFile = RequireSingleFile(check, "CharaInitParam.param");
    for (int index = 0; index < check.Files.Count; index++)
    {
        BinderFile file = check.Files[index];
        FileState before = originalFiles[index];
        if (file.ID != before.Id || file.Name != before.Name)
            throw new InvalidDataException($"round-trip changed binder identity at index {index}");
        if (file != checkedInitFile && !file.Bytes.SequenceEqual(before.Bytes))
            throw new InvalidDataException($"round-trip changed unrelated binder file {file.Name}");
    }
    PARAM checkedInit = PARAM.Read(checkedInitFile.Bytes);
    checkedInit.ApplyParamdef(initDefinition);
    var changedRows = initialRows.Select(row => row.ID).ToHashSet();
    if (checkedInit.Rows.Count != originalRows.Count)
        throw new InvalidDataException("round-trip changed CharaInitParam row count");
    for (int index = 0; index < checkedInit.Rows.Count; index++)
    {
        PARAM.Row row = checkedInit.Rows[index];
        originalRows[index].RequireEqualExcept(
            RowState.Capture(row), changedRows.Contains(row.ID)
                ? attireFields.ToHashSet() : new HashSet<string>(),
            $"CharaInitParam row {row.ID}");
    }
    foreach (PARAM.Row row in checkedInit.Rows.Where(row => changedRows.Contains(row.ID)))
        for (int index = 0; index < attireFields.Length; index++)
            if (Convert.ToInt32(RequireCell(row, attireFields[index]).Value) != protectorIds[index])
                throw new InvalidDataException(
                    $"initial-character row {row.ID} did not retain {attireFields[index]}={protectorIds[index]}");
    Console.WriteLine(
        $"starting_attire_canary={String.Join(',', protectorIds)} rows={changedRows.Count} output={outputPath}");
}

static void InspectShops(string inputPath, string paramdefPath)
{
    BND4 game = BND4.Read(Path.GetFullPath(inputPath));
    BND4 defs = BND4.Read(Path.GetFullPath(paramdefPath));
    BinderFile shopFile = RequireSingleFile(game, "ShopLineupParam.param");
    PARAM shops = PARAM.Read(shopFile.Bytes);
    shops.ApplyParamdef(ReadMatchingDefinition(defs, shops));
    foreach (PARAM.Row row in shops.Rows)
    {
        Console.WriteLine($"SHOP\t{row.ID}\t{row.Name}\t{String.Join(';', row.Cells.Select(cell => $"{cell.Def.InternalName}={cell.Value}"))}");
    }
}

static void AuditShopGates(string witnessPath, string inputPath, string paramdefPath)
{
    string[] lines = File.ReadAllLines(Path.GetFullPath(witnessPath));
    if (lines.Length != 11 || lines[0] != "qwc_id\tbadge_name\tgoods_id\trepresentative_row\tequip_type\tequip_id\tstock_witness")
        throw new InvalidDataException("shop witness table must contain its header and ten rows");
    var witnesses = lines.Skip(1).Select(line => line.Split('\t')).ToList();
    if (witnesses.Any(fields => fields.Length != 7))
        throw new InvalidDataException("shop witness row does not contain seven fields");
    int[] gates = witnesses.Select(fields => Int32.Parse(fields[0])).ToArray();
    if (!gates.ToHashSet().SetEquals(Enumerable.Range(12101000, 10))
        || gates.Distinct().Count() != 10)
        throw new InvalidDataException("shop witnesses must name every ordinary Bath gate once");

    BND4 game = BND4.Read(Path.GetFullPath(inputPath));
    BND4 defs = BND4.Read(Path.GetFullPath(paramdefPath));
    BinderFile shopFile = RequireSingleFile(game, "ShopLineupParam.param");
    PARAM shops = PARAM.Read(shopFile.Bytes);
    shops.ApplyParamdef(ReadMatchingDefinition(defs, shops));
    foreach (string[] fields in witnesses)
    {
        int gate = Int32.Parse(fields[0]);
        int rowId = Int32.Parse(fields[3]);
        int equipType = Int32.Parse(fields[4]);
        int equipId = Int32.Parse(fields[5]);
        List<PARAM.Row> matches = shops.Rows.Where(row => row.ID == rowId).ToList();
        if (matches.Count != 1)
            throw new InvalidDataException($"gate {gate}: representative row {rowId} is not unique");
        PARAM.Row row = matches[0];
        if (Convert.ToInt32(RequireCell(row, "qwcId").Value) != gate
            || Convert.ToInt32(RequireCell(row, "shopType").Value) != 0
            || Convert.ToInt32(RequireCell(row, "equipType").Value) != equipType
            || Convert.ToInt32(RequireCell(row, "equipId").Value) != equipId)
            throw new InvalidDataException(
                $"gate {gate}: representative row {rowId} no longer matches its stock witness");
    }
    var counts = shops.Rows
        .Where(row => Convert.ToInt32(RequireCell(row, "shopType").Value) == 0
            && gates.Contains(Convert.ToInt32(RequireCell(row, "qwcId").Value)))
        .GroupBy(row => Convert.ToInt32(RequireCell(row, "qwcId").Value))
        .ToDictionary(group => group.Key, group => group.Count());
    if (!counts.Keys.ToHashSet().SetEquals(gates))
        throw new InvalidDataException("ordinary Bath gate groups are incomplete in ShopLineupParam");
    Console.WriteLine("shop_gate_witnesses=10 status=verified");
    foreach (string[] fields in witnesses)
        Console.WriteLine($"  qwc={fields[0]} badge={fields[1]} goods={fields[2]} rows={counts[Int32.Parse(fields[0])]} witness={fields[3]}:{fields[6]}");
}

static void WriteSeedWeapons(string requestPath, string inputPath, string paramdefPath,
                             string outputPath)
{
    inputPath = Path.GetFullPath(inputPath);
    outputPath = Path.GetFullPath(outputPath);
    if (StringComparer.OrdinalIgnoreCase.Equals(inputPath, outputPath))
        throw new InvalidDataException("input and output paths must differ");
    if (File.Exists(outputPath))
        throw new IOException($"refusing to overwrite existing output: {outputPath}");

    using JsonDocument document = JsonDocument.Parse(File.ReadAllText(requestPath));
    JsonElement root = document.RootElement;
    bool randomizeStarting = root.TryGetProperty("randomize_starting_weapons", out JsonElement start)
        && start.ValueKind == JsonValueKind.True;
    bool removeRequirements = root.TryGetProperty("remove_weapon_requirements", out JsonElement remove)
        && remove.ValueKind == JsonValueKind.True;
    bool randomizeShops = root.TryGetProperty("randomize_shops", out JsonElement randomizeShopElement)
        && randomizeShopElement.ValueKind == JsonValueKind.True;
    bool randomizeDrops = root.TryGetProperty("randomize_enemy_drops", out JsonElement randomizeDropsElement)
        && randomizeDropsElement.ValueKind == JsonValueKind.True;
    var insightRows = new Dictionary<int, (int Equip, int Gate)>();
    if (root.TryGetProperty("insight_armor_suppression", out JsonElement insight))
    {
        if (insight.ValueKind != JsonValueKind.Array)
            throw new InvalidDataException("Insight suppression must be an array");
        foreach (var row in insight.EnumerateArray())
        {
            int id = row.GetProperty("row_id").GetInt32();
            int equip = row.GetProperty("equip_id").GetInt32();
            int gate = row.GetProperty("qwc_id").GetInt32();
            int family = id / 10000 * 10000, suffix = id % 10000;
            var expected = suffix switch {
                >= 40 and <= 43 => (130000 + (suffix - 40) * 1000, 5910),
                >= 60 and <= 63 => (40000 + (suffix - 60) * 1000, 5090),
                >= 64 and <= 67 => (210000 + (suffix - 64) * 1000, 5091),
                >= 90 and <= 93 => (370000 + (suffix - 90) * 1000, 6675),
                _ => (-1, -1),
            };
            if (family < 200000 || family > 240000 || expected != (equip, gate)
                || !insightRows.TryAdd(id, (equip, gate)))
                throw new InvalidDataException($"unreviewed Insight armor row {id}");
        }
    }
    List<Category8Award> category8Awards = [];
    if (root.TryGetProperty("category8_awards", out JsonElement awardsElement))
    {
        IEnumerable<JsonElement> rows = awardsElement.ValueKind switch
        {
            JsonValueKind.Array => awardsElement.EnumerateArray(),
            JsonValueKind.Object => awardsElement.EnumerateObject().Select(property => property.Value),
            _ => throw new InvalidDataException("category8_awards must be an object or array"),
        };
        category8Awards = rows.Select(row =>
            JsonSerializer.Deserialize<Category8Award>(row.GetRawText())
            ?? throw new InvalidDataException("category8_awards contains an empty row")
        ).ToList();
    }
    if (!randomizeStarting && !removeRequirements && !randomizeShops && !randomizeDrops
        && category8Awards.Count == 0 && insightRows.Count == 0)
        throw new InvalidDataException("request contains no seed parameter edits");
    int[] right = [];
    int[] left = [];
    if (randomizeStarting)
    {
        JsonElement choices = root.GetProperty("starting_weapons");
        right = choices.GetProperty("right_hand").EnumerateArray().Select(v => v.GetInt32()).ToArray();
        left = choices.GetProperty("left_hand").EnumerateArray().Select(v => v.GetInt32()).ToArray();
        if (right.Length != 3 || left.Length != 2 || right.Distinct().Count() != 3
            || left.Distinct().Count() != 2 || right.Concat(left).Any(id => id <= 0))
            throw new InvalidDataException("starting weapon choices must be three unique right-hand and two unique left-hand ids");
    }
    int[] families = removeRequirements
        ? root.GetProperty("weapon_requirement_families").EnumerateArray().Select(v => v.GetInt32()).ToArray()
        : [];
    if (removeRequirements && (families.Length == 0 || families.Distinct().Count() != families.Length
                               || families.Any(id => id <= 0)))
        throw new InvalidDataException("weapon requirement families must be unique positive ids");
    int[] shopGates = Enumerable.Range(12101000, 10).ToArray();
    Dictionary<int, int> shopPermutation = [];
    if (randomizeShops)
    {
        JsonElement permutation = root.GetProperty("shop_gate_permutation");
        if (permutation.ValueKind != JsonValueKind.Object)
            throw new InvalidDataException("shop gate permutation must be an object");
        foreach (JsonProperty property in permutation.EnumerateObject())
        {
            if (!Int32.TryParse(property.Name, out int stockGate)
                || property.Value.ValueKind != JsonValueKind.Number
                || !property.Value.TryGetInt32(out int unlockGate)
                || !shopPermutation.TryAdd(stockGate, unlockGate))
                throw new InvalidDataException("shop gate permutation contains an invalid entry");
        }
        if (!shopPermutation.Keys.ToHashSet().SetEquals(shopGates)
            || !shopPermutation.Values.ToHashSet().SetEquals(shopGates))
            throw new InvalidDataException("shop gate permutation must be a bijection over the ten ordinary Bath gates");
    }
    // Enemy drop plans come in two shapes. The v1 plan permuted whole vanilla
    // loot tables and names a target_lot_id per NPC field. The v2 plan rewrites
    // table CONTENTS: it carries a brand new ItemLotParam row per field, which
    // this writer adds and then repoints the NpcParam cell at. Seeds rolled by
    // an older world carry no marker and are still in flight, so the shape is
    // decided by the marker alone and never guessed from the payload.
    string dropPlanFormat = root.TryGetProperty("enemy_drop_plan_format", out JsonElement dropFormatElement)
        && dropFormatElement.ValueKind == JsonValueKind.String
        ? dropFormatElement.GetString() ?? "" : "";
    bool dropPlanV2 = dropPlanFormat == "bb-enemy-drop-plan-v2";
    if (dropPlanFormat.Length > 0 && !dropPlanV2)
        throw new InvalidDataException($"unsupported enemy drop plan format {dropPlanFormat}");
    List<EnemyDropAssignment> dropAssignments = randomizeDrops && !dropPlanV2
        ? JsonSerializer.Deserialize<List<EnemyDropAssignment>>(
            root.GetProperty("enemy_drop_assignments").GetRawText())
            ?? throw new InvalidDataException("enemy drop assignments are empty")
        : [];
    List<EnemyDropRewrite> dropRewrites = randomizeDrops && dropPlanV2
        ? JsonSerializer.Deserialize<List<EnemyDropRewrite>>(
            root.GetProperty("enemy_drop_assignments").GetRawText())
            ?? throw new InvalidDataException("enemy drop assignments are empty")
        : [];
    string[] dropFields = Enumerable.Range(1, 6).Select(index => $"itemLotId_{index}").ToArray();
    if (randomizeDrops && !dropPlanV2 && (dropAssignments.Count == 0
        || dropAssignments.Any(edit => edit.NpcParamId <= 0
            || !dropFields.Contains(edit.DropField)
            || edit.SourceLotId <= 0 || edit.TargetLotId <= 0
            || edit.SourceLotId == edit.TargetLotId)
        || dropAssignments.Select(edit => (edit.NpcParamId, edit.DropField)).Distinct().Count()
            != dropAssignments.Count))
        throw new InvalidDataException("enemy drop assignments contain an invalid or repeated NPC field");
    if (randomizeDrops && dropPlanV2 && (dropRewrites.Count == 0
        || dropRewrites.Any(edit => edit.NpcParamId <= 0
            || !dropFields.Contains(edit.DropField)
            || edit.SourceLotId <= 0 || edit.Lot is null || edit.Lot.Id <= 0
            || edit.Lot.Slots is null || edit.Lot.Slots.Count is < 1 or > 8)
        || dropRewrites.Select(edit => (edit.NpcParamId, edit.DropField)).Distinct().Count()
            != dropRewrites.Count
        || dropRewrites.Select(edit => edit.Lot.Id).Distinct().Count() != dropRewrites.Count))
        throw new InvalidDataException("enemy drop rewrites contain an invalid or repeated NPC field");

    BND4 game = BND4.Read(inputPath);
    BND4 defs = BND4.Read(paramdefPath);
    BinderFile shopFile = RequireSingleFile(game, "ShopLineupParam.param");
    PARAM shops = PARAM.Read(shopFile.Bytes);
    PARAMDEF shopDefinition = ReadMatchingDefinition(defs, shops);
    shops.ApplyParamdef(shopDefinition);
    BinderFile weaponFile = RequireSingleFile(game, "EquipParamWeapon.param");
    PARAM weapons = PARAM.Read(weaponFile.Bytes);
    PARAMDEF weaponDefinition = ReadMatchingDefinition(defs, weapons);
    weapons.ApplyParamdef(weaponDefinition);
    BinderFile npcFile = RequireSingleFile(game, "NpcParam.param");
    PARAM npcs = PARAM.Read(npcFile.Bytes);
    PARAMDEF npcDefinition = ReadMatchingDefinition(defs, npcs);
    npcs.ApplyParamdef(npcDefinition);
    BinderFile itemLotFile = RequireSingleFile(game, "ItemLotParam.param");
    PARAM itemLots = PARAM.Read(itemLotFile.Bytes);
    PARAMDEF itemLotDefinition = ReadMatchingDefinition(defs, itemLots);
    itemLots.ApplyParamdef(itemLotDefinition);
    BinderFile goodsFile = RequireSingleFile(game, "EquipParamGoods.param");
    PARAM goods = PARAM.Read(goodsFile.Bytes);
    PARAMDEF goodsDefinition = ReadMatchingDefinition(defs, goods);
    goods.ApplyParamdef(goodsDefinition);
    var itemLotIds = itemLots.Rows.Select(row => row.ID).ToHashSet();
    var weaponIds = weapons.Rows.Select(row => row.ID).ToHashSet();
    if (right.Concat(left).Any(id => !weaponIds.Contains(id)))
        throw new InvalidDataException("starting weapon choices contain an unknown EquipParamWeapon id");
    var originalFiles = game.Files.Select(file =>
        new FileState(file.ID, file.Name, (byte[])file.Bytes.Clone())).ToList();
    var originalShopRows = shops.Rows.Select(RowState.Capture).ToDictionary(row => row.Id);
    // Remove only reviewed shop rows; preserve unlock and purchase flags globally.
    foreach (var (id, expected) in insightRows)
    {
        var row = shops.Rows.SingleOrDefault(row => row.ID == id)
            ?? throw new InvalidDataException($"missing Insight armor row {id}");
        if (Convert.ToInt32(RequireCell(row, "equipId").Value) != expected.Equip
            || Convert.ToInt32(RequireCell(row, "qwcId").Value) != expected.Gate
            || Convert.ToInt32(RequireCell(row, "shopType").Value) != 5
            || Convert.ToInt32(RequireCell(row, "equipType").Value) != 1)
            throw new InvalidDataException($"Insight armor source drift at {id}");
    }
    shops.Rows.RemoveAll(row => insightRows.ContainsKey(row.ID));
    var originalWeaponRows = weapons.Rows.Select(RowState.Capture).ToDictionary(row => row.Id);
    var originalNpcRows = npcs.Rows.Select(RowState.Capture).ToDictionary(row => row.Id);
    // ItemLotParam contains duplicate row IDs (2902000 occurs twice), so this
    // baseline is positional, exactly like the suppression path's. New rows are
    // appended, so the original rows stay at the head in order.
    var originalLotRows = itemLots.Rows.Select(RowState.Capture).ToList();
    var startingAssignments = new[] { 2000, 2001, 2002 }.Zip(right)
        .Concat(new[] { 2010, 2011 }.Zip(left)).ToList();
    foreach ((int rowId, int equipId) in startingAssignments)
    {
        PARAM.Row row = shops.Rows.Single(candidate => candidate.ID == rowId);
        RequireCell(row, "equipId").Value = equipId;
    }
    var shopRows = new HashSet<int>();
    if (randomizeShops)
    {
        foreach (PARAM.Row row in shops.Rows.Where(row =>
            Convert.ToInt32(RequireCell(row, "shopType").Value) == 0
            && shopPermutation.ContainsKey(Convert.ToInt32(RequireCell(row, "qwcId").Value))))
        {
            int stockGate = Convert.ToInt32(RequireCell(row, "qwcId").Value);
            shopRows.Add(row.ID);
            RequireCell(row, "qwcId").Value = shopPermutation[stockGate];
        }
        if (shopRows.Count == 0)
            throw new InvalidDataException("ordinary Bath gate permutation matched no ShopLineupParam rows");
    }
    string[] requirementFields = ["properStrength", "properAgility", "properMagic", "properFaith"];
    var requirementRows = new HashSet<int>();
    foreach (int family in families)
    {
        List<PARAM.Row> rows = weapons.Rows.Where(row => row.ID >= family && row.ID <= family + 1000
            && (row.ID - family) % 100 == 0).ToList();
        if (rows.Count is not (1 or 11))
            throw new InvalidDataException(
                $"weapon family {family} has {rows.Count} reinforcement rows, expected 1 or 11");
        foreach (PARAM.Row row in rows)
        {
            requirementRows.Add(row.ID);
            foreach (string field in requirementFields)
                RequireCell(row, field).Value = (byte)0;
        }
    }
    var dropRows = new Dictionary<int, HashSet<string>>();
    foreach (EnemyDropAssignment edit in dropAssignments)
    {
        List<PARAM.Row> matches = npcs.Rows.Where(row => row.ID == edit.NpcParamId).ToList();
        if (matches.Count != 1)
            throw new InvalidDataException(
                $"enemy drop assignment expected one NpcParam row {edit.NpcParamId}, found {matches.Count}");
        PARAM.Row row = matches[0];
        int actual = Convert.ToInt32(RequireCell(row, edit.DropField).Value);
        if (actual != edit.SourceLotId)
            throw new InvalidDataException(
                $"NpcParam {edit.NpcParamId} {edit.DropField} is {actual}, request says {edit.SourceLotId}");
        if (!itemLotIds.Contains(edit.TargetLotId))
            throw new InvalidDataException($"enemy drop target lot {edit.TargetLotId} does not exist");
        if (!dropRows.TryGetValue(row.ID, out HashSet<string>? fields))
            dropRows[row.ID] = fields = [];
        fields.Add(edit.DropField);
        RequireCell(row, edit.DropField).Value = edit.TargetLotId;
    }
    // GemGenParam is not one of the params this tool opens, so a category-8
    // recipe is proved to exist the way the world's catalog proves it: some
    // vanilla ItemLotParam row already awards it. That is the same evidence
    // the seed generator used to build its pool, and it needs no new input.
    var gemWitnesses = new HashSet<int>();
    foreach (PARAM.Row row in itemLots.Rows)
        for (int slot = 1; slot <= 8; slot++)
            if (Convert.ToInt32(RequireCell(row, $"lotItemCategory{slot:00}").Value) == 8)
                gemWitnesses.Add(Convert.ToInt32(RequireCell(row, $"lotItemId{slot:00}").Value));
    var goodsMaxNum = new Dictionary<int, int>();
    foreach (PARAM.Row row in goods.Rows)
        goodsMaxNum.TryAdd(row.ID, Convert.ToInt32(RequireCell(row, "maxNum").Value));
    var newDropLots = new HashSet<int>();
    foreach (EnemyDropRewrite edit in dropRewrites)
    {
        List<PARAM.Row> matches = npcs.Rows.Where(row => row.ID == edit.NpcParamId).ToList();
        if (matches.Count != 1)
            throw new InvalidDataException(
                $"enemy drop rewrite expected one NpcParam row {edit.NpcParamId}, found {matches.Count}");
        PARAM.Row npcRow = matches[0];
        int actual = Convert.ToInt32(RequireCell(npcRow, edit.DropField).Value);
        if (actual != edit.SourceLotId)
            throw new InvalidDataException(
                $"NpcParam {edit.NpcParamId} {edit.DropField} is {actual}, request says {edit.SourceLotId}");
        if (itemLotIds.Contains(edit.Lot.Id))
            throw new InvalidDataException(
                $"enemy drop lot {edit.Lot.Id} already exists in the input binder");
        // Vanilla ItemLotParam ships 14 duplicated row ids (2902000, 2902010,
        // 2902100, 2902110, 10502950..10502962 even, 11800010, 101542000,
        // 101552150). Requiring exactly one row here refused every seed whose
        // rewritten enemy happened to drop from one of them -- 0.1.0.0 died at
        // launch on 11800010 -- so take the FIRST row in file order instead.
        //
        // That choice is safe, not merely arbitrary. Comparing each duplicate
        // pair in the bundled params (tests/test_enemy_drops.py's
        // test_duplicate_source_lots_are_interchangeable_templates) shows the
        // pairs differ only in `Name` and, for 101542000 and 101552150, in
        // `lotItemId01`/`lotItemNum01`. This template only seeds the new row's
        // shape and defaults: `Name` is overwritten below, every slot 01-08 is
        // cleared and rewritten from the plan, and the non-slot fields the
        // catalog reads (`lotItem_Rarity`) are set from `edit.Lot`. So both
        // duplicates produce a byte-identical output row and first-in-file
        // order is a deterministic, immaterial pick. It also agrees with the
        // rest of the pipeline where it can: tools/build_enemy_drop_catalog.py
        // keys a dict by row id, and the fields it keeps from a source lot are
        // exactly the ones proven identical across every duplicate pair.
        PARAM.Row template = itemLots.Rows.FirstOrDefault(row => row.ID == edit.SourceLotId)
            ?? throw new InvalidDataException(
                $"expected an ItemLotParam row {edit.SourceLotId}, found none");
        var usedSlots = new HashSet<int>();
        foreach (EnemyDropSlot slot in edit.Lot.Slots)
        {
            if (slot.Slot is < 1 or > 8 || !usedSlots.Add(slot.Slot) || slot.BasePoint <= 0)
                throw new InvalidDataException($"enemy drop lot {edit.Lot.Id} has an invalid slot");
            switch (slot.Category)
            {
                case -1:
                    // The explicit "nothing" outcome. Slots 01-08 are ONE
                    // weighted pick, so without it the enemy drops every kill.
                    if (slot.ItemId != 0 || slot.Quantity != 0)
                        throw new InvalidDataException(
                            $"enemy drop lot {edit.Lot.Id} slot {slot.Slot} is a malformed empty slot");
                    break;
                case 4:
                    if (!goodsMaxNum.TryGetValue(slot.ItemId, out int maxNum))
                        throw new InvalidDataException(
                            $"enemy drop lot {edit.Lot.Id} awards unknown goods {slot.ItemId}");
                    if (slot.Quantity < 1 || slot.Quantity > maxNum)
                        throw new InvalidDataException(
                            $"enemy drop lot {edit.Lot.Id} awards {slot.Quantity} of goods "
                            + $"{slot.ItemId}, whose maxNum is {maxNum}");
                    break;
                case 8:
                    if (slot.Quantity != 1 || !gemWitnesses.Contains(slot.ItemId))
                        throw new InvalidDataException(
                            $"enemy drop lot {edit.Lot.Id} awards unwitnessed gem recipe {slot.ItemId}");
                    break;
                default:
                    throw new InvalidDataException(
                        $"enemy drop lot {edit.Lot.Id} uses forbidden category {slot.Category}");
            }
        }
        var lot = new PARAM.Row(template)
        {
            ID = edit.Lot.Id,
            Name = $"AP enemy drop {edit.NpcParamId} {edit.DropField}",
        };
        SetCell(lot, "getItemFlagId", -1);
        SetCell(lot, "cumulateNumFlagId", -1);
        SetCell(lot, "cumulateNumMax", 0);
        SetCell(lot, "lotItem_Rarity", edit.Lot.Rarity);
        for (int slot = 1; slot <= 8; slot++)
        {
            SetCell(lot, $"lotItemCategory{slot:00}", 0);
            SetCell(lot, $"lotItemId{slot:00}", 0);
            SetCell(lot, $"lotItemNum{slot:00}", 0);
            SetCell(lot, $"lotItemBasePoint{slot:00}", 0);
            SetCell(lot, $"cumulateLotPoint{slot:00}", 0);
            SetCell(lot, $"getItemFlagId{slot:00}", 0);
            SetCell(lot, $"enableLuck{slot:00}", 0);
            SetCell(lot, $"cumulateReset{slot:00}", 0);
        }
        foreach (EnemyDropSlot slot in edit.Lot.Slots)
        {
            SetCell(lot, $"lotItemCategory{slot.Slot:00}", slot.Category);
            SetCell(lot, $"lotItemId{slot.Slot:00}", slot.ItemId);
            SetCell(lot, $"lotItemNum{slot.Slot:00}", slot.Quantity);
            SetCell(lot, $"lotItemBasePoint{slot.Slot:00}", slot.BasePoint);
            SetCell(lot, $"enableLuck{slot.Slot:00}", slot.Luck ? 1 : 0);
        }
        itemLots.Rows.Add(lot);
        newDropLots.Add(edit.Lot.Id);
        if (!dropRows.TryGetValue(npcRow.ID, out HashSet<string>? rewriteFields))
            dropRows[npcRow.ID] = rewriteFields = [];
        rewriteFields.Add(edit.DropField);
        SetCell(npcRow, edit.DropField, edit.Lot.Id);
    }
    if (category8Awards.Any(row => row.TokenGoodsId <= 0 || row.ItemLotId <= 0
        || row.GemgenId <= 0 || row.AckFlag <= 0 || row.SourceLotId <= 0)
        || category8Awards.Select(row => row.TokenGoodsId).Distinct().Count() != category8Awards.Count
        || category8Awards.Select(row => row.ItemLotId).Distinct().Count() != category8Awards.Count
        || category8Awards.Select(row => row.AckFlag).Distinct().Count() != category8Awards.Count)
        throw new InvalidDataException("category-8 award table contains invalid or repeated ids");
    foreach (Category8Award award in category8Awards)
    {
        if (goods.Rows.Any(row => row.ID == award.TokenGoodsId)
            || itemLots.Rows.Any(row => row.ID == award.ItemLotId))
            throw new InvalidDataException($"category-8 award ids collide for {award.ItemKey}");
        PARAM.Row sourceLot = itemLots.Rows.Single(row => row.ID == award.SourceLotId);
        // The input binder is the suppressed one, so the source lot witnesses
        // the recipe either as the vanilla category-8 row (unsuppressed build)
        // or as the category-4 placeholder the suppression plan wrote over it.
        // Neither shape is pinned to slot 01: the plan finds the recipe by
        // scanning slots 01-08 (see the `matchingSlots` search above) and
        // rewrites whichever slot held it, and vanilla rows are free to leave
        // earlier slots empty -- ItemLotParam 75002400, the Cathedral Ward
        // Avatar's Beast rune award, has an empty slot 01 (category -1) and
        // keeps its recipe in slot 02. So scan every slot for either shape and
        // refuse only when no slot witnesses one. Matching category 4 in any
        // slot rather than only the slot the plan edited is deliberate: this
        // entry point has no plan and therefore no placeholder goods id, and
        // the rule is no weaker than the shipped one, which accepted a bare
        // category 4 in slot 01. The world's catalog test is what ties
        // source_lot_id to gemgen_id; this is a witness check, not the pin.
        bool vanillaRecipe = false;
        bool suppressedRecipe = false;
        for (int slot = 1; slot <= 8; slot++)
        {
            int sourceCategory = Convert.ToInt32(RequireCell(sourceLot, $"lotItemCategory{slot:00}").Value);
            int sourceItem = Convert.ToInt32(RequireCell(sourceLot, $"lotItemId{slot:00}").Value);
            if (sourceCategory == 8 && sourceItem == award.GemgenId)
                vanillaRecipe = true;
            else if (sourceCategory == 4)
                suppressedRecipe = true;
        }
        if (!vanillaRecipe && !suppressedRecipe)
            throw new InvalidDataException($"{award.ItemKey}: source lot does not witness GemGenParam {award.GemgenId}");
        var lot = new PARAM.Row(sourceLot) { ID = award.ItemLotId, Name = $"AP {award.ItemKey}" };
        RequireCell(lot, "getItemFlagId").Value = -1;
        RequireCell(lot, "lotItemCategory01").Value = (byte)8;
        RequireCell(lot, "lotItemId01").Value = award.GemgenId;
        RequireCell(lot, "lotItemNum01").Value = (byte)1;
        RequireCell(lot, "lotItemBasePoint01").Value = (short)100;
        RequireCell(lot, "cumulateNumFlagId").Value = -1;
        RequireCell(lot, "cumulateNumMax").Value = (byte)0;
        RequireCell(lot, "lotItem_Rarity").Value = (byte)0;
        // A source lot is only a schema/default witness. Some category-8
        // vanilla lots contain additional rewards; carrying those slots into
        // the AP row duplicates unrelated gems/runes (live acceptance caught
        // Communion's source also awarding GemGenParam 123000).
        for (int slot = 1; slot <= 8; slot++)
        {
            RequireCell(lot, $"cumulateLotPoint{slot:00}").Value = (short)0;
            RequireCell(lot, $"getItemFlagId{slot:00}").Value = 0;
            RequireCell(lot, $"enableLuck{slot:00}").Value = (byte)0;
            RequireCell(lot, $"cumulateReset{slot:00}").Value = (byte)0;
            if (slot > 1)
            {
                RequireCell(lot, $"lotItemCategory{slot:00}").Value = (byte)0;
                RequireCell(lot, $"lotItemId{slot:00}").Value = 0;
                RequireCell(lot, $"lotItemNum{slot:00}").Value = (byte)0;
                RequireCell(lot, $"lotItemBasePoint{slot:00}").Value = (short)0;
            }
        }
        itemLots.Rows.Add(lot);
        PARAM.Row pebble = goods.Rows.Single(row => row.ID == 1120);
        var token = new PARAM.Row(pebble) { ID = award.TokenGoodsId, Name = $"AP incoming {award.ItemKey}" };
        RequireCell(token, "maxNum").Value = (byte)99;
        RequireCell(token, "maxRepositoryNum").Value = (short)0;
        RequireCell(token, "isDeposit").Value = (byte)0;
        goods.Rows.Add(token);
    }
    shopFile.Bytes = shops.Write();
    weaponFile.Bytes = weapons.Write();
    npcFile.Bytes = npcs.Write();
    itemLotFile.Bytes = itemLots.Write();
    goodsFile.Bytes = goods.Write();
    Directory.CreateDirectory(Path.GetDirectoryName(outputPath)!);
    game.Write(outputPath);

    BND4 check = BND4.Read(outputPath);
    BinderFile checkedShopFile = RequireSingleFile(check, "ShopLineupParam.param");
    BinderFile checkedWeaponFile = RequireSingleFile(check, "EquipParamWeapon.param");
    BinderFile checkedNpcFile = RequireSingleFile(check, "NpcParam.param");
    BinderFile checkedItemLotFile = RequireSingleFile(check, "ItemLotParam.param");
    BinderFile checkedGoodsFile = RequireSingleFile(check, "EquipParamGoods.param");
    for (int index = 0; index < check.Files.Count; index++)
    {
        BinderFile file = check.Files[index];
        FileState before = originalFiles[index];
        if (file.ID != before.Id || file.Name != before.Name)
            throw new InvalidDataException($"round-trip changed binder identity at index {index}");
        if (file != checkedShopFile && file != checkedWeaponFile && file != checkedNpcFile
            && file != checkedItemLotFile && file != checkedGoodsFile
            && !file.Bytes.SequenceEqual(before.Bytes))
            throw new InvalidDataException($"round-trip changed unrelated binder file {file.Name}");
    }
    PARAM checkedShops = PARAM.Read(checkedShopFile.Bytes);
    checkedShops.ApplyParamdef(shopDefinition);
    if (!checkedShops.Rows.Select(row => row.ID).ToHashSet().SetEquals(
            originalShopRows.Keys.Where(id => !insightRows.ContainsKey(id))))
        throw new InvalidDataException("Insight suppression changed unexpected shop row IDs");
    var startingRows = startingAssignments.Select(pair => pair.First).ToHashSet();
    foreach (PARAM.Row row in checkedShops.Rows)
    {
        var allowed = new HashSet<string>();
        if (startingRows.Contains(row.ID))
            allowed.Add("equipId");
        if (shopRows.Contains(row.ID))
            allowed.Add("qwcId");
        originalShopRows[row.ID].RequireEqualExcept(
            RowState.Capture(row), allowed,
            $"ShopLineupParam row {row.ID}");
    }
    foreach ((int rowId, int equipId) in startingAssignments)
    {
        PARAM.Row row = checkedShops.Rows.Single(candidate => candidate.ID == rowId);
        if (Convert.ToInt32(RequireCell(row, "equipId").Value) != equipId)
            throw new InvalidDataException($"starting row {rowId} did not retain equipId {equipId}");
    }
    if (randomizeShops)
    {
        foreach (PARAM.Row row in checkedShops.Rows.Where(row => shopRows.Contains(row.ID)))
        {
            int originalGate = Convert.ToInt32(originalShopRows[row.ID].Cells["qwcId"]);
            int actualGate = Convert.ToInt32(RequireCell(row, "qwcId").Value);
            if (actualGate != shopPermutation[originalGate])
                throw new InvalidDataException($"shop row {row.ID} did not retain its shuffled gate");
        }
    }
    PARAM checkedWeapons = PARAM.Read(checkedWeaponFile.Bytes);
    checkedWeapons.ApplyParamdef(weaponDefinition);
    foreach (PARAM.Row row in checkedWeapons.Rows)
    {
        originalWeaponRows[row.ID].RequireEqualExcept(
            RowState.Capture(row), requirementRows.Contains(row.ID)
                ? requirementFields.ToHashSet() : new HashSet<string>(),
            $"EquipParamWeapon row {row.ID}");
        if (requirementRows.Contains(row.ID)
            && requirementFields.Any(field => Convert.ToInt32(RequireCell(row, field).Value) != 0))
            throw new InvalidDataException($"weapon row {row.ID} retained a stat requirement");
    }
    PARAM checkedNpcs = PARAM.Read(checkedNpcFile.Bytes);
    checkedNpcs.ApplyParamdef(npcDefinition);
    foreach (PARAM.Row row in checkedNpcs.Rows)
    {
        HashSet<string> allowed = dropRows.GetValueOrDefault(row.ID) ?? [];
        originalNpcRows[row.ID].RequireEqualExcept(
            RowState.Capture(row), allowed, $"NpcParam row {row.ID}");
    }
    foreach (EnemyDropAssignment edit in dropAssignments)
    {
        PARAM.Row row = checkedNpcs.Rows.Single(candidate => candidate.ID == edit.NpcParamId);
        if (Convert.ToInt32(RequireCell(row, edit.DropField).Value) != edit.TargetLotId)
            throw new InvalidDataException(
                $"NpcParam {edit.NpcParamId} did not retain {edit.DropField}={edit.TargetLotId}");
    }
    PARAM checkedLots = PARAM.Read(checkedItemLotFile.Bytes);
    checkedLots.ApplyParamdef(itemLotDefinition);
    // Nothing in this entry point edits a vanilla ItemLotParam row: fixed
    // treasure and the vanilla suppression plan own many of them. Prove that
    // the only difference is exactly the rows this request declared.
    var expectedNewLots = newDropLots
        .Concat(category8Awards.Select(award => award.ItemLotId)).ToList();
    if (checkedLots.Rows.Count != originalLotRows.Count + expectedNewLots.Count)
        throw new InvalidDataException("seed parameter write changed the ItemLotParam row count");
    for (int index = 0; index < originalLotRows.Count; index++)
        originalLotRows[index].RequireEqual(
            RowState.Capture(checkedLots.Rows[index]),
            $"ItemLotParam row {checkedLots.Rows[index].ID}");
    if (!checkedLots.Rows.Skip(originalLotRows.Count).Select(row => row.ID).ToHashSet()
            .SetEquals(expectedNewLots))
        throw new InvalidDataException("seed parameter write changed the ItemLotParam row set");
    foreach (EnemyDropRewrite edit in dropRewrites)
    {
        PARAM.Row lot = checkedLots.Rows.Single(row => row.ID == edit.Lot.Id);
        var declared = edit.Lot.Slots.ToDictionary(slot => slot.Slot);
        if (!CellEquals(lot, "getItemFlagId", -1)
            || !CellEquals(lot, "cumulateNumFlagId", -1)
            || !CellEquals(lot, "cumulateNumMax", 0))
            throw new InvalidDataException(
                $"enemy drop lot {edit.Lot.Id} failed round-trip verification");
        for (int slot = 1; slot <= 8; slot++)
        {
            EnemyDropSlot? want = declared.GetValueOrDefault(slot);
            if (!CellEquals(lot, $"lotItemCategory{slot:00}", want?.Category ?? 0)
                || !CellEquals(lot, $"lotItemId{slot:00}", want?.ItemId ?? 0)
                || !CellEquals(lot, $"lotItemNum{slot:00}", want?.Quantity ?? 0)
                || !CellEquals(lot, $"lotItemBasePoint{slot:00}", want?.BasePoint ?? 0)
                || !CellEquals(lot, $"enableLuck{slot:00}", want is not null && want.Luck ? 1 : 0)
                || !CellEquals(lot, $"cumulateLotPoint{slot:00}", 0)
                || !CellEquals(lot, $"getItemFlagId{slot:00}", 0)
                || !CellEquals(lot, $"cumulateReset{slot:00}", 0))
                throw new InvalidDataException(
                    $"enemy drop lot {edit.Lot.Id} slot {slot} failed round-trip verification");
        }
        PARAM.Row npcRow = checkedNpcs.Rows.Single(row => row.ID == edit.NpcParamId);
        if (Convert.ToInt32(RequireCell(npcRow, edit.DropField).Value) != edit.Lot.Id)
            throw new InvalidDataException(
                $"NpcParam {edit.NpcParamId} did not retain {edit.DropField}={edit.Lot.Id}");
    }
    PARAM checkedGoods = PARAM.Read(checkedGoodsFile.Bytes);
    checkedGoods.ApplyParamdef(goodsDefinition);
    foreach (Category8Award award in category8Awards)
    {
        PARAM.Row lot = checkedLots.Rows.Single(row => row.ID == award.ItemLotId);
        if (Convert.ToInt32(RequireCell(lot, "lotItemCategory01").Value) != 8
            || Convert.ToInt32(RequireCell(lot, "lotItemId01").Value) != award.GemgenId
            || Convert.ToInt32(RequireCell(lot, "lotItemNum01").Value) != 1
            || Convert.ToInt32(RequireCell(lot, "lotItemBasePoint01").Value) != 100
            || Enumerable.Range(2, 7).Any(slot =>
                Convert.ToInt32(RequireCell(lot, $"lotItemCategory{slot:00}").Value) != 0
                || Convert.ToInt32(RequireCell(lot, $"lotItemId{slot:00}").Value) != 0
                || Convert.ToInt32(RequireCell(lot, $"lotItemNum{slot:00}").Value) != 0
                || Convert.ToInt32(RequireCell(lot, $"lotItemBasePoint{slot:00}").Value) != 0)
            || Enumerable.Range(1, 8).Any(slot =>
                Convert.ToInt32(RequireCell(lot, $"cumulateLotPoint{slot:00}").Value) != 0
                || Convert.ToInt32(RequireCell(lot, $"getItemFlagId{slot:00}").Value) != 0
                || Convert.ToInt32(RequireCell(lot, $"enableLuck{slot:00}").Value) != 0
                || Convert.ToInt32(RequireCell(lot, $"cumulateReset{slot:00}").Value) != 0)
            || Convert.ToInt32(RequireCell(lot, "getItemFlagId").Value) != -1
            || Convert.ToInt32(RequireCell(lot, "cumulateNumFlagId").Value) != -1
            || Convert.ToInt32(RequireCell(lot, "cumulateNumMax").Value) != 0
            || Convert.ToInt32(RequireCell(lot, "lotItem_Rarity").Value) != 0)
            throw new InvalidDataException($"{award.ItemKey}: category-8 lot failed round-trip verification");
        PARAM.Row token = checkedGoods.Rows.Single(row => row.ID == award.TokenGoodsId);
        if (Convert.ToInt32(RequireCell(token, "isDeposit").Value) != 0)
            throw new InvalidDataException($"{award.ItemKey}: token remained depositable");
    }
    Console.WriteLine($"starting_weapons={string.Join(',', right)} firearms={string.Join(',', left)} requirement_rows={requirementRows.Count} shop_rows={shopRows.Count} insight_armor_rows_removed={insightRows.Count} enemy_drop_rows={dropRows.Count} enemy_drop_fields={dropAssignments.Count + dropRewrites.Count} enemy_drop_new_lots={newDropLots.Count} output={outputPath}");
}

static BinderFile RequireSingleFile(BND4 binder, string suffix)
{
    List<BinderFile> matches = binder.Files.Where(file =>
        file.Name is not null && file.Name.EndsWith(suffix, StringComparison.OrdinalIgnoreCase)).ToList();
    if (matches.Count != 1)
        throw new InvalidDataException($"expected one binder file ending {suffix}, found {matches.Count}");
    return matches[0];
}

static PARAMDEF ReadMatchingDefinition(BND4 binder, PARAM param)
{
    var candidates = new List<PARAMDEF>();
    foreach (BinderFile file in binder.Files)
    {
        if (file.Name is null || !file.Name.EndsWith(".paramdef", StringComparison.OrdinalIgnoreCase))
            continue;
        PARAMDEF definition = PARAMDEF.Read(file.Bytes);
        if (definition.ParamType == param.ParamType
            && definition.DataVersion == param.ParamdefDataVersion
            && (param.DetectedSize == -1 || definition.GetRowSize() == param.DetectedSize))
            candidates.Add(definition);
    }
    if (candidates.Count != 1)
        throw new InvalidDataException(
            $"expected one matching PARAMDEF for {param.ParamType}, found {candidates.Count}");
    return candidates[0];
}

static PARAM.Cell RequireCell(PARAM.Row row, string name) => row[name]
    ?? throw new InvalidDataException($"ItemLotParam row {row.ID} has no field {name}");

// PARAM cells are strongly typed by their PARAMDEF, and the same logical field
// is a different CLR type in different params (lotItemCategory is a one-byte
// cell whose vanilla "nothing" value reads back as -1 or 255 depending on the
// def's signedness). Write and compare through the cell's own type so a
// rewritten row is byte-identical to what the def says it should be.
static void SetCell(PARAM.Row row, string name, int value)
{
    PARAM.Cell cell = RequireCell(row, name);
    object current = cell.Value;
    object next;
    if (current is byte) next = unchecked((byte)value);
    else if (current is sbyte) next = unchecked((sbyte)value);
    else if (current is ushort) next = unchecked((ushort)value);
    else if (current is short) next = unchecked((short)value);
    else if (current is uint) next = unchecked((uint)value);
    else if (current is int) next = value;
    else throw new InvalidDataException(
        $"unsupported cell type {current.GetType().Name} for {name}");
    cell.Value = next;
}

static bool CellEquals(PARAM.Row row, string name, int value)
{
    object current = RequireCell(row, name).Value;
    if (current is byte cellByte) return cellByte == unchecked((byte)value);
    if (current is sbyte cellSByte) return cellSByte == unchecked((sbyte)value);
    if (current is ushort cellUShort) return cellUShort == unchecked((ushort)value);
    if (current is short cellShort) return cellShort == unchecked((short)value);
    if (current is uint cellUInt) return cellUInt == unchecked((uint)value);
    if (current is int cellInt) return cellInt == value;
    return false;
}

static void VerifyOutput(
    string outputPath,
    PARAMDEF definition,
    PARAMDEF goodsDefinition,
    List<FileState> originalFiles,
    List<RowState> originalRows,
    List<RowState> originalGoodsRows,
    List<Applied> changes,
    List<HunterToolRequirement> hunterTools,
    int placeholderGoods,
    int placeholderQuantity)
{
    BND4 output = BND4.Read(outputPath);
    if (output.Files.Count != originalFiles.Count)
        throw new InvalidDataException("round-trip changed the binder file count");
    BinderFile itemLotFile = RequireSingleFile(output, "ItemLotParam.param");
    BinderFile goodsFile = RequireSingleFile(output, "EquipParamGoods.param");
    for (int index = 0; index < output.Files.Count; index++)
    {
        BinderFile file = output.Files[index];
        FileState before = originalFiles[index];
        if (file.ID != before.Id || file.Name != before.Name)
            throw new InvalidDataException($"round-trip changed binder identity at index {index}");
        if (file != itemLotFile && file != goodsFile && !file.Bytes.SequenceEqual(before.Bytes))
            throw new InvalidDataException($"round-trip changed unrelated binder file {file.Name}");
    }

    PARAM itemLots = PARAM.Read(itemLotFile.Bytes);
    itemLots.ApplyParamdef(definition);
    if (itemLots.Rows.Count != originalRows.Count)
        throw new InvalidDataException("round-trip changed the ItemLotParam row count");
    var changedByLot = changes.ToDictionary(change => change.LotId);
    for (int index = 0; index < itemLots.Rows.Count; index++)
    {
        PARAM.Row row = itemLots.Rows[index];
        RowState before = originalRows[index];
        RowState after = RowState.Capture(row);
        if (!changedByLot.TryGetValue(row.ID, out Applied? change))
        {
            before.RequireEqual(after, $"unplanned row {row.ID}");
            continue;
        }
        string field = $"lotItemId{change.Slot:00}";
        string categoryField = $"lotItemCategory{change.Slot:00}";
        string quantityField = $"lotItemNum{change.Slot:00}";
        before.RequireEqualExcept(
            after, new HashSet<string> { field, categoryField, quantityField },
            $"planned row {row.ID}");
        if (Convert.ToInt32(RequireCell(row, field).Value) != placeholderGoods)
            throw new InvalidDataException($"row {row.ID}: placeholder was not written");
        if (Convert.ToInt32(RequireCell(row, categoryField).Value) != 4)
            throw new InvalidDataException($"row {row.ID}: placeholder category was not written");
        if (Convert.ToInt32(RequireCell(row, quantityField).Value) != placeholderQuantity)
            throw new InvalidDataException($"row {row.ID}: placeholder quantity was not written");
        if (Convert.ToInt32(RequireCell(row, "getItemFlagId").Value) != change.AcquisitionFlag)
            throw new InvalidDataException($"row {row.ID}: acquisition flag changed");
    }

    PARAM goods = PARAM.Read(goodsFile.Bytes);
    goods.ApplyParamdef(goodsDefinition);
    if (goods.Rows.Count != originalGoodsRows.Count)
        throw new InvalidDataException("round-trip changed the EquipParamGoods row count");
    var changedGoods = hunterTools.ToDictionary(tool => tool.GoodsId);
    var requirementFields = new HashSet<string>
        { "properStrength", "properAgility", "properMagic", "properFaith" };
    for (int index = 0; index < goods.Rows.Count; index++)
    {
        PARAM.Row row = goods.Rows[index];
        RowState before = originalGoodsRows[index];
        RowState after = RowState.Capture(row);
        if (!changedGoods.TryGetValue(row.ID, out HunterToolRequirement? tool))
        {
            before.RequireEqual(after, $"unplanned EquipParamGoods row {row.ID}");
            continue;
        }
        before.RequireEqualExcept(after, requirementFields, $"Hunter's Tool row {row.ID}");
        foreach (string field in requirementFields)
            if (Convert.ToInt32(RequireCell(row, field).Value) != 0)
                throw new InvalidDataException($"{tool.Name}: EquipParamGoods {row.ID} retained {field}");
    }
}

static List<HunterToolRequirement> HunterToolRequirements() =>
[
    new(1310, "Empty Phantasm Shell", [0, 0, 0, 15]),
    new(2000, "Augur of Ebrietas", [0, 0, 0, 18]),
    new(2010, "A Call Beyond", [0, 0, 0, 40]),
    new(2020, "Beast Roar", [0, 0, 0, 15]),
    new(2050, "Choir Bell", [0, 0, 0, 15]),
    new(2060, "Old Hunter Bone", [0, 0, 0, 15]),
    new(2070, "Tiny Tonitrus", [0, 0, 0, 25]),
    new(2080, "Executioner's Gloves", [0, 0, 0, 20]),
    new(2110, "Messenger's Gift", [0, 0, 0, 10]),
    new(2120, "Blacksky Eye", [0, 0, 0, 16]),
    new(2130, "Accursed Brew", [0, 0, 0, 30]),
    new(2140, "Madaras Whistle", [0, 0, 18, 0]),
];

sealed record Plan(
    [property: JsonPropertyName("format")] string Format,
    [property: JsonPropertyName("placeholder")] Placeholder Placeholder,
    [property: JsonPropertyName("edits")] List<Edit> Edits);
sealed record Placeholder(
    [property: JsonPropertyName("goods_id")] string GoodsId,
    [property: JsonPropertyName("name")] string Name,
    [property: JsonPropertyName("quantity")] int Quantity);
sealed record Edit(
    [property: JsonPropertyName("item_key")] string ItemKey,
    [property: JsonPropertyName("item_category")] string ItemCategory,
    [property: JsonPropertyName("goods_id")] string GoodsId,
    [property: JsonPropertyName("item_lot_id")] string ItemLotId,
    [property: JsonPropertyName("acquisition_flag")] string AcquisitionFlag);
sealed record Applied(
    string ItemKey, int LotId, int Slot, int ItemCategory, int GoodsId, int AcquisitionFlag);
sealed record HunterToolRequirement(int GoodsId, string Name, int[] OriginalRequirements);
sealed record EnemyDropAssignment(
    [property: JsonPropertyName("npc_param_id")] int NpcParamId,
    [property: JsonPropertyName("drop_field")] string DropField,
    [property: JsonPropertyName("source_lot_id")] int SourceLotId,
    [property: JsonPropertyName("target_lot_id")] int TargetLotId);
sealed record EnemyDropRewrite(
    [property: JsonPropertyName("npc_param_id")] int NpcParamId,
    [property: JsonPropertyName("drop_field")] string DropField,
    [property: JsonPropertyName("source_lot_id")] int SourceLotId,
    [property: JsonPropertyName("lot")] EnemyDropLot Lot);
sealed record EnemyDropLot(
    [property: JsonPropertyName("id")] int Id,
    [property: JsonPropertyName("rarity")] int Rarity,
    [property: JsonPropertyName("slots")] List<EnemyDropSlot> Slots);
sealed record EnemyDropSlot(
    [property: JsonPropertyName("slot")] int Slot,
    [property: JsonPropertyName("category")] int Category,
    [property: JsonPropertyName("item_id")] int ItemId,
    [property: JsonPropertyName("quantity")] int Quantity,
    [property: JsonPropertyName("base_point")] int BasePoint,
    [property: JsonPropertyName("luck")] bool Luck);
sealed record Category8Award(
    [property: JsonPropertyName("item_key")] string ItemKey,
    [property: JsonPropertyName("token_goods_id")] int TokenGoodsId,
    [property: JsonPropertyName("item_lot_id")] int ItemLotId,
    [property: JsonPropertyName("gemgen_id")] int GemgenId,
    [property: JsonPropertyName("ack_flag")] int AckFlag,
    [property: JsonPropertyName("source_lot_id")] int SourceLotId);
sealed record FileState(int Id, string Name, byte[] Bytes);

sealed record RowState(int Id, string? Name, Dictionary<string, object> Cells)
{
    public static RowState Capture(PARAM.Row row) => new(
        row.ID,
        row.Name,
        row.Cells.ToDictionary(cell => cell.Def.InternalName, cell => CopyValue(cell.Value)));

    private static object CopyValue(object value) =>
        value is byte[] bytes ? (byte[])bytes.Clone() : value;

    public void RequireEqual(RowState after, string context) =>
        RequireEqualExcept(after, new HashSet<string>(), context);

    public void RequireEqualExcept(
        RowState after, IReadOnlySet<string> allowedFields, string context)
    {
        if (Id != after.Id)
            throw new InvalidDataException($"{context}: row id changed {Id} -> {after.Id}");
        // PARAM round-tripping normalizes an absent row name to the empty
        // string. Treat those two representations as the same identity while
        // still rejecting every substantive rename.
        if (!string.Equals(Name ?? "", after.Name ?? "", StringComparison.Ordinal))
            throw new InvalidDataException(
                $"{context}: row name changed '{Name ?? "<null>"}' -> '{after.Name ?? "<null>"}'");
        if (!Cells.Keys.ToHashSet().SetEquals(after.Cells.Keys))
        {
            IEnumerable<string> missing = Cells.Keys.Except(after.Cells.Keys);
            IEnumerable<string> added = after.Cells.Keys.Except(Cells.Keys);
            throw new InvalidDataException(
                $"{context}: field set changed (missing: {string.Join(", ", missing)}; "
                + $"added: {string.Join(", ", added)})");
        }
        foreach ((string field, object before) in Cells)
        {
            if (allowedFields.Contains(field))
                continue;
            object value = after.Cells[field];
            bool same = before is byte[] left && value is byte[] right
                ? left.SequenceEqual(right)
                : Equals(before, value);
            if (!same)
                throw new InvalidDataException($"{context}: protected field {field} changed");
        }
    }
}
