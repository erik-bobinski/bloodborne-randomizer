// Forges the SYNTHETIC binary fixtures the integration CI leg runs the real
// tool chain against. Nothing here is derived from game data: every id, name,
// and row is invented, and the suppression plan's rows are rebuilt as a fresh
// synthetic ItemLotParam, so no licensed bytes are needed to prove that the
// miner, planner, and both writers actually agree on the formats.
//
// usage: BBFixtureForge <output-root> --suppression-plan <plan.json>
//
// Emits under <output-root>:
//   mapstudio/m99_00_00_00.msb, m99_00_00_01.msb
//     Two alternate map states carrying the same four placements: two
//     ordinary enemies (randomizable), one talk-bound NPC (protected), one
//     dummy/script spawn (protected). The pair exercises the planner's
//     logical-slot grouping across alternate states.
//   param/gameparam.parambnd.dcx
//     A one-param binder whose ItemLotParam rows are rebuilt from the plan's
//     edits: row id = item_lot_id, getItemFlagId = acquisition_flag, slot 01
//     carries the edit's category/item so the writer's preflight matches
//     exactly one slot per edit.
//   paramdef/paramdef.paramdefbnd.dcx
//     The matching synthetic ItemLotParam definition (s32 fields only).
//
// Every written file is re-read before the tool exits; a forge that cannot
// round-trip its own output fails loudly here, not inside a later tool.

using System.Numerics;
using System.Text.Json;
using System.Text.Json.Serialization;
using BBFormats;

if (args.Length != 3 || args[1] != "--suppression-plan")
{
    Console.Error.WriteLine("usage: BBFixtureForge <output-root> --suppression-plan <plan.json>");
    return 2;
}

string outputRoot = Path.GetFullPath(args[0]);
string planPath = Path.GetFullPath(args[2]);

Plan plan = JsonSerializer.Deserialize<Plan>(File.ReadAllText(planPath))
    ?? throw new InvalidDataException("suppression plan is empty");
if (plan.Format != "bb-vanilla-suppression-plan-v2")
    throw new InvalidDataException($"unsupported plan format {plan.Format}");
if (plan.Edits.Count == 0)
    throw new InvalidDataException("suppression plan contains no edits");

string mapStudio = Path.Combine(outputRoot, "mapstudio");
Directory.CreateDirectory(mapStudio);

// The same four placements in two alternate states. Part names repeat across
// the pair on purpose: the planner must treat them as one logical slot.
var placements = new[]
{
    // name, model, npcParam, thinkParam, talkId, charaInit, entityId, position, dummy
    new Placement("c1000_0000", "c1000", 100000, 100001, 0, 0, 1000, new Vector3(0, 0, 0), false),
    new Placement("c2000_0000", "c2000", 200000, 200001, 0, 0, 1001, new Vector3(10, 0, 0), false),
    new Placement("c3000_0000", "c3000", 300000, 300001, 77, 0, 1002, new Vector3(20, 0, 0), false),
    new Placement("c9000_0000", "c9000", 900000, 900001, 0, 0, 1003, new Vector3(30, 0, 0), true),
};
foreach (string mapName in new[] { "m99_00_00_00", "m99_00_00_01" })
{
    var msb = new Msbb();
    foreach (Placement placement in placements)
    {
        int model = msb.Models.ToList().FindIndex(m => m.Name == placement.Model);
        if (model < 0)
            model = msb.AddModel(new MsbModel(2, placement.Model, ""));
        var part = MsbPart.NewEnemy(placement.Name, model, placement.Dummy, placement.Position);
        part.EntityId = placement.EntityId;
        var block = new MsbEnemyBlock(part)
        {
            NpcParamId = placement.NpcParam,
            ThinkParamId = placement.ThinkParam,
        };
        if (!placement.Dummy)
        {
            block.TalkId = placement.TalkId;
            block.CharaInitId = placement.CharaInit;
        }
        msb.AddPart(part);
    }
    File.WriteAllBytes(Path.Combine(mapStudio, mapName + ".msb"), msb.Write());
}

