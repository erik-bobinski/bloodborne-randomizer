using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using SoulsFormats;

// Synthetic, executable integration tests. No game bytes or external test packages.
string root = Path.Combine(Path.GetTempPath(), "bb-enemy-ai-test-" + Guid.NewGuid().ToString("N"));
Directory.CreateDirectory(root);
int assertions = 0;
void Require(bool value, string message) { assertions++; if (!value) throw new Exception(message); }
void Refused(Action action, string fragment) {
    try { action(); throw new Exception("expected refusal: " + fragment); }
    catch (InvalidDataException ex) { Require(ex.Message.Contains(fragment), ex.Message); }
}

// Matches Lua 5.0's bytecode layout, including nested prototypes. Reads and
// writes exercise GETGLOBAL / SETGLOBAL; the importer never runs the chunks.
byte[] Chunk(string[] writes, string[] reads, byte[]? child = null, bool header = true)
{
    using var stream = new MemoryStream();
    using var w = new BinaryWriter(stream);
    void Str(string? value) {
        if (value == null) { w.Write(0UL); return; }
        var bytes = Encoding.UTF8.GetBytes(value); w.Write((ulong)bytes.Length + 1); w.Write(bytes); w.Write((byte)0);
    }
    if (header) { w.Write(new byte[] {0x1b,0x4c,0x75,0x61,0x50,1,4,8,4,6,8,9,9,8}); w.Write(31415926.53589793); }
    Str(null); w.Write(0); w.Write(new byte[] {0,0,0,2});
    w.Write(0); w.Write(0); w.Write(0); // lines, locals, upvalues
    var names = writes.Concat(reads).Distinct().ToArray();
    w.Write(names.Length);
    foreach (string name in names) { w.Write((byte)4); Str(name); }
    w.Write(child == null ? 0 : 1); if (child != null) w.Write(child);
    w.Write(writes.Length + reads.Length + 1);
    foreach (string name in writes) w.Write((uint)(7 | (Array.IndexOf(names, name) << 6)));
    foreach (string name in reads) w.Write((uint)(5 | (Array.IndexOf(names, name) << 6)));
    w.Write(27U | (1U << 15)); // RETURN, no values
    return stream.ToArray();
}

void Archive(string directory, string name, (string, byte[])[] scripts, LUAINFO.Goal[] goals, string[] globals)
{
    Directory.CreateDirectory(directory);
    var bnd = new BND4 { Compression = new DCX.DcxEdgeCompressionInfo(), Version = "TESTAI01" };
    for (int i = 0; i < scripts.Length; i++)
        bnd.Files.Add(new BinderFile(Binder.FileFlags.Flag1, 1000 + i, "N:\\synthetic\\" + scripts[i].Item1, scripts[i].Item2));
    var info = new LUAINFO(false, true) { Goals = goals.ToList() };
    var gnl = new LUAGNL(false, true) { Globals = globals.ToList() };
    bnd.Files.Add(new BinderFile(Binder.FileFlags.Flag1, 1000000, "N:\\synthetic\\map.luagnl", gnl.Write()));
    bnd.Files.Add(new BinderFile(Binder.FileFlags.Flag1, 1000001, "N:\\synthetic\\map.luainfo", info.Write()));
    bnd.Write(Path.Combine(directory, name + ".luabnd.dcx"));
}

