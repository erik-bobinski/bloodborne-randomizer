using System.Text.Json;
using System.Text.Json.Nodes;
using BBFormats;

internal static class AiDependencyAuditTests
{
    internal static void Run(string root, string originalGame, string originalDefs, string originalScripts, string plan,
        Func<string[], string[], byte[]?, bool, byte[]> chunk,
        Action<string, string, (string, byte[])[], LuaGoal[], string[]> archive)
    {
        int assertions = 0;
        void Check(bool value, string message) { assertions++; if (!value) throw new Exception(message); }
        string directory = Path.Combine(root, "dependency-audit");
        Directory.CreateDirectory(directory);
        var game = Bnd4.Read(originalGame);
        var defs = Bnd4.Read(originalDefs);
        var npcDef = Syn.Def("NPC_PARAM_ST", "aiThinkId");
        var npc = Syn.Table(npcDef);
        var npcRow = Syn.Row(npc, 11, "test NPC default");
        npcRow["aiThinkId"] = 43;
        npc.Rows.Add(npcRow);
        game.Files.Add(new Bnd4File(1, "NpcParam.param", npc.Write()));
        defs.Files.Add(new Bnd4File(1, "NpcParam.paramdef", npcDef.Write()));
        var thinkDef = Paramdef.Read(defs.Files[0].Data);
        var think = Param.Read(game.Files[0].Data);
        think.Bind(thinkDef);
        var defaultRow = Syn.Row(think, 43, "default distinct from placement");
        defaultRow["battleGoalID"] = 910000;
        defaultRow["goalID_ToFind"] = 910000;
        think.Rows.Add(defaultRow);
        game.Files[0].Data = think.Write();
        string gamePath = Path.Combine(directory, "game.dcx"), defsPath = Path.Combine(directory, "defs.dcx");
        game.Write(gamePath); defs.Write(defsPath);
        var definitions = defs.Files.Select(f => Paramdef.Read(f.Data)).ToList();
        JsonObject planNode = JsonNode.Parse(File.ReadAllText(plan))!.AsObject();
        JsonElement Receipt() {
            using var doc = JsonDocument.Parse(planNode.ToJsonString());
            return JsonSerializer.SerializeToElement(AiDependencyAudit.Build(doc.RootElement, game, definitions,
                (_, _, _, _) => false, (_, _) => []), new JsonSerializerOptions { PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower });
        }
        JsonElement Actor() => Receipt().GetProperty("actors")[0];
        Check(Receipt().GetProperty("actors").GetArrayLength() == 2, "audit covers physical world states");
        Check(Actor().GetProperty("default_think_param_id").GetInt32() == 43, "reads actual NPC default");
        Check(Actor().GetProperty("goals").GetArrayLength() == 2, "accounts for each referencing goal field");
        Check(Actor().GetProperty("differs_from_placement").GetBoolean(), "marks distinct default");
        Check(!Receipt().GetProperty("defaults_imported").GetBoolean(), "default audit makes no import claim");
        planNode["swaps"]![0]!["target"]!["npc_param_id"] = 6000000;
        planNode["swaps"]![0]!["unscaled_target"] = new JsonObject { ["npc_param_id"] = 11 };
        Check(Actor().GetProperty("lookup_basis").GetString() == "unscaled_target_effective_row_not_in_input",
            "scaled lookup explicitly reports source-only evidence");
        Check(Actor().GetProperty("npc_param_id").GetInt32() == 6000000
            && Actor().GetProperty("lookup_npc_param_id").GetInt32() == 11, "retains effective and source NPC IDs");
        planNode["swaps"]![0]!.AsObject().Remove("unscaled_target");
        Check(Actor().GetProperty("status").GetString() == "npc_row_missing", "missing NPC differs from zero default");
        planNode["swaps"]![0]!["target"]!["npc_param_id"] = 11;
        npcRow["aiThinkId"] = 0; game.Files[1].Data = npc.Write();
        Check(Actor().GetProperty("status").GetString() == "nonpositive_default", "zero default explicit");
        npcRow["aiThinkId"] = 999; game.Files[1].Data = npc.Write();
        Check(Actor().GetProperty("status").GetString() == "default_think_row_missing", "missing Think row is diagnostic");
        npc.Rows.Add(npcRow.Clone(11, npcRow.Name));
        npc.Rows[^1]["aiThinkId"] = 43; game.Files[1].Data = npc.Write();
        Check(Actor().GetProperty("status").GetString() == "ambiguous_ai_think_id", "duplicate NPC field disagreement explicit");
        npc.Rows.RemoveAt(npc.Rows.Count - 1); npcRow["aiThinkId"] = 43;
        game.Files[1].Data = npc.Write(); game.Write(gamePath);

        var ambiguousThink = defaultRow.Clone(43, defaultRow.Name);
        ambiguousThink["battleGoalID"] = 910001;
        think.Rows.Add(ambiguousThink); game.Files[0].Data = think.Write();
        Check(Actor().GetProperty("status").GetString() == "ambiguous_default_goal_fields",
            "duplicate default Think goal disagreement is diagnostic");
        think.Rows.RemoveAt(think.Rows.Count - 1); game.Files[0].Data = think.Write(); game.Write(gamePath);

        string scripts = Path.Combine(directory, "scripts");
        Directory.CreateDirectory(scripts);
        foreach (string file in Directory.GetFiles(originalScripts)) File.Copy(file, Path.Combine(scripts, Path.GetFileName(file)));
        var original = chunk(["OriginalBattle_Activate"], [], null, true);
        var differentHelper = chunk(["Helper", "OtherHelperCode"], [], null, true);
        var collision = chunk(["DonorBattle_Activate"], [], null, true);
        archive(scripts, "m99_00_00_00", [("800000_battle.lua", original), ("identical-alias.lua", original),
            ("other-helper.lua", differentHelper), ("different-battle.lua", collision)],
            [new(800000, "OriginalBattle", true, false)], ["OriginalBattle_Activate", "Helper"]);
        archive(scripts, "m97_00_00_00", [("910000_battle.lua", chunk(["DefaultBattle_Activate"], [], null, true))],
            [new(910000, "DefaultBattle", true, false)], ["DefaultBattle_Activate"]);
        string output = Path.Combine(directory, "output");
        AiTransplant.Run(plan, gamePath, defsPath, scripts, output, true);
        using var receipt = JsonDocument.Parse(File.ReadAllText(output + ".json"));
        var map = receipt.RootElement.GetProperty("maps")[0];
        var collisions = map.GetProperty("top_level_definition_collisions");
        Check(collisions.GetArrayLength() >= 2, "nonempty cross-file collision witness");
        var identical = collisions.EnumerateArray().Single(c => c.GetProperty("symbol").GetString() == "OriginalBattle_Activate");
        Check(identical.GetProperty("classification").GetString() == "byte_identical_chunks"
            && identical.GetProperty("present_before").GetBoolean(), "identical preexisting chunks distinguished");
        var imported = collisions.EnumerateArray().Single(c => c.GetProperty("symbol").GetString() == "DonorBattle_Activate");
        Check(imported.GetProperty("includes_import").GetBoolean() && !imported.GetProperty("present_before").GetBoolean(),
            "new collision marks imported contribution");
        Check(imported.GetProperty("providers").EnumerateArray().All(p => p.GetProperty("sha256").GetString()!.Length == 64
            && p.GetProperty("binder_file_index").GetInt32() >= 0), "collision providers include hashes and file positions");
        Check(map.GetProperty("helper_substitutions").GetArrayLength() == 1, "different cross-file helper provider is actionable");
        var actor = receipt.RootElement.GetProperty("dependency_audit").GetProperty("actors")[0];
        var goal = actor.GetProperty("goals")[0];
        Check(!goal.GetProperty("available_after").GetBoolean(), "default goal missing after primary imports remains visible");
        Check(goal.GetProperty("authored_candidates")[0].GetProperty("registered").GetBoolean(), "missing default reports concrete authored candidate");
        Check(!Bnd4.Read(Path.Combine(output, "m99_00_00_00.luabnd.dcx")).Files.Any(f => f.Name.EndsWith("910000_battle.lua")),
            "audit does not blindly import default");
        // A source-pinned no-AI helper can have no supplied map binder.
        // Common default goals are still provably present in the input context.
        var commonDefault = Syn.Row(think, 44, "common default");
        commonDefault["logicId"] = 10000;
        think.Rows.Add(commonDefault); game.Files[0].Data = think.Write();
        npcRow["aiThinkId"] = 44; game.Files[1].Data = npc.Write(); game.Write(gamePath);
        planNode["boss_actor_additions"] = JsonSerializer.SerializeToNode(new[] { new {
            source_map = "m98_00_00_00", source_part = "synthetic_helper", source_entity_id = 2,
            source_anchor_part = "synthetic_anchor",
            source_archetype = new { model_name = "c9000", npc_param_id = 11, think_param_id = 0, chara_init_id = 0 },
            source_provenance = new { format = "bb-boss-actor-pin-v1", part_sha256 = new string('a', 64),
                anchor_sha256 = new string('b', 64) },
            source_initialization = new { talk_id = 0, unk_t18 = -1, init_anim_id = -1, damage_anim_id = -1 },
            destination_map = "m96_00_00_00", destination_part = "synthetic_helper", destination_entity_id = 3,
            destination_anchor_part = "synthetic_anchor",
        }});
        string commonPlan = Path.Combine(directory, "common-plan.json");
        File.WriteAllText(commonPlan, planNode.ToJsonString());
        string commonAudit = Path.Combine(directory, "common-audit.json");
        AiTransplant.Run(commonPlan, gamePath, defsPath, scripts, commonAudit, false, bossPrepared: true);
        using (var commonReceipt = JsonDocument.Parse(File.ReadAllText(commonAudit))) {
            var helperActor = commonReceipt.RootElement.GetProperty("dependency_audit").GetProperty("actors")
                .EnumerateArray().Single(a => a.GetProperty("role").GetString() == "helper");
            Check(helperActor.GetProperty("goals")[0].GetProperty("available_before").GetBoolean()
                && helperActor.GetProperty("goals")[0].GetProperty("available_after").GetBoolean(),
                "common goal availability does not require an unrelated missing map binder");
        }
        game.Files[1].Data = [0]; game.Write(gamePath);
        string malformedOutput = Path.Combine(directory, "malformed-output");
        bool rejected = false;
        try { AiTransplant.Run(plan, gamePath, defsPath, scripts, malformedOutput, true); }
        // A truncated param is malformed data: the reader says so before any output exists.
        catch (Exception error) when (error is InvalidDataException or IOException) { rejected = true; }
        Check(rejected && !Directory.Exists(malformedOutput) && !File.Exists(malformedOutput + ".json"),
            "malformed extra audit input fails before any output");
        Console.WriteLine($"PASS: {assertions} AI dependency audit assertions");
    }
}