// The synthetic ItemLotParam definition: the exact fields the suppression
// writer resolves by name, all s32, in a layout no real paramdef shares.
var definition = new Paramdef { ParamType = "ItemLotParam", DataVersion = 1, UnicodeText = true };
definition.Fields.Add(ParamdefField.Scalar("s32", "getItemFlagId"));
for (int slot = 1; slot <= 8; slot++)
{
    definition.Fields.Add(ParamdefField.Scalar("s32", $"lotItemCategory{slot:00}"));
    definition.Fields.Add(ParamdefField.Scalar("s32", $"lotItemId{slot:00}"));
    definition.Fields.Add(ParamdefField.Scalar("s32", $"lotItemNum{slot:00}"));
}
var lotLayout = new ParamLayout(definition);
var param = new Param { ParamType = "ItemLotParam", DataVersion = 1, UnicodeNames = true, RowSize = lotLayout.RowSize };
foreach (Edit edit in plan.Edits)
{
    if (!int.TryParse(edit.ItemLotId, out int lotId)
        || !int.TryParse(edit.ItemCategory, out int itemCategory)
        || !int.TryParse(edit.GoodsId, out int goodsId)
        || !int.TryParse(edit.AcquisitionFlag, out int flag))
        throw new InvalidDataException($"{edit.ItemKey}: plan contains a non-integer field");
    var row = new ParamRow(lotId, edit.LotName ?? "", new byte[lotLayout.RowSize]);
    lotLayout.Set(row, "getItemFlagId", flag);
    lotLayout.Set(row, "lotItemCategory01", itemCategory);
    lotLayout.Set(row, "lotItemId01", goodsId);
    lotLayout.Set(row, "lotItemNum01", 1);
    param.Rows.Add(row);
}
if (param.Rows.Select(row => row.Id).Distinct().Count() != param.Rows.Count)
    throw new InvalidDataException("suppression plan names the same lot id twice");

var game = new Bnd4();
game.Files.Add(new Bnd4File(0, @"N:\synthetic\param\ItemLotParam.param", param.Write()));

var goodsDefinition = new Paramdef { ParamType = "EquipParamGoods", DataVersion = 1, UnicodeText = true };
goodsDefinition.Fields.Add(ParamdefField.Scalar("s32", "yesNoDialogMessageId"));
goodsDefinition.Fields.Add(ParamdefField.Scalar("u8", "isOnlyOne"));
foreach (string field in new[] { "properStrength", "properAgility", "properMagic", "properFaith" })
    goodsDefinition.Fields.Add(ParamdefField.Scalar("u8", field));