try
{
    string scriptRoot = Path.Combine(root, "scripts");
    var shared = Chunk(["Common_Logic"], []);
    Archive(scriptRoot, "aicommon", [("010000_logic.lua", shared)],
        [new(10000, "Common_Logic", false, true, "Common_Interrupt")], ["Common_Logic"]);
    var original = Chunk(["OriginalBattle_Activate"], []);
    Archive(scriptRoot, "m99_00_00_00", [("800000_battle.lua", original)],
        [new(800000, "OriginalBattle", true, false)], ["OriginalBattle_Activate"]);
    var battle = Chunk(["DonorBattle_Activate", "DonorBattle_Interupt"], ["Helper", "GOAL_ChildBattle"]);
    var logic = Chunk(["Donor_Logic", "Donor_Interupt"], []);
    var helper = Chunk(["Helper"], []);
    var child = Chunk(["ChildBattle_Activate"], []);
    Archive(scriptRoot, "m98_00_00_00", [
        ("900000_battle.lua", battle), ("900000_logic.lua", logic), ("helper.lua", helper), ("900001_battle.lua", child)],
        [new(900000, "DonorBattle", true, false), new(900000, "Donor_Logic", false, true, "Donor_Interupt"),
         new(900001, "ChildBattle", true, false)],
        ["DonorBattle_Activate", "DonorBattle_Interupt", "Donor_Logic", "Donor_Interupt", "Helper", "ChildBattle_Activate"]);

    var def = new PARAMDEF {ParamType = "NPC_THINK_PARAM_ST", DataVersion = 1, Unicode = true};
    foreach (string name in new[] {"logicId", "battleGoalID", "goalID_ToCaution", "goalID_ToFind", "goalID_ToInterest"})
        def.Fields.Add(new PARAMDEF.Field(def, PARAMDEF.DefType.s32, name));
    var think = new PARAM {ParamType = def.ParamType, ParamdefDataVersion = 1, Rows = []};
    think.ApplyParamdef(def);
    var row = new PARAM.Row(42, "synthetic donor", def);
    foreach (var cell in row.Cells) cell.Value = cell.Def.InternalName is "logicId" or "battleGoalID" ? 900000 : 0;
    think.Rows.Add(row);
    var game = new BND4 {Compression = new DCX.DcxEdgeCompressionInfo()};
    game.Files.Add(new BinderFile(Binder.FileFlags.Flag1, 0, "NpcThinkParam.param", think.Write()));
    var defs = new BND4 {Compression = new DCX.DcxEdgeCompressionInfo()};
    defs.Files.Add(new BinderFile(Binder.FileFlags.Flag1, 0, "NpcThinkParam.paramdef", def.Write()));
    string gamePath = Path.Combine(root, "game.dcx"), defsPath = Path.Combine(root, "defs.dcx");
    game.Write(gamePath); defs.Write(defsPath);
    string plan = Path.Combine(root, "plan.json");
    void Plan(int thinkId = 42) => File.WriteAllText(plan, JsonSerializer.Serialize(new {
        format = "bb-enemizer-plan-v2", dry_run = true, swaps = new[] {new {
            logical_key = "m99_00_00_00:c1000_0000",
            destination_keys = new[] {"m99_00_00_00.msb:c1000_0000", "m99_00_00_01.msb:c1000_0000"},
            target = new {model_name = "c9000", npc_param_id = 11, think_param_id = thinkId, chara_init_id = 0},
        }}
    }));
    Plan();
    var sourceHashes = Directory.GetFiles(scriptRoot).ToDictionary(p => Path.GetFileName(p), File.ReadAllBytes);
    string output = Path.Combine(root, "output");
    Require(AiTransplant.Run(plan, gamePath, defsPath, scriptRoot, output, true) == 0, "apply");
    var result = BND4.Read(Path.Combine(output, "m99_00_00_00.luabnd.dcx"));
    Require(Directory.GetFiles(output).Length == 1, "alternate states share one binder");
    Require(result.Files.Count == 7, "imports battle, logic, helper, child plus original and metadata");
    Require(result.Files.Select(f => f.ID).Distinct().Count() == result.Files.Count, "unique IDs despite donor collisions");
    Require(result.Files.Where(f => f.Name.EndsWith(".lua")).Select(f => f.ID)
        .SequenceEqual(new[] {1000, 1001, 1002, 1003, 1004}), "imported scripts continue authored AI ID range in file order");
    Require(result.Files.Single(f => f.Name.EndsWith("800000_battle.lua")).Bytes.SequenceEqual(original), "original unchanged");
    Require(result.Files.Single(f => f.Name.EndsWith("900000_battle.lua")).Bytes.SequenceEqual(battle), "donor unchanged");
    var info = LUAINFO.Read(result.Files.Single(f => f.Name.EndsWith(".luainfo")).Bytes);
    Require(info.Goals.Count(g => g.ID == 900000) == 2, "logic and battle with same numeric ID both registered");
    Require(info.Goals.Any(g => g.ID == 900001), "subgoal registered");
    var globals = LUAGNL.Read(result.Files.Single(f => f.Name.EndsWith(".luagnl")).Bytes).Globals;
    Require(globals.Contains("Helper") && globals.Contains("Donor_Interupt"), "global/helper/interrupt registration");
    foreach (var (name, bytes) in sourceHashes) Require(File.ReadAllBytes(Path.Combine(scriptRoot, name!)).SequenceEqual(bytes), "source untouched");
    string second = Path.Combine(root, "second");
    AiTransplant.Run(plan, gamePath, defsPath, scriptRoot, second, true);
    Require(File.ReadAllBytes(Path.Combine(output, "m99_00_00_00.luabnd.dcx"))
        .SequenceEqual(File.ReadAllBytes(Path.Combine(second, "m99_00_00_00.luabnd.dcx"))), "deterministic output");
    string audit = Path.Combine(root, "audit.json");
    AiTransplant.Run(plan, gamePath, defsPath, scriptRoot, audit, false);
    Require(File.Exists(audit) && !Directory.Exists(audit), "audit only emits report");
    using (var receipt = JsonDocument.Parse(File.ReadAllText(audit))) {
        Require(!receipt.RootElement.GetProperty("dependency_audit").GetProperty("npc_param_present").GetBoolean(),
            "missing optional NPC audit input is explicit");
        Require(receipt.RootElement.GetProperty("dependency_audit").GetProperty("actors")[0]
            .GetProperty("status").GetString() == "npc_param_unavailable", "missing NPC differs from zero default");
        var requirements = receipt.RootElement.GetProperty("think_parameters")[0];
        Require(requirements.GetProperty("think_param_id").GetInt32() == 42, "receipt retains Think row ID");
        Require(requirements.GetProperty("goals").EnumerateArray().All(g => g.GetProperty("id").GetInt32() == 900000),
            "receipt records actual goal IDs rather than assuming Think ID");
        Require(requirements.GetProperty("goals").GetArrayLength() == 2, "receipt preserves same-number logic and battle");
    }

    AiDependencyAuditTests.Run(root, gamePath, defsPath, scriptRoot, plan, Chunk, Archive);

    JsonObject BossThinkZeroPlan()
    {
        object Archetype(string model, int npc, int thinkId) => new {
            model_name = model, npc_param_id = npc, think_param_id = thinkId, chara_init_id = 0,
        };
        object Provenance(char part, char? anchor = null) => anchor is null
            ? new {format = "bb-boss-actor-pin-v1", part_sha256 = new string(part, 64)}
            : new {format = "bb-boss-actor-pin-v1", part_sha256 = new string(part, 64),
                anchor_sha256 = new string(anchor.Value, 64)};
        object Initialization() => new {talk_id = 0, unk_t18 = -1, init_anim_id = -1, damage_anim_id = -1};
        object Primary(string sourceMap, string destinationMap, int destinationEntity, char pin) => new {
            source_map = sourceMap, source_part = "c5070_0000", source_entity_id = 5070800,
            source_archetype = Archetype("c5070", 507000, 0), source_provenance = Provenance(pin),
            source_initialization = Initialization(), destination_map = destinationMap,
            destination_part = "c1000_0000", destination_entity_id = destinationEntity,
        };
        object Addition(string sourcePart, int sourceEntity, string model, int npc, int thinkId,
            string destinationPart, int destinationEntity, char pin, char anchor) => new {
            source_map = "m98_00_00_00", source_part = sourcePart, source_entity_id = sourceEntity,
            source_anchor_part = "c5070_0000", source_archetype = Archetype(model, npc, thinkId),
            source_provenance = Provenance(pin, anchor), source_initialization = Initialization(),
            destination_map = "m99_00_00_00", destination_anchor_part = "c1000_0000",
            destination_part = destinationPart, destination_entity_id = destinationEntity,
        };
        string json = JsonSerializer.Serialize(new {
            format = "bb-enemizer-plan-v2", dry_run = true, swaps = new[] {new {
                logical_key = "m99_00_00_00:c1000_0000",
                destination_keys = new[] {"m99_00_00_00.msb:c1000_0000", "m99_00_00_01.msb:c1000_0000"},
                // Scaling rewrites target.npc_param_id. The source-pinned unscaled
                // archetype remains the authority for the no-AI classification.
                target = new {model_name = "c5070", npc_param_id = 6000000, think_param_id = 0, chara_init_id = 0},
                unscaled_target = Archetype("c5070", 507000, 0),
            }},
            boss_actor_initializations = new[] {
                Primary("m98_00_00_00", "m99_00_00_00", 9900800, 'a'),
                Primary("m98_00_00_01", "m99_00_00_01", 9900800, 'b'),
            },
            boss_actor_additions = new[] {
                Addition("c5071_0000", 5071800, "c5071", 507100, 0, "c5071_body", 9900801, 'c', 'd'),
                Addition("c5071_0001", 5071801, "c5071", 507100, 0, "c5071_proxy", 9900802, 'e', 'f'),
                Addition("c5072_0000", 5072800, "c5072", 507200, 42, "c5072_controller", 9900803, '1', '2'),
            },
        });
        return JsonNode.Parse(json)!.AsObject();
    }
    void Save(JsonObject value) => File.WriteAllText(plan, value.ToJsonString());

    Plan(0);
    string ordinaryZero = Path.Combine(root, "ordinary-zero");
    Refused(() => AiTransplant.Run(plan, gamePath, defsPath, scriptRoot, ordinaryZero, true),
        "missing NpcThinkParam 0");
    Require(!Directory.Exists(ordinaryZero), "ordinary swaps cannot exempt a missing ThinkParam 0");
    Refused(() => AiTransplant.Run(plan, gamePath, defsPath, scriptRoot, ordinaryZero, true, bossPrepared: true),
        "source-pinned boss_actor_initializations");

    var noAiPlan = BossThinkZeroPlan();
    noAiPlan["boss_actor_initializations"]!.AsArray().RemoveAt(1); Save(noAiPlan);
    Refused(() => AiTransplant.Run(plan, gamePath, defsPath, scriptRoot, ordinaryZero, true, bossPrepared: true),
        "every physical destination");
    noAiPlan = BossThinkZeroPlan();
    noAiPlan["boss_actor_initializations"]![0]!["source_archetype"]!["npc_param_id"] = 507001; Save(noAiPlan);
    Refused(() => AiTransplant.Run(plan, gamePath, defsPath, scriptRoot, ordinaryZero, true, bossPrepared: true),
        "source archetype does not match logical swap");
    noAiPlan = BossThinkZeroPlan();
    noAiPlan["boss_actor_additions"]![0]!.AsObject().Remove("source_initialization"); Save(noAiPlan);
    Refused(() => AiTransplant.Run(plan, gamePath, defsPath, scriptRoot, ordinaryZero, true, bossPrepared: true),
        "requires source_initialization");
    noAiPlan = BossThinkZeroPlan();
    noAiPlan["boss_actor_additions"]![0]!["source_provenance"]!["anchor_sha256"] = new string('A', 64); Save(noAiPlan);
    Refused(() => AiTransplant.Run(plan, gamePath, defsPath, scriptRoot, ordinaryZero, true, bossPrepared: true),
        "lowercase SHA256 anchor_sha256");

    noAiPlan = BossThinkZeroPlan(); Save(noAiPlan);
    string bossAiOutput = Path.Combine(root, "boss-no-ai");
    AiTransplant.Run(plan, gamePath, defsPath, scriptRoot, bossAiOutput, true, bossPrepared: true);
    var bossAi = BND4.Read(Path.Combine(bossAiOutput, "m99_00_00_00.luabnd.dcx"));
    Require(bossAi.Files.Any(f => f.Name.EndsWith("900000_battle.lua")), "nonzero controller imports battle goal");
    Require(bossAi.Files.Any(f => f.Name.EndsWith("900000_logic.lua")), "nonzero controller imports logic goal");
    Require(bossAi.Files.Any(f => f.Name.EndsWith("helper.lua")), "nonzero controller preserves helper closure");
    Require(bossAi.Files.Any(f => f.Name.EndsWith("900001_battle.lua")), "nonzero controller preserves subgoal closure");
    using (var receipt = JsonDocument.Parse(File.ReadAllText(bossAiOutput + ".json"))) {
        var thinkParameters = receipt.RootElement.GetProperty("think_parameters");
        Require(thinkParameters.GetArrayLength() == 1
            && thinkParameters[0].GetProperty("think_param_id").GetInt32() == 42,
            "receipt retains nonzero controller ThinkParam closure");
        var auditedActors = receipt.RootElement.GetProperty("dependency_audit").GetProperty("actors");
        Require(auditedActors.GetArrayLength() == 5 && auditedActors.EnumerateArray()
            .Count(a => a.GetProperty("role").GetString() == "helper") == 3, "audit includes primary and helper actors even for Think 0");
        var exemptions = receipt.RootElement.GetProperty("no_ai_exemptions");
        Require(exemptions.GetArrayLength() == 4, "receipt records every source-pinned no-AI physical actor");
        Require(exemptions.EnumerateArray().Count(e => e.GetProperty("role").GetString() == "primary") == 2,
            "receipt records both primary physical states");
        Require(exemptions.EnumerateArray().Count(e => e.GetProperty("role").GetString() == "helper") == 2,
            "receipt records body and offstage proxy exemptions");
        Require(exemptions.EnumerateArray().All(e => e.GetProperty("think_param_id").GetInt32() == 0
            && e.GetProperty("part_sha256").GetString()!.Length == 64),
            "receipt identifies pinned ThinkParam 0 actors without fabricated row 0");
        Require(exemptions.EnumerateArray().Where(e => e.GetProperty("role").GetString() == "helper")
            .All(e => e.GetProperty("anchor_sha256").GetString()!.Length == 64),
            "receipt retains helper anchor provenance");
    }
    Plan();
    IndependentNativeStagesTests.Run();
    BossTests.Run();
    MapTransplantTests.Run();
    BossEncounterTests.Run();
    BossActorTests.Run();
    ProvenanceFingerprintTests.Run();
    BossRegionTests.Run();
    BossObjectTests.Run();
    BossSfxTests.Run();
    FfxBundleTests.Run();
    FfxPreflightTests.Run();
    CharacterFfxRequirementTests.Run();
    CharacterFfxBankRequirementTests.Run();
    ChaliceInfrastructureTests.Run();
    BossExternalReferenceTests.Run();
    ScalingTests.Run(root, gamePath, defsPath, scriptRoot);
    WakeupFallbackTests.Run();
    // A destination may contain the donor bytes but omit their registrations.
    // Reusing that chunk must still import metadata and the helper/subgoal closure.
    Archive(scriptRoot, "m99_00_00_00", [("800000_battle.lua", original), ("900000_battle.lua", battle)],
        [new(800000, "OriginalBattle", true, false)], ["OriginalBattle_Activate"]);
    string metadataRepair = Path.Combine(root, "metadata-repair");
    AiTransplant.Run(plan, gamePath, defsPath, scriptRoot, metadataRepair, true);
    var repaired = BND4.Read(Path.Combine(metadataRepair, "m99_00_00_00.luabnd.dcx"));
    Require(repaired.Files.Count(f => f.Name.EndsWith("900000_battle.lua")) == 1, "reuse existing donor chunk");
    Require(LUAINFO.Read(repaired.Files.Single(f => f.Name.EndsWith(".luainfo")).Bytes)
        .Goals.Any(g => g.Name == "DonorBattle"), "repair registration for existing chunk");
    // Even an already registered root needs its transitive helper/subgoal closure.
    Archive(scriptRoot, "m99_00_00_00", [("900000_battle.lua", battle), ("900000_logic.lua", logic)],
        [new(900000, "DonorBattle", true, false), new(900000, "Donor_Logic", false, true, "Donor_Interupt")],
        ["DonorBattle_Activate", "Donor_Logic"]);
    string closureRepair = Path.Combine(root, "closure-repair");
    AiTransplant.Run(plan, gamePath, defsPath, scriptRoot, closureRepair, true);
    var closure = BND4.Read(Path.Combine(closureRepair, "m99_00_00_00.luabnd.dcx"));
    Require(closure.Files.Any(f => f.Name.EndsWith("helper.lua")), "registered root imports missing helper");
    Require(closure.Files.Any(f => f.Name.EndsWith("900001_battle.lua")), "registered root imports subgoal");
    Archive(scriptRoot, "m99_00_00_00", [("800000_battle.lua", original),
        ("helper.lua", Chunk(["Helper", "DifferentImplementation"], []))],
        [new(800000, "OriginalBattle", true, false)], ["OriginalBattle_Activate", "Helper"]);
    string helperConflict = Path.Combine(root, "helper-conflict");
    Refused(() => AiTransplant.Run(plan, gamePath, defsPath, scriptRoot, helperConflict, true), "conflicting AI helper");
    Require(!Directory.Exists(helperConflict), "helper conflict refuses before writing output");
    // Registered subgoals must still have executable chunks; existing helper
    // chunks must be traversed and cycles must terminate.
    var cyclicHelper = Chunk(["Helper"], ["Leaf"]);
    var leafHelper = Chunk(["Leaf"], ["Helper"]);
    Archive(scriptRoot, "m98_00_00_00", [("900000_battle.lua", battle), ("900000_logic.lua", logic),
        ("helper.lua", cyclicHelper), ("leaf.lua", leafHelper), ("900001_battle.lua", child)],
        [new(900000, "DonorBattle", true, false), new(900000, "Donor_Logic", false, true, "Donor_Interupt"),
         new(900001, "ChildBattle", true, false)], ["Helper", "Leaf", "ChildBattle_Activate"]);
    Archive(scriptRoot, "m99_00_00_00", [("800000_battle.lua", original), ("helper.lua", cyclicHelper)],
        [new(800000, "OriginalBattle", true, false), new(900001, "ChildBattle", true, false)],
        ["OriginalBattle_Activate", "Helper"]);
    string recursiveRepair = Path.Combine(root, "recursive-repair");
    AiTransplant.Run(plan, gamePath, defsPath, scriptRoot, recursiveRepair, true);
    var recursive = BND4.Read(Path.Combine(recursiveRepair, "m99_00_00_00.luabnd.dcx"));
    Require(recursive.Files.Count(f => f.Name.EndsWith("helper.lua")) == 1, "cyclic helper reused once");
    Require(recursive.Files.Any(f => f.Name.EndsWith("leaf.lua")), "retained helper imports transitive dependency");
    Require(recursive.Files.Any(f => f.Name.EndsWith("900001_battle.lua")), "registration alone cannot satisfy subgoal");
    foreach (var (name, bytes) in sourceHashes) File.WriteAllBytes(Path.Combine(scriptRoot, name!), bytes);
    Archive(scriptRoot, "m99_00_00_00", [("800000_battle.lua", original)],
        [new(800000, "OriginalBattle", true, false)], ["OriginalBattle_Activate"]);
    Plan(999);
    string failure = Path.Combine(root, "failure");
    Refused(() => AiTransplant.Run(plan, gamePath, defsPath, scriptRoot, failure, true), "missing NpcThinkParam");
    Require(!Directory.Exists(failure), "preflight creates no output on missing think row");
    Plan();
    Refused(() => AiTransplant.Run(plan, gamePath, defsPath, scriptRoot, Path.Combine(scriptRoot, "nested"), true), "outside");
    Archive(scriptRoot, "m97_00_00_00", [("900000_battle.lua", Chunk(["ConflictBattle_Activate"], []))],
        [new(900000, "ConflictBattle", true, false)], ["ConflictBattle_Activate"]);
    Refused(() => AiTransplant.Run(plan, gamePath, defsPath, scriptRoot, failure, true), "ambiguous");
    Require(!Directory.Exists(failure), "preflight creates no output on ambiguity");
    byte[] unsupported = (byte[])battle.Clone(); unsupported[4] = 0x51;
    Refused(() => Lua50.Read(unsupported), "unsupported");
    Refused(() => Lua50.Read(battle.Concat(new byte[] {0}).ToArray()), "trailing");
    var nested = Lua50.Read(Chunk(["Top"], [], Chunk(["Scratch"], ["Dependency"], header:false)));
    Require(nested.Reads.Contains("Dependency") && nested.Writes.Contains("Scratch"), "nested symbols inspected");
    Require(nested.Definitions.SetEquals(["Top"]), "runtime scratch writes are not initialization providers");
    Console.WriteLine($"PASS: {assertions} enemy AI integration assertions");
}
finally
{
    // The freshly created, fixed-prefix temporary directory is the only target.
    if (Path.GetDirectoryName(root) != Path.GetTempPath().TrimEnd(Path.DirectorySeparatorChar)
        || !Path.GetFileName(root).StartsWith("bb-enemy-ai-test-")) throw new Exception("unsafe cleanup path");
    Directory.Delete(root, true);
}
