using System.Text.Json;
using System.Text.Json.Nodes;
using BBFormats;

internal static class ScalingTests
{
    public static void Run(string root, string aiGame, string aiDefs, string aiScripts)
    {
        int assertions = 0;
        void Check(bool condition, string name) { assertions++; if (!condition) throw new Exception(name); }
        string input = Path.Combine(root, "scaling-input");
        Directory.CreateDirectory(input);
        string gamePath = Path.Combine(input, "gameparam.dcx"), defsPath = Path.Combine(input, "paramdef.dcx");
        string planPath = Path.Combine(input, "plan.json"), maps = Path.Combine(input, "maps"), scripts = Path.Combine(input, "scripts");
        Directory.CreateDirectory(maps); Directory.CreateDirectory(scripts);
        foreach (string path in Directory.GetFiles(aiScripts)) File.Copy(path, Path.Combine(scripts, Path.GetFileName(path)));
        File.Copy(Path.Combine(scripts, "m99_00_00_00.luabnd.dcx"), Path.Combine(scripts, "m24_01_00_00.luabnd.dcx"));
        var game = Bnd4.Read(aiGame); var defs = Bnd4.Read(aiDefs);
        Paramdef Def(string name, string type, IEnumerable<string> fields) {
            var def = new Paramdef {ParamType = name, DataVersion = 1, UnicodeText = true};
            foreach (string field in fields) def.Fields.Add(ParamdefField.Scalar(type, field));
            defs.Files.Add(new Bnd4File(defs.Files.Count, name + ".paramdef", def.Write()));
            return def;
        }
        Param Table(Paramdef def) => Syn.Table(def);
        string[] attack = ["physicsAttackPowerRate", "magicAttackPowerRate", "fireAttackPowerRate", "thunderAttackPowerRate"];
        string[] defense = ["physicsDiffenceRate", "magicDiffenceRate", "fireDiffenceRate", "thunderDiffenceRate"];
        string[] disabled = ["effectEndurance", "iconId", "behaviorId", "animIdOffset", "replaceSpEffectId", "cycleOccurrenceSpEffectId", "atkOccurrenceSpEffectId"];
        var effectDef = Def("TEST_EFFECT", "f32", attack.Concat(defense).Concat(disabled)
            .Concat(new[] {"maxHpRate", "staminaAttackRate", "haveSoulRate", "bGameClearBonus", "spCategory", "useSpEffectEffect",
                "soulRate", "soul", "clearSoul", "soulStealRate", "itemDropRate"}));
        var npcDef = Def("TEST_NPC", "s32", Enumerable.Range(0, 8).Select(i => $"spEffectID{i}")
            .Concat(new[] {"GameClearSpEffectID", "getSoul", "itemLotId_1", "hp"}));
        var npcs = Table(npcDef); var effects = Table(effectDef);
        var donor = Syn.Row(npcs, 11, "donor");
        foreach (var field in npcDef.Fields) donor[field.InternalName] = -1;
        donor["GameClearSpEffectID"] = 7402; donor["getSoul"] = 77;
        donor["itemLotId_1"] = 123; donor["hp"] = 400;
        donor["spEffectID0"] = 999; // existing authored effect must survive
        npcs.Rows.Add(donor);
        var helperDonor = donor.Clone(12, "combat helper");
        helperDonor["spEffectID0"] = -1;
        npcs.Rows.Add(helperDonor);
        var wrongTierHelper = helperDonor.Clone(13, "wrong-tier helper");
        wrongTierHelper["GameClearSpEffectID"] = 7401;
        npcs.Rows.Add(wrongTierHelper);
        var bossTierHelper = helperDonor.Clone(14, "boss tier-one helper");
        bossTierHelper["GameClearSpEffectID"] = 7421;
        npcs.Rows.Add(bossTierHelper);
        Check(ScalingTransplant.NativeLevel(bossTierHelper, bossTiers: true) == 1
            && ScalingTransplant.NativeLevel(bossTierHelper) == 1, "named tier rows apply to every NPC");
        Check(ScalingTransplant.DestinationLevel("m24_02_00_00", bossPrepared: true) == 11
            && ScalingTransplant.DestinationLevel("m24_02_00_00", bossPrepared: false) == 0,
            "Upper Cathedral boss tier remains unavailable to ordinary scaling");
        npcs.Rows.Add(donor.Clone(9000000, "original higher ID"));
        for (int level = 1; level <= 2; level++) {
            var effect = Syn.Row(effects, 7400 + level, "synthetic ladder");
            foreach (var field in effectDef.Fields) effect[field.InternalName] = 0f;
            foreach (string f in disabled) effect[f] = -1f;
            foreach (string f in attack.Concat(defense)) effect[f] = level == 1 ? 2f : 1.5f;
            effect["maxHpRate"] = level == 1 ? 4f : 2f;
            effect["staminaAttackRate"] = 3f; effect["haveSoulRate"] = 11f;
            effect["bGameClearBonus"] = 1f;
            effect["soulRate"] = 1f; effect["soulStealRate"] = 1f;
            effects.Rows.Add(effect);
        }
        game.Files.Add(new Bnd4File(1, "NpcParam.param", npcs.Write()));
        game.Files.Add(new Bnd4File(2, "SpEffectParam.param", effects.Write()));
        // Represents an already-suppressed, opaque binder member. Must be byte-identical.
        game.Files.Add(new Bnd4File(3, "ItemLotParam.param", new byte[] {1,3,5,7}));
        game.Write(gamePath); defs.Write(defsPath);
        // Laurence at Micolash preserves the reference's distinct elemental
        // rates. Exercise actual parameter writes and reject altered vectors.
        byte[] nativeBaseline = File.ReadAllBytes(gamePath);
        byte[] nativeNpcBaseline = game.Files.Single(f => f.Name == "NpcParam.param").Data;
        byte[] nativeEffectBaseline = game.Files.Single(f => f.Name == "SpEffectParam.param").Data;
        var laurence = donor.Clone(450000, "synthetic Laurence");
        laurence["GameClearSpEffectID"] = 7494; laurence["spEffectID6"] = 7484;
        var micolash = donor.Clone(6380, "synthetic Micolash");
        micolash["GameClearSpEffectID"] = 7414; micolash["spEffectID6"] = 7611;
        npcs.Rows.Add(laurence); npcs.Rows.Add(micolash);
        var nativeSource = effects.Rows[0].Clone(7484, "synthetic source boost");
        var nativeDestination = effects.Rows[0].Clone(7611, "synthetic elemental reference");
        nativeSource["maxHpRate"] = 8f; nativeDestination["maxHpRate"] = 3.5f;
        for (int i = 0; i < 4; i++) {
            nativeSource[attack[i]] = 3f; nativeSource[defense[i]] = 4f;
            nativeDestination[attack[i]] = i == 0 ? 1f : 1.5f;
            nativeDestination[defense[i]] = 1f;
        }
        effects.Rows.Add(nativeSource); effects.Rows.Add(nativeDestination);
        game.Files.Single(f => f.Name == "NpcParam.param").Data = npcs.Write();
        game.Files.Single(f => f.Name == "SpEffectParam.param").Data = effects.Write(); game.Write(gamePath);
        var nativeMap = new Msbb();
        Syn.Enemy(nativeMap, "c1000_0000", 100, "c1000", npc: 6380, think: 42, chara: 0);
        string nativeMapPath = Path.Combine(maps, "m26_00_00_00.msb");
        string nativeScriptPath = Path.Combine(scripts, "m26_00_00_00.luabnd.dcx");
        MapAccess.Save(nativeMap, nativeMapPath);
        File.Copy(Path.Combine(scripts, "m99_00_00_00.luabnd.dcx"), nativeScriptPath);
        var nativePlan = JsonNode.Parse("""
            {"format":"bb-enemizer-plan-v2","dry_run":true,"swaps":[{
              "logical_key":"m26_00_00_00:c1000_0000","destination_keys":["m26_00_00_00:c1000_0000"],
              "destination_sources":{"m26_00_00_00:c1000_0000":{"model_name":"c1000","npc_param_id":6380,"think_param_id":42,"chara_init_id":0}},
              "source":{"model_name":"c1000","npc_param_id":6380,"think_param_id":42,"chara_init_id":0},
              "target":{"model_name":"c9000","npc_param_id":450000,"think_param_id":42,"chara_init_id":0}}],
             "scaling":{"enabled":true,"mechanism":"inferred_static_npc_clone_sp_effect","change_count":1,"changes":[{
              "logical_key":"m26_00_00_00:c1000_0000","source_npc_param_id":450000,"cloned_npc_param_id":6000000,
              "sp_effect_slot":"spEffectID1","minted_sp_effect_id":60206,"have_soul_rate":1,"source_level":12,"destination_level":12,
              "hp_multiplier":0.4375,"attack_multiplier":0.333333,"defense_multiplier":0.25,
              "source_native_effect_id":7484,"destination_native_effect_id":7611,
              "native_attack_multipliers":[0.333333,0.5,0.5,0.5],"native_defense_multipliers":[0.25,0.25,0.25,0.25]}]}}
            """)!;
        string nativePlanPath = Path.Combine(input, "native-elemental-plan.json");
        File.WriteAllText(nativePlanPath, nativePlan.ToJsonString());
        string nativeOutput = Path.Combine(root, "native-elemental-output");
        ScalingTransplant.Run(nativePlanPath, gamePath, defsPath, maps, scripts, nativeOutput, bossPrepared: true);
        var nativeWritten = Bnd4.Read(Path.Combine(nativeOutput, "dvdroot_ps4/param/gameparam/gameparam.parambnd.dcx"));
        var nativeEffects = Param.Read(nativeWritten.Files.Single(f => f.Name == "SpEffectParam.param").Data);
        nativeEffects.Bind(effectDef);
        var mintedNative = nativeEffects.Rows.Single(r => r.Id == 60206);
        Check(Math.Abs(Convert.ToDouble(mintedNative[attack[0]]) - 1.0/3) < 0.000001, "native physical ratio persisted");
        for (int i = 1; i < 4; i++) Check(Convert.ToDouble(mintedNative[attack[i]]) == 0.5, "native magic/fire/thunder ratio persisted");
        Check(Convert.ToDouble(mintedNative["maxHpRate"]) == 0.4375, "native HP ratio persisted");
        var nativeChange = nativePlan["scaling"]!["changes"]![0]!;
        void NativeRefused(Action action, string fragment, string path) {
            bool refused = false;
            try { action(); }
            catch (InvalidDataException error) { Check(error.Message.Contains(fragment), "native refusal reason"); refused = true; }
            Check(refused && !Directory.Exists(path), "native refusal publishes no overlay");
        }
        nativeChange["native_attack_multipliers"]![1] = 0.8;
        File.WriteAllText(nativePlanPath, nativePlan.ToJsonString());
        NativeRefused(() => ScalingTransplant.Run(nativePlanPath, gamePath, defsPath, maps, scripts,
            Path.Combine(root, "native-elemental-drift"), bossPrepared: true), "elemental multiplier differs", Path.Combine(root, "native-elemental-drift"));
        nativeChange["native_attack_multipliers"]![1] = 0.5;
        nativeChange.AsObject().Remove("native_defense_multipliers");
        File.WriteAllText(nativePlanPath, nativePlan.ToJsonString());
        NativeRefused(() => ScalingTransplant.Run(nativePlanPath, gamePath, defsPath, maps, scripts,
            Path.Combine(root, "native-elemental-missing"), bossPrepared: true), "requires four native rates", Path.Combine(root, "native-elemental-missing"));
        npcs.Rows.Remove(laurence); npcs.Rows.Remove(micolash);
        effects.Rows.Remove(nativeSource); effects.Rows.Remove(nativeDestination);
        game.Files.Single(f => f.Name == "NpcParam.param").Data = nativeNpcBaseline;
        game.Files.Single(f => f.Name == "SpEffectParam.param").Data = nativeEffectBaseline;
        File.WriteAllBytes(gamePath, nativeBaseline);
        File.Delete(nativeMapPath); File.Delete(nativeScriptPath);
        var source = new {model_name = "c1000", npc_param_id = 10, think_param_id = 42, chara_init_id = 0};
        string[] destinations = ["m24_01_00_00.msb:c1000_0000", "m24_01_00_01.msb:c1000_0000"];
        foreach (string map in new[] {"m24_01_00_00", "m24_01_00_01"}) {
            var msb = new Msbb();
            foreach (string name in new[] {"c1000_0000", "c1000_0001"})
                Syn.Enemy(msb, name, name.EndsWith("0") ? 100 : 101, "c1000", npc: 10, think: 42, chara: 0);
            MapAccess.Save(msb, Path.Combine(maps, map + ".msb"));
        }
        var plan = JsonNode.Parse(JsonSerializer.Serialize(new {
            format = "bb-enemizer-plan-v2", dry_run = true, swaps = new[] {new {
                logical_key = "m24_01_00_00:c1000_0000", destination_keys = destinations,
                destination_sources = destinations.ToDictionary(d => d, _ => source), source,
                target = new {model_name = "c9000", npc_param_id = 11, think_param_id = 42, chara_init_id = 0},
            }}, boss_actor_additions = new[] {new {
                source_map = "m24_01_00_00", source_part = "c1000_0001", source_anchor_part = "c1000_0000", source_entity_id = 101,
                source_archetype = new {model_name = "c9000", npc_param_id = 12, think_param_id = 42, chara_init_id = 0},
                source_provenance = new {format = "bb-boss-actor-pin-v1", part_sha256 = new string('a', 64), anchor_sha256 = new string('b', 64)},
                source_initialization = new {talk_id = 0, unk_t18 = -1, init_anim_id = -1, damage_anim_id = -1},
                destination_map = "m24_01_00_00", destination_anchor_part = "c1000_0000", destination_part = "combat_helper", destination_entity_id = 102,
            }}, boss_actor_scaling = new[] {new {
                parent_logical_key = "m24_01_00_00:c1000_0000",
                source_map = "m24_01_00_00", source_part = "c1000_0001", source_entity_id = 101,
                source_archetype = new {model_name = "c9000", npc_param_id = 12, think_param_id = 42, chara_init_id = 0},
                source_provenance = new {format = "bb-boss-actor-pin-v1", part_sha256 = new string('a', 64), anchor_sha256 = new string('b', 64)},
                source_initialization = new {talk_id = 0, unk_t18 = -1, init_anim_id = -1, damage_anim_id = -1},
                destination_map = "m24_01_00_00", destination_part = "combat_helper", destination_entity_id = 102,
                cloned_npc_param_id = 6000001, sp_effect_slot = "spEffectID2",
            }}, scaling = new {enabled = true, mechanism = "inferred_static_npc_clone_sp_effect", change_count = 1,
                changes = new[] {new {logical_key = "m24_01_00_00:c1000_0000", source_npc_param_id = 11,
                    cloned_npc_param_id = 6000000, sp_effect_slot = "spEffectID1", minted_sp_effect_id = 60013,
                    have_soul_rate = 1.0, source_level = 2, destination_level = 1,
                    hp_multiplier = 0.5, attack_multiplier = 0.75, defense_multiplier = 0.75}},
            }
        }))!;
        void Save() => File.WriteAllText(planPath, plan.ToJsonString());
        Save();
        var unscaledPlan = plan.DeepClone().AsObject();
        unscaledPlan["options"] = JsonNode.Parse("""{"normalize_scaling":false}""");
        unscaledPlan["scaling"] = JsonNode.Parse("""
            {"enabled":false,"mechanism":"inferred_static_npc_clone_sp_effect",
             "change_count":0,"changes":[],"skip_count":1,
             "skips":[{"logical_key":"m24_01_00_00:c1000_0000","reason":"disabled by player"}]}
            """);
        unscaledPlan.Remove("boss_actor_scaling");
        string unscaledPath = Path.Combine(input, "unscaled-plan.json");
        File.WriteAllText(unscaledPath, unscaledPlan.ToJsonString());
        Check(!BossEncounter.ScalingEnabled(unscaledPlan), "explicit unscaled ledger accepted");
        string unscaledOutput = Path.Combine(root, "unscaled-output");
        BossEncounter.RunUnscaled(unscaledPath, unscaledPlan, gamePath, defsPath,
            maps, scripts, unscaledOutput);
        Check(File.ReadAllBytes(gamePath).SequenceEqual(File.ReadAllBytes(Path.Combine(
            unscaledOutput, "dvdroot_ps4/param/gameparam/gameparam.parambnd.dcx"))),
            "unscaled route preserves composed binder bytes");
        using (var unscaledReceipt = JsonDocument.Parse(File.ReadAllText(Path.Combine(
            unscaledOutput, "scaling-report.json")))) {
            Check(!unscaledReceipt.RootElement.GetProperty("applied").GetBoolean()
                && unscaledReceipt.RootElement.GetProperty("npc_clones").GetInt32() == 0,
                "unscaled receipt attests zero clones");
        }
        Check(Directory.GetFiles(Path.Combine(unscaledOutput, "dvdroot_ps4/map/MapStudio")).Length == 2,
            "unscaled route still writes both map states");
        Check(File.Exists(Path.Combine(unscaledOutput, "dvdroot_ps4/script/m24_01_00_00.luabnd.dcx")),
            "unscaled route still composes AI");
        string output = Path.Combine(root, "scaled-output");
        ScalingTransplant.Run(planPath, gamePath, defsPath, maps, scripts, output, bossPrepared: true);
        var written = Bnd4.Read(Path.Combine(output, "dvdroot_ps4/param/gameparam/gameparam.parambnd.dcx"));
        Param Read(string name, Paramdef def) { var p = Param.Read(written.Files.Single(f => f.Name == name).Data); p.Bind(def); return p; }
        var cloned = Read("NpcParam.param", npcDef).Rows.Single(r => r.Id == 6000000);
        Check(Read("NpcParam.param", npcDef).Rows.Select(r => r.Id).SequenceEqual(new[] {11,12,13,14,6000000,6000001,9000000}), "ordered NPC table stays ordered");
        foreach (var (c, value) in donor.Values()) Check(Equals(cloned[c], c == "spEffectID1" ? 60013 : value), "clone preserves donor " + c);
        var helperClone = Read("NpcParam.param", npcDef).Rows.Single(r => r.Id == 6000001);
        foreach (var (c, value) in helperDonor.Values()) Check(Equals(helperClone[c], c == "spEffectID2" ? 60013 : value), "helper clone preserves donor " + c);
        var minted = Read("SpEffectParam.param", effectDef).Rows.Single(r => r.Id == 60013);
        Check((float)minted["haveSoulRate"] == 1f, "reward neutral");
        Check((float)minted["staminaAttackRate"] == 1f, "stamina neutral");
        Check((float)minted["bGameClearBonus"] == 0f, "not an NG-cycle bonus");
        Check((float)minted["maxHpRate"] == 0.5f, "HP normalized");
        foreach (string f in attack.Concat(defense)) Check((float)minted[f] == 0.75f, f);
        Check(written.Files.Single(f => f.Name == "ItemLotParam.param").Data.SequenceEqual(new byte[] {1,3,5,7}), "suppression preserved");
        foreach (string path in Directory.GetFiles(Path.Combine(output, "dvdroot_ps4/map/MapStudio"))) {
            var msb = Msbb.Read(path);
            Check(Syn.EnemyOf(msb, "c1000_0000").NpcParamId == 6000000, "all alternate states retargeted");
            Check(Syn.EnemyOf(msb, "c1000_0001").NpcParamId == 10, "unselected part unchanged");
        }
        Check(File.Exists(Path.Combine(output, "dvdroot_ps4/script/m24_01_00_00.luabnd.dcx")), "AI included");
        Check(File.Exists(Path.Combine(output, "scaling-report.json")), "receipt included");
        using (var helperReceipt = JsonDocument.Parse(File.ReadAllText(Path.Combine(output, "scaling-report.json")))) {
            var row = helperReceipt.RootElement.GetProperty("helper_changes").EnumerateArray().Single();
            Check(row.GetProperty("source_npc_param_id").GetInt32() == 12
                && row.GetProperty("cloned_npc_param_id").GetInt32() == 6000001
                && row.GetProperty("minted_sp_effect_id").GetInt32() == 60013, "helper receipt attests reused parent effect");
        }
        string repeated = Path.Combine(root, "scaled-repeat");
        ScalingTransplant.Run(planPath, gamePath, defsPath, maps, scripts, repeated, bossPrepared: true);
        foreach (string file in Directory.GetFiles(output, "*", SearchOption.AllDirectories)) {
            string relative = Path.GetRelativePath(output, file);
            Check(File.ReadAllBytes(file).SequenceEqual(File.ReadAllBytes(Path.Combine(repeated, relative))), "deterministic " + relative);
        }
        Check(File.ReadAllBytes(gamePath).SequenceEqual(game.WriteDcx()), "input binder untouched");
        string failure = Path.Combine(root, "scaled-failure");
        void Refused(Action action, string fragment) {
            try { action(); throw new Exception("expected refusal " + fragment); }
            catch (InvalidDataException ex) { Check(ex.Message.Contains(fragment), ex.Message); }
            Check(!Directory.Exists(failure), "failure published no output");
            Check(!Directory.GetDirectories(root, ".bb-scaled-*").Any(), "staging cleaned");
        }
        Refused(() => MapTransplant.Run(planPath, maps, failure), "actor additions require");
        plan["boss_actor_additions"]![0]!["destination_anchor_part"] = "c1000_0001"; Save();
        Refused(() => ScalingTransplant.Run(planPath, gamePath, defsPath, maps, scripts, failure, bossPrepared: true), "parent does not own");
        plan["boss_actor_additions"]![0]!["destination_anchor_part"] = "c1000_0000";
        plan["boss_actor_scaling"]![0]!["source_archetype"]!["npc_param_id"] = 11;
        plan["boss_actor_additions"]![0]!["source_archetype"]!["npc_param_id"] = 11; Save();
        string sameNpcOutput = Path.Combine(root, "same-npc-helper-output");
        ScalingTransplant.Run(planPath, gamePath, defsPath, maps, scripts, sameNpcOutput, bossPrepared: true);
        var sameNpcBinder = Bnd4.Read(Path.Combine(sameNpcOutput, "dvdroot_ps4/param/gameparam/gameparam.parambnd.dcx"));
        var sameNpcTable = Param.Read(sameNpcBinder.Files.Single(f => f.Name == "NpcParam.param").Data);
        sameNpcTable.Bind(npcDef);
        var sameNpcClone = sameNpcTable.Rows.Single(row => row.Id == 6000001);
        foreach (var (cell, value) in donor.Values()) Check(Equals(sameNpcClone[cell], cell == "spEffectID2" ? 60013 : value), "same-NPC helper preserves original " + cell);
        plan["boss_actor_additions"]![0]!["source_anchor_part"] = "c1000_0001"; Save();
        Refused(() => ScalingTransplant.Run(planPath, gamePath, defsPath, maps, scripts, failure, bossPrepared: true), "distinct original actor");
        plan["boss_actor_additions"]![0]!["source_anchor_part"] = "c1000_0000";
        plan["boss_actor_scaling"]![0]!["source_archetype"]!["npc_param_id"] = 12;
        plan["boss_actor_additions"]![0]!["source_archetype"]!["npc_param_id"] = 12;
        plan["boss_actor_scaling"]![0]!["source_archetype"]!["npc_param_id"] = 13; Save();
        plan["boss_actor_additions"]![0]!["source_archetype"]!["npc_param_id"] = 13; Save();
        Refused(() => ScalingTransplant.Run(planPath, gamePath, defsPath, maps, scripts, failure, bossPrepared: true), "source tier");
        plan["boss_actor_scaling"]![0]!["source_archetype"]!["npc_param_id"] = 12;
        plan["boss_actor_additions"]![0]!["source_archetype"]!["npc_param_id"] = 12; Save();
        plan["boss_adapter"] = BossCanary.Adapter;
        Save();
        Refused(() => MapTransplant.Run(planPath, maps, failure), "requires --boss-scaled");
        Refused(() => ScalingTransplant.Run(planPath, gamePath, defsPath, maps, scripts, failure), "requires --boss-scaled");
        plan.AsObject().Remove("boss_adapter");
        Save();
        foreach (var (field, value, message) in new[] {
            ("have_soul_rate", 2.0, "echo-neutral"), ("hp_multiplier", 3.0, "native ladder"),
            ("cloned_npc_param_id", 7.0, "claimed range"), ("source_level", 3.0, "tier pair"),
        }) {
            var c = plan["scaling"]!["changes"]![0]!; var original = c[field]!.DeepClone();
            c[field] = field.EndsWith("_id") || field.EndsWith("_level") ? JsonValue.Create((int)value) : JsonValue.Create(value);
            Save(); Refused(() => ScalingTransplant.Run(planPath, gamePath, defsPath, maps, scripts, failure, bossPrepared: true), message);
            c[field] = original;
        }
        plan["scaling"]!["changes"]![0]!["sp_effect_slot"] = "spEffectID0"; Save();
        Refused(() => ScalingTransplant.Run(planPath, gamePath, defsPath, maps, scripts, failure, bossPrepared: true), "occupied");
        plan["scaling"]!["changes"]![0]!["sp_effect_slot"] = "spEffectID1"; Save();
        foreach (int id in new[] {60000, 6000000}) {
            var table = id == 60000 ? effects : npcs;
            table.Rows.Add(table.Rows[0].Clone(id, table.Rows[0].Name));
            game.Files.Single(f => f.Name == (id == 60000 ? "SpEffectParam.param" : "NpcParam.param")).Data = table.Write();
            game.Write(gamePath);
            Refused(() => ScalingTransplant.Run(planPath, gamePath, defsPath, maps, scripts, failure, bossPrepared: true), "collision");
            table.Rows.RemoveAt(table.Rows.Count - 1);
            game.Files.Single(f => f.Name == (id == 60000 ? "SpEffectParam.param" : "NpcParam.param")).Data = table.Write();
        }
        game.Write(gamePath);
        effects.Rows[0]["soulRate"] = 2f;
        game.Files.Single(f => f.Name == "SpEffectParam.param").Data = effects.Write(); game.Write(gamePath);
        Refused(() => ScalingTransplant.Run(planPath, gamePath, defsPath, maps, scripts, failure, bossPrepared: true), "unsafe scaling template");
        effects.Rows[0]["soulRate"] = 1f;
        game.Files.Single(f => f.Name == "SpEffectParam.param").Data = effects.Write(); game.Write(gamePath);
        plan["scaling"]!["changes"]!.AsArray().Add(plan["scaling"]!["changes"]![0]!.DeepClone());
        plan["scaling"]!["change_count"] = 2; Save();
        Refused(() => ScalingTransplant.Run(planPath, gamePath, defsPath, maps, scripts, failure, bossPrepared: true), "duplicate scaling");
        plan["scaling"]!["changes"]!.AsArray().RemoveAt(1); plan["scaling"]!["change_count"] = 1; Save();
        // Late failure after parameter serialization must not publish a partial overlay.
        File.Delete(Path.Combine(scripts, "m24_01_00_00.luabnd.dcx"));
        try { ScalingTransplant.Run(planPath, gamePath, defsPath, maps, scripts, failure, bossPrepared: true); throw new Exception("missing AI accepted"); }
        catch (Exception ex) when (ex is InvalidDataException or FileNotFoundException) { Check(true, "late AI failure"); }
        Check(!Directory.Exists(failure) && !Directory.GetDirectories(root, ".bb-scaled-*").Any(), "late failure atomicity");
        Console.WriteLine($"PASS: {assertions} scaling integration assertions");
    }
}