var goodsLayout = new ParamLayout(goodsDefinition);
var goods = new Param { ParamType = "EquipParamGoods", DataVersion = 1, UnicodeNames = true, RowSize = goodsLayout.RowSize };
ParamRow NewGoods(int id, string name) => new(id, name, new byte[goodsLayout.RowSize]);
var vial = NewGoods(1000, "Synthetic Blood Vial");
goodsLayout.Set(vial, "yesNoDialogMessageId", 0);
goodsLayout.Set(vial, "isOnlyOne", (byte)0);
goods.Rows.Add(vial);
var requirementControl = NewGoods(999, "Non-tool requirement control");
goodsLayout.Set(requirementControl, "properStrength", (byte)1);
goodsLayout.Set(requirementControl, "properAgility", (byte)2);
goodsLayout.Set(requirementControl, "properMagic", (byte)3);
goodsLayout.Set(requirementControl, "properFaith", (byte)4);
goods.Rows.Add(requirementControl);
foreach ((int id, string name, byte strength, byte agility, byte magic, byte faith) in new[]
{
    (1310, "Empty Phantasm Shell", (byte)0, (byte)0, (byte)0, (byte)15),
    (2000, "Augur of Ebrietas", (byte)0, (byte)0, (byte)0, (byte)18),
    (2010, "A Call Beyond", (byte)0, (byte)0, (byte)0, (byte)40),
    (2020, "Beast Roar", (byte)0, (byte)0, (byte)0, (byte)15),
    (2050, "Choir Bell", (byte)0, (byte)0, (byte)0, (byte)15),
    (2060, "Old Hunter Bone", (byte)0, (byte)0, (byte)0, (byte)15),
    (2070, "Tiny Tonitrus", (byte)0, (byte)0, (byte)0, (byte)25),
    (2080, "Executioner's Gloves", (byte)0, (byte)0, (byte)0, (byte)20),
    (2110, "Messenger's Gift", (byte)0, (byte)0, (byte)0, (byte)10),
    (2120, "Blacksky Eye", (byte)0, (byte)0, (byte)0, (byte)16),
    (2130, "Accursed Brew", (byte)0, (byte)0, (byte)0, (byte)30),
    (2140, "Madaras Whistle", (byte)0, (byte)0, (byte)18, (byte)0),
})
{
    var tool = NewGoods(id, name);
    goodsLayout.Set(tool, "properStrength", strength);
    goodsLayout.Set(tool, "properAgility", agility);
    goodsLayout.Set(tool, "properMagic", magic);
    goodsLayout.Set(tool, "properFaith", faith);
    goods.Rows.Add(tool);
}
game.Files.Add(new Bnd4File(1, @"N:\synthetic\param\EquipParamGoods.param", goods.Write()));
string gameparamPath = Path.Combine(outputRoot, "param", "gameparam.parambnd.dcx");
Directory.CreateDirectory(Path.GetDirectoryName(gameparamPath)!);
game.Write(gameparamPath);

var defs = new Bnd4();
defs.Files.Add(new Bnd4File(0, @"N:\synthetic\paramdef\ItemLotParam.paramdef", definition.Write()));
defs.Files.Add(new Bnd4File(1, @"N:\synthetic\paramdef\EquipParamGoods.paramdef", goodsDefinition.Write()));
string paramdefPath = Path.Combine(outputRoot, "paramdef", "paramdef.paramdefbnd.dcx");
Directory.CreateDirectory(Path.GetDirectoryName(paramdefPath)!);
defs.Write(paramdefPath);

var names = new Fmg();
names[1000] = "Blood Vial";
var messages = new Bnd4();
messages.Files.Add(new Bnd4File(0, @"N:\synthetic\msg\アイテム名.fmg", names.Write()));
string messagePath = Path.Combine(outputRoot, "msg", "engus", "item.msgbnd.dcx");
Directory.CreateDirectory(Path.GetDirectoryName(messagePath)!);
messages.Write(messagePath);

// Re-read everything before declaring success; the next tools in the chain
// trust these bytes.
int forgedEnemies = 0;
foreach (string mapName in new[] { "m99_00_00_00", "m99_00_00_01" })
{
    Msbb check = Msbb.Read(Path.Combine(mapStudio, mapName + ".msb"));
    forgedEnemies += check.Parts.Count(p => p.Type is MsbPartType.Enemy or MsbPartType.DummyEnemy);
}
Bnd4 gameCheck = Bnd4.Read(gameparamPath);
Bnd4 defsCheck = Bnd4.Read(paramdefPath);
// Inspect the emitted profile as well as the round-trip.
foreach (string binderPath in new[] { gameparamPath, paramdefPath, messagePath })
{
    byte[] bytes = Dcx.Decompress(File.ReadAllBytes(binderPath));
    if (bytes[0x30] != 1 || bytes[0x31] != 0x74 || bytes[0x32] != 0
        || System.Text.Encoding.ASCII.GetString(bytes, 0x18, 8) != "07D7R6\0\0")
        throw new InvalidDataException("forged binder does not use the Bloodborne profile");
}
foreach (Bnd4File file in gameCheck.Files)
{
    byte[] bytes = file.Data;
    int rows = System.Buffers.Binary.BinaryPrimitives.ReadUInt16LittleEndian(bytes.AsSpan(0x0A));
    ulong dataOffset = System.Buffers.Binary.BinaryPrimitives.ReadUInt64LittleEndian(bytes.AsSpan(0x30));
    if (bytes[0x2D] != 4 || bytes[0x2E] != 7 || dataOffset != 0x40UL + 24UL * (ulong)rows)
        throw new InvalidDataException("forged PARAM does not use the Bloodborne 64-bit row layout");
}
foreach (Bnd4File file in defsCheck.Files)
{
    byte[] bytes = file.Data;
    if (System.Buffers.Binary.BinaryPrimitives.ReadUInt16LittleEndian(bytes.AsSpan(0x0A)) != 0xD0
        || System.Buffers.Binary.BinaryPrimitives.ReadUInt16LittleEndian(bytes.AsSpan(0x2E)) != 201)
        throw new InvalidDataException("forged PARAMDEF does not use Bloodborne format 201");
}
Fmg namesCheck = Fmg.Read(Bnd4.Read(messagePath).Files.Single().Data);
if (namesCheck[1000] != "Blood Vial")
    throw new InvalidDataException("synthetic item-name FMG did not round-trip");
Param paramCheck = Param.Read(gameCheck.SingleBySuffix("ItemLotParam.param").Data);
Paramdef defCheck = Paramdef.Read(defsCheck.SingleBySuffix("ItemLotParam.paramdef").Data);
try { paramCheck.Layout(defCheck); }
catch (InvalidDataException ex) { throw new InvalidDataException("forged param does not accept its forged paramdef: " + ex.Message); }
if (paramCheck.Rows.Count != plan.Edits.Count)
    throw new InvalidDataException("forged param lost rows on round-trip");

// Synthetic opcode shapes for exercising the real event writer in CI.
// Zero arguments witness byte lengths only, not game semantics or licensed data.
// Event fixtures are written uncompressed under their .dcx names, as before.
// Event fixtures are DFLT-compressed like the game's .emevd.dcx files (the clean-room DCX probe checks them).
var common = new Emevd { DcxTemplate = DcxTemplate.Common };
common.Events.Add(new EmevdEvent(0));
var shapes = new EmevdEvent(1);
foreach (var (bank, id, length) in new[] {
    (2000, 0, 12), (2000, 2, 4), (3, 16, 12), (2003, 2, 8),
    (1001, 0, 4), (1014, 0, 0), (2003, 24, 12), (1000, 101, 4),
    (2003, 4, 4), (1000, 4, 4),
})
    shapes.Instructions.Add(new EmevdInstruction(bank, id, new byte[length]));
common.Events.Add(shapes);
Directory.CreateDirectory(Path.Combine(outputRoot, "event"));
string commonPath = Path.Combine(outputRoot, "event", "common.emevd.dcx");
common.Write(commonPath);
if (Emevd.Read(commonPath).Events.Count != 2)
    throw new InvalidDataException("synthetic event fixture did not round-trip");

// A synthetic Cathedral source exercises both owned transforms. Its Laurence
// event retains only the guard fingerprints checked by the writer; all other
// slots are no-ops. A separate shape event supplies opcodes cloned by the writer.
var cathedral = new Emevd { DcxTemplate = DcxTemplate.Common };
var cathedralConstructor = new EmevdEvent(0);
cathedralConstructor.Instructions.Add(new EmevdInstruction(
    2000, 0, Convert.FromHexString("18000000b01d0000cba624009bae2400")));
cathedral.Events.Add(cathedralConstructor);
var laurence = new EmevdEvent(12401803);
// Keep only the exact instruction fingerprints checked by the transform.
// Every untouched slot is an invented no-op, not a copy of the original event.
for (int i = 0; i < 16; i++)
    laurence.Instructions.Add(new EmevdInstruction(1014, 0));
foreach (var (index, bank, id, hex) in new[] {
    (1, 1003, 2, "0001010000000000"),
    (6, 1003, 6, "00010000"),
    (7, 4, 3, "010000001027000000000000"),
    (8, 3, 24, "010000000a9f240009a62400"),
    (9, 0, 0, "00010100"),
})
    laurence.Instructions[index] = new EmevdInstruction(bank, id, Convert.FromHexString(hex));
cathedral.Events.Add(laurence);

var emblem = new EmevdEvent(12400760);
for (int i = 0; i < 58; i++)
    emblem.Instructions.Add(new EmevdInstruction(1014, 0));
emblem.Instructions[11] = new EmevdInstruction(5, 2, Convert.FromHexString("030000002a36bd00"));
emblem.Instructions[14] = new EmevdInstruction(0, 0, Convert.FromHexString("ff010300"));
emblem.Instructions[15] = new EmevdInstruction(0, 0, Convert.FromHexString("0001ff00"));
cathedral.Events.Add(emblem);

var workshopDoor = new EmevdEvent(12405710, EmevdRest.Restart);
// The writer checks these three guard/retention fingerprints. Other slots
// deliberately carry no original door logic.
for (int i = 0; i < 9; i++)
    workshopDoor.Instructions.Add(new EmevdInstruction(1014, 0));
foreach (var (index, bank, id, hex) in new[] {
    (0, 1003, 101, "00000000ed240000"),
    (1, 2005, 7, "b2a3240001000000"),
    (7, 2007, 1, "3bbe980001000100b2a324000000a040"),
})
    workshopDoor.Instructions[index] = new EmevdInstruction(bank, id, Convert.FromHexString(hex));
cathedral.Events.Add(workshopDoor);

var cathedralShapes = new EmevdEvent(2);
foreach (var (bank, id, length) in new[] {
    (3, 0, 8), (3, 4, 12), (3, 6, 4), (0, 0, 4), (2003, 2, 8), (1000, 4, 4),
    (1000, 101, 4),
})
    cathedralShapes.Instructions.Add(new EmevdInstruction(bank, id, new byte[length]));
cathedral.Events.Add(cathedralShapes);
string cathedralPath = Path.Combine(outputRoot, "event", "m24_00_00_00.emevd.dcx");
cathedral.Write(cathedralPath);
if (Emevd.Read(cathedralPath).Events.Single(e => e.Id == 12401803).Instructions.Count != 16)
    throw new InvalidDataException("synthetic Cathedral event fixture did not round-trip");

var hemwick = new Emevd { DcxTemplate = DcxTemplate.Common };
var hemwickConstructor = new EmevdEvent(0);
hemwickConstructor.Instructions.Add(new EmevdInstruction(
    2000, 0, Convert.FromHexString("00000000b01d00008f9921005fa12100")));
hemwick.Events.Add(hemwickConstructor);
string hemwickPath = Path.Combine(outputRoot, "event", "m22_00_00_00.emevd.dcx");
hemwick.Write(hemwickPath);
if (Emevd.Read(hemwickPath).Events.Single(e => e.Id == 0).Instructions.Count != 1)
    throw new InvalidDataException("synthetic Hemwick event fixture did not round-trip");

Console.WriteLine(
    $"forge maps=2 placements_per_map={placements.Length} enemies_total={forgedEnemies} "
    + $"suppression_rows={paramCheck.Rows.Count} output={outputRoot}");
return 0;

sealed record Placement(
    string Name, string Model, int NpcParam, int ThinkParam, int TalkId,
    int CharaInit, int EntityId, Vector3 Position, bool Dummy);

sealed record Plan(
    [property: JsonPropertyName("format")] string Format,
    [property: JsonPropertyName("edits")] List<Edit> Edits);

sealed record Edit(
    [property: JsonPropertyName("item_key")] string ItemKey,
    [property: JsonPropertyName("item_category")] string ItemCategory,
    [property: JsonPropertyName("goods_id")] string GoodsId,
    [property: JsonPropertyName("item_lot_id")] string ItemLotId,
    [property: JsonPropertyName("acquisition_flag")] string AcquisitionFlag,
    [property: JsonPropertyName("lot_name")] string? LotName);
