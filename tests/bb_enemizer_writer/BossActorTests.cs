using System.Numerics;
using System.Security.Cryptography;
using System.Text.Json;
using BBFormats;

internal static class BossActorTests
{
    internal static void Run()
    {
        int assertions = 0;
        void Need(bool value) { assertions++; if (!value) throw new Exception("boss actor transplant invariant failed"); }
        void Refused(Action action, string fragment) {
            try { action(); throw new Exception("expected actor refusal: " + fragment); }
            catch (InvalidDataException error) { Need(error.Message.Contains(fragment)); }
        }
        string root = Path.Combine(Path.GetTempPath(), "bb-boss-actor-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(root);
        try {
            string source = Path.Combine(root, "source"), destination = Path.Combine(root, "destination");
            Directory.CreateDirectory(source); Directory.CreateDirectory(destination);
            var donorMap = new Msbb(); Syn.Model(donorMap, MsbPartType.Enemy, "c9000");
            Syn.Enemy(donorMap, "anchor", 100, position: new Vector3(10, 0, 10), rotation: new Vector3(0, 15, 0));
            Syn.Enemy(donorMap, "donor", 101, "c9000", new Vector3(12, 0, 13), new Vector3(0, 30, 0), npc: 90, think: 91, chara: 92,
                talk: 93, unkT18: 94, initAnim: 95, damageAnim: 96);
            Syn.Enemy(donorMap, "dummy_donor", 102, "c9000", new Vector3(11, 0, 10), new Vector3(0, .2f, 0), dummy: true, npc: 90, think: 91, chara: 92,
                talk: 193, unkT18: 194, initAnim: 195, damageAnim: 196);
            Syn.Region(donorMap, "source_spawn", 110, new Vector3(10, 0, 13));
            Syn.Generator(donorMap, "source_gen", 400, 401, "donor", "source_spawn", maxNum: 4, genType: 2, limitNum: 3, minGenNum: 1, maxGenNum: 2,
                initialSpawnCount: 1, spawnParts: ["donor"], spawnPoints: ["source_spawn"]);
            MapAccess.Save(donorMap, Path.Combine(source, "m23_00_00_00.msb"));

            var targetMap = new Msbb(); Syn.Model(targetMap, MsbPartType.Enemy, "c1000");
            Syn.Collision(targetMap, "h0000");
            var anchor = Syn.Enemy(targetMap, "target_anchor", 200, "c1000", new Vector3(50, 0, 40), new Vector3(0, 105, 0),
                collision: "h0000", talk: 1, unkT18: 2, initAnim: 3, damageAnim: 4);
            anchor.DrawGroups = [7, ..anchor.DrawGroups[1..]]; anchor.DisplayGroups = [8, ..anchor.DisplayGroups[1..]]; anchor.BackreadGroups = [9, ..anchor.BackreadGroups[1..]];
            Syn.Region(targetMap, "target_spawn", 210, new Vector3(55, 0, 40));
            Syn.Generator(targetMap, "existing_gen", 300, 301, maxNum: 1);
            MapAccess.Save(targetMap, Path.Combine(destination, "m24_01_00_00.msb"));
            var targetRead = Msbb.Read(Path.Combine(destination, "m24_01_00_00.msb"));

            var sourceRead = Msbb.Read(Path.Combine(source, "m23_00_00_00.msb"));
            int readDonor = Syn.Index(sourceRead, "donor"), readAnchor = Syn.Index(sourceRead, "anchor"), readDummy = Syn.Index(sourceRead, "dummy_donor");
            var readGenerator = Syn.Event(sourceRead, MsbEventType.Generator, "source_gen");
            // Destination checks read the persisted part: its archetype, initialization, collision and groups.
            bool Initialized(Msbb map, string part, int talk, int unkT18, int initAnim, int damageAnim) {
                var block = Syn.EnemyOf(map, part); var item = Syn.Part(map, part);
                return block.TalkId == talk && block.UnkT18 == unkT18 && block.InitAnimId == initAnim && block.DamageAnimId == damageAnim
                    && Syn.CollisionOf(map, part) == "h0000" && item.DrawGroups[0] == 7 && item.DisplayGroups[0] == 8 && item.BackreadGroups[0] == 9;
            }
            void SetArchetype(Msbb map, string part, int npc) {
                var item = Syn.Part(map, part);
                item.ModelIndex = Syn.Model(map, MsbPartType.Enemy, "c9000");
                var block = new MsbEnemyBlock(item); block.NpcParamId = npc; block.ThinkParamId = 91; block.CharaInitId = 92;
            }
            var primary = new {
                source_map = "m23_00_00_00", source_part = "donor", source_entity_id = 101,
                source_archetype = new { model_name = "c9000", npc_param_id = 90, think_param_id = 91, chara_init_id = 92 },
                source_provenance = new { format = "bb-boss-actor-pin-v1", part_sha256 = BossActorTransplant.Fingerprint("m23_00_00_00", sourceRead, readDonor) },
                source_initialization = new { talk_id = 93, unk_t18 = 94, init_anim_id = 95, damage_anim_id = 96 },
                destination_map = "m24_01_00_00", destination_part = "target_anchor", destination_entity_id = 200,
            };
            string planPath = Path.Combine(root, "plan.json");
            string primaryOutput = Path.Combine(root, "primary-output"); Directory.CreateDirectory(primaryOutput);
            var primaryMap = Msbb.Read(Path.Combine(destination, "m24_01_00_00.msb"));
            SetArchetype(primaryMap, "target_anchor", 90);
            MapAccess.Save(primaryMap, Path.Combine(primaryOutput, "m24_01_00_00.msb"));
            File.WriteAllText(planPath, JsonSerializer.Serialize(new { boss_actor_initializations = new[] { primary } }));
            Need(BossActorTransplant.Apply(planPath, source, destination, primaryOutput, false) == 1);
            Need(Initialized(Msbb.Read(Path.Combine(primaryOutput, "m24_01_00_00.msb")), "target_anchor", 93, 94, 95, 96));
            var primaryTalkOverride = new { primary.source_map, primary.source_part, primary.source_entity_id, primary.source_archetype,
                primary.source_provenance, primary.source_initialization, primary.destination_map, primary.destination_part,
                primary.destination_entity_id, destination_talk_id_override = 0 };
            File.WriteAllText(planPath, JsonSerializer.Serialize(new { boss_actor_initializations = new[] { primaryTalkOverride } }));
            Need(BossActorTransplant.Apply(planPath, source, destination, primaryOutput, false) == 1);
            Need(Initialized(Msbb.Read(Path.Combine(primaryOutput, "m24_01_00_00.msb")), "target_anchor", 0, 94, 95, 96));
            var primaryNonzeroTalkOverride = new { primary.source_map, primary.source_part, primary.source_entity_id, primary.source_archetype,
                primary.source_provenance, primary.source_initialization, primary.destination_map, primary.destination_part,
                primary.destination_entity_id, destination_talk_id_override = 1 };
            File.WriteAllText(planPath, JsonSerializer.Serialize(new { boss_actor_initializations = new[] { primaryNonzeroTalkOverride } }));
            Refused(() => BossActorTransplant.Apply(planPath, source, destination, primaryOutput, false), "TalkID override must be 0");
            var primaryWrongInit = new { primary.source_map, primary.source_part, primary.source_entity_id, primary.source_archetype, primary.source_provenance,
                source_initialization = new { talk_id = 999, unk_t18 = 94, init_anim_id = 95, damage_anim_id = 96 },
                primary.destination_map, primary.destination_part, primary.destination_entity_id };
            File.WriteAllText(planPath, JsonSerializer.Serialize(new { boss_actor_initializations = new[] { primaryWrongInit } }));
            Refused(() => BossActorTransplant.Apply(planPath, source, destination, Path.Combine(root, "bad-primary"), false), "initialization drift");
            var primaryStalePin = new { primary.source_map, primary.source_part, primary.source_entity_id, primary.source_archetype,
                source_provenance = new { format = "bb-boss-actor-pin-v1", part_sha256 = new string('0', 64) }, primary.source_initialization,
                primary.destination_map, primary.destination_part, primary.destination_entity_id };
            File.WriteAllText(planPath, JsonSerializer.Serialize(new { boss_actor_initializations = new[] { primaryStalePin } }));
            Refused(() => BossActorTransplant.Apply(planPath, source, destination, Path.Combine(root, "stale-primary"), false), "provenance pin drift");
            string untransplantedOutput = Path.Combine(root, "untransplanted-primary"); Directory.CreateDirectory(untransplantedOutput);
            File.Copy(Path.Combine(destination, "m24_01_00_00.msb"), Path.Combine(untransplantedOutput, "m24_01_00_00.msb"));
            File.WriteAllText(planPath, JsonSerializer.Serialize(new { boss_actor_initializations = new[] { primary } }));
            Refused(() => BossActorTransplant.Apply(planPath, source, destination, untransplantedOutput, false), "target does not match source combat archetype");
            string scaledOverlay = Path.Combine(root, "scaled-overlay");
            string scaledMaps = Path.Combine(scaledOverlay, "dvdroot_ps4", "map", "MapStudio");
            string scaledGame = Path.Combine(scaledOverlay, "dvdroot_ps4", "param", "gameparam", "gameparam.parambnd.dcx");
            string scaledSource = Path.Combine(scaledOverlay, "source-enemizer-plan.json");
            string scaledAdjusted = Path.Combine(scaledOverlay, "bb-enemizer-plan.json");
            string scaledReceipt = Path.Combine(scaledOverlay, "scaling-report.json");
            string HashFile(string path) => Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(path))).ToLowerInvariant();
            void WriteScaledMap(int npcParamId) {
                Directory.CreateDirectory(scaledMaps);
                var map = Msbb.Read(Path.Combine(destination, "m24_01_00_00.msb"));
                SetArchetype(map, "target_anchor", npcParamId);
                MapAccess.Save(map, Path.Combine(scaledMaps, "m24_01_00_00.msb"));
            }
            void WriteScaledEvidence(int sourceTargetNpc, int adjustedNpc, int changeSourceNpc, int changeCloneNpc) {
                var sourceTarget = new { model_name = "c9000", npc_param_id = sourceTargetNpc, think_param_id = 91, chara_init_id = 92 };
                var adjustedTarget = new { model_name = "c9000", npc_param_id = adjustedNpc, think_param_id = 91, chara_init_id = 92 };
                var change = new { logical_key = "m24_01_00_00:target_anchor", source_npc_param_id = changeSourceNpc,
                    cloned_npc_param_id = changeCloneNpc, sp_effect_slot = "spEffectID1", minted_sp_effect_id = 60000,
                    have_soul_rate = 1.0, source_level = 1, destination_level = 1,
                    hp_multiplier = 1.0, attack_multiplier = 1.0, defense_multiplier = 1.0 };
                var sourcePlan = new { format = "bb-enemizer-plan-v2", dry_run = true,
                    swaps = new[] { new { logical_key = "m24_01_00_00:target_anchor", destination_keys = new[] { "m24_01_00_00.msb:target_anchor" }, target = sourceTarget } },
                    scaling = new { enabled = true, mechanism = "inferred_static_npc_clone_sp_effect", change_count = 1, changes = new[] { change } },
                    boss_actor_initializations = new[] { primary } };
                File.WriteAllText(planPath, JsonSerializer.Serialize(sourcePlan));
                Directory.CreateDirectory(scaledOverlay); File.Copy(planPath, scaledSource, true);
                var adjustedPlan = new { format = "bb-enemizer-plan-v2", dry_run = true,
                    swaps = new[] { new { logical_key = "m24_01_00_00:target_anchor", destination_keys = new[] { "m24_01_00_00.msb:target_anchor" }, target = adjustedTarget, unscaled_target = sourceTarget } },
                    scaling = new { enabled = true, mechanism = "inferred_static_npc_clone_sp_effect", change_count = 1, applied = true, changes = new[] { change } },
                    boss_actor_initializations = new[] { primary } };
                File.WriteAllText(scaledAdjusted, JsonSerializer.Serialize(adjustedPlan));
                Directory.CreateDirectory(Path.GetDirectoryName(scaledGame)!); File.WriteAllBytes(scaledGame, [1, 2, 3]);
                File.WriteAllText(scaledReceipt, JsonSerializer.Serialize(new { format = "bb-enemizer-scaling-v1", applied = true,
                    source_plan_sha256 = HashFile(planPath), output_plan_sha256 = HashFile(scaledAdjusted), output_gameparam_sha256 = HashFile(scaledGame), changes = new[] { change } }));
            }
            WriteScaledMap(6000000); WriteScaledEvidence(90, 6000000, 90, 6000000);
            Need(BossActorTransplant.Apply(planPath, source, destination, scaledMaps, false) == 1);
            Need(Syn.EnemyOf(Msbb.Read(Path.Combine(scaledMaps, "m24_01_00_00.msb")), "target_anchor").TalkId == 93);
            WriteScaledMap(6000000); WriteScaledEvidence(89, 6000000, 89, 6000000);
            Refused(() => BossActorTransplant.Apply(planPath, source, destination, scaledMaps, false), "source does not match logical swap");
            WriteScaledMap(6000001); WriteScaledEvidence(90, 6000000, 90, 6000000);
            Refused(() => BossActorTransplant.Apply(planPath, source, destination, scaledMaps, false), "target is not reviewed normalized clone");
            var addition = new {
                source_map = "m23_00_00_00", source_part = "donor", source_anchor_part = "anchor", source_entity_id = 101,
                source_part_kind = "enemy",
                source_archetype = new { model_name = "c9000", npc_param_id = 90, think_param_id = 91, chara_init_id = 92 },
                source_provenance = new { format = "bb-boss-actor-pin-v1", part_sha256 = BossActorTransplant.Fingerprint("m23_00_00_00", sourceRead, readDonor), anchor_sha256 = BossActorTransplant.Fingerprint("m23_00_00_00", sourceRead, readAnchor) },
                source_initialization = new { talk_id = 93, unk_t18 = 94, init_anim_id = 95, damage_anim_id = 96 },
                destination_map = "m24_01_00_00", destination_anchor_part = "target_anchor", destination_part = "spawned", destination_entity_id = 300,
            };
            var generatorAddition = new {
                source_map = "m23_00_00_00", source_event = "source_gen", source_event_id = 400, source_entity_id = 401,
                source_fingerprint = BossActorTransplant.GeneratorFingerprint("m23_00_00_00", sourceRead, readGenerator),
                destination_map = "m24_01_00_00", destination_event = "spawned_gen", destination_event_id = 500, destination_entity_id = 501,
                destination_part_name = "spawned", destination_region_name = "target_spawn",
                spawn_part_map = new Dictionary<string, string> { ["donor"] = "spawned" },
                spawn_point_map = new Dictionary<string, string> { ["source_spawn"] = "target_spawn" },
            };
            void WritePlan(object actor, object[]? generators = null) => File.WriteAllText(planPath,
                generators is null
                    ? JsonSerializer.Serialize(new { boss_actor_additions = new[] { actor } })
                    : JsonSerializer.Serialize(new { boss_actor_additions = new[] { actor }, boss_generator_additions = generators }));
            WritePlan(addition, [generatorAddition]);
            string output = Path.Combine(root, "output");
            Need(BossActorTransplant.Apply(planPath, source, destination, output, false) == 2);
            var written = Msbb.Read(Path.Combine(output, "m24_01_00_00.msb")); var spawned = Syn.Part(written, "spawned");
            Need(spawned.Type == MsbPartType.Enemy && spawned.EntityId == 300 && MapAccess.Archetype(written, spawned) == new Archetype("c9000", 90, 91, 92));
            Need(Initialized(written, "spawned", 93, 94, 95, 96));
            Need(Vector3.Distance(spawned.Position, new Vector3(53, 0, 38)) < .001f && MathF.Abs(spawned.Rotation.Y - 120) < .001f);
            Need(Syn.Part(written, "target_anchor").EntityId == 200);
            var generated = Syn.Event(written, MsbEventType.Generator, "spawned_gen"); var generatedBlock = new MsbGeneratorBlock(generated);
            int spawnedIndex = Syn.Index(written, "spawned"), targetSpawn = MapAccess.RegionIndex(written, "target_spawn");
            Need(generated.EventId == 500 && generated.EntityId == 501 && generated.PartIndex == spawnedIndex && generated.RegionIndex == targetSpawn);
            Need(generatedBlock.SpawnPart(0) == spawnedIndex && generatedBlock.SpawnRegion(0) == targetSpawn && generated.TypeBlock[0] == 4 && generated.TypeBlock[1] == 2);
            Need(BossActorTransplant.GeneratorFingerprint("m24_01_00_00", written, Syn.Event(written, MsbEventType.Generator, "existing_gen"))
                == BossActorTransplant.GeneratorFingerprint("m24_01_00_00", targetRead, Syn.Event(targetRead, MsbEventType.Generator, "existing_gen")));

            // A generator with no part, no region and no spawn references keeps
            // every one of its 32/8 slots empty through the clone.
            Syn.Generator(donorMap, "source_gen_without_region", 402, 403, maxNum: 1, genType: 2);
            MapAccess.Save(donorMap, Path.Combine(source, "m23_00_00_00.msb"));
            var blankRead = Msbb.Read(Path.Combine(source, "m23_00_00_00.msb"));
            var blankSource = Syn.Event(blankRead, MsbEventType.Generator, "source_gen_without_region");
            var blankGeneratorAddition = new {
                source_map = "m23_00_00_00", source_event = "source_gen_without_region", source_event_id = 402, source_entity_id = 403,
                source_fingerprint = BossActorTransplant.GeneratorFingerprint("m23_00_00_00", blankRead, blankSource),
                destination_map = "m24_01_00_00", destination_event = "spawned_gen_without_region", destination_event_id = 502, destination_entity_id = 503,
                destination_part_name = (string?)null, destination_region_name = (string?)null,
                spawn_part_map = new Dictionary<string, string>(),
                spawn_point_map = new Dictionary<string, string>(),
            };
            string blankOutput = Path.Combine(root, "blank-generator-output");
            WritePlan(addition, [blankGeneratorAddition]);
            Need(BossActorTransplant.Apply(planPath, source, destination, blankOutput, false) == 2);
            var blankWritten = Syn.Event(Msbb.Read(Path.Combine(blankOutput, "m24_01_00_00.msb")), MsbEventType.Generator, "spawned_gen_without_region");
            var blankBlock = new MsbGeneratorBlock(blankWritten);
            Need(blankWritten.PartIndex == -1 && blankWritten.RegionIndex == -1
                && Enumerable.Range(0, MsbGeneratorBlock.PartSlots).All(i => blankBlock.SpawnPart(i) == -1)
                && Enumerable.Range(0, MsbGeneratorBlock.RegionSlots).All(i => blankBlock.SpawnRegion(i) == -1));

            var helperScale = new {
                parent_logical_key = "m24_01_00_00:target_anchor",
                addition.source_map, addition.source_part, addition.source_entity_id, addition.source_archetype,
                addition.source_provenance, addition.source_initialization,
                addition.destination_map, addition.destination_part, addition.destination_entity_id,
                cloned_npc_param_id = 6000001, sp_effect_slot = "spEffectID1",
            };
            string helperOverlay = Path.Combine(root, "helper-overlay");
            string helperMaps = Path.Combine(helperOverlay, "dvdroot_ps4", "map", "MapStudio");
            string helperPlan = Path.Combine(root, "helper-plan.json");
            void HelperBinder(string path, bool includeClone) {
                var table = Syn.Table(Syn.Def("NPC_PARAM_ST"));
                if (includeClone) table.Rows.Add(Syn.Row(table, 6000001, "attested helper clone"));
                Syn.Binder((1, "NpcParam.param", table.Write())).Write(path);
            }
            void HelperEvidence(bool includeClone) {
                var change = new { logical_key = "m24_01_00_00:target_anchor", source_npc_param_id = 90,
                    cloned_npc_param_id = 6000000, sp_effect_slot = "spEffectID0", minted_sp_effect_id = 60000,
                    have_soul_rate = 1.0, source_level = 1, destination_level = 1,
                    hp_multiplier = 1.0, attack_multiplier = 1.0, defense_multiplier = 1.0 };
                var sourcePlan = new { format = "bb-enemizer-plan-v2", dry_run = true, swaps = Array.Empty<object>(),
                    boss_actor_additions = new[] { addition }, boss_actor_scaling = new[] { helperScale },
                    scaling = new { enabled = true, mechanism = "inferred_static_npc_clone_sp_effect", change_count = 1, changes = new[] { change } } };
                File.WriteAllText(helperPlan, JsonSerializer.Serialize(sourcePlan));
                Directory.CreateDirectory(helperOverlay); File.Copy(helperPlan, Path.Combine(helperOverlay, "source-enemizer-plan.json"), true);
                var adjusted = new { format = "bb-enemizer-plan-v2", dry_run = true, swaps = Array.Empty<object>(),
                    boss_actor_additions = new[] { addition }, boss_actor_scaling = new[] { helperScale },
                    scaling = new { enabled = true, mechanism = "inferred_static_npc_clone_sp_effect", change_count = 1, applied = true, changes = new[] { change } } };
                string adjustedPath = Path.Combine(helperOverlay, "bb-enemizer-plan.json"); File.WriteAllText(adjustedPath, JsonSerializer.Serialize(adjusted));
                string game = Path.Combine(helperOverlay, "dvdroot_ps4", "param", "gameparam", "gameparam.parambnd.dcx"); Directory.CreateDirectory(Path.GetDirectoryName(game)!); HelperBinder(game, includeClone);
                File.WriteAllText(Path.Combine(helperOverlay, "scaling-report.json"), JsonSerializer.Serialize(new { format = "bb-enemizer-scaling-v1", applied = true,
                    source_plan_sha256 = HashFile(helperPlan), output_plan_sha256 = HashFile(adjustedPath), output_gameparam_sha256 = HashFile(game), changes = new[] { change },
                    helper_changes = new[] { new { parent_logical_key = helperScale.parent_logical_key, source_npc_param_id = 90, cloned_npc_param_id = 6000001,
                        source_level = 1, destination_level = 1, sp_effect_slot = "spEffectID1", minted_sp_effect_id = 60000 } } }));
            }
            Directory.CreateDirectory(helperMaps); File.Copy(Path.Combine(destination, "m24_01_00_00.msb"), Path.Combine(helperMaps, "m24_01_00_00.msb"));
            HelperEvidence(true);
            Need(BossActorTransplant.Apply(helperPlan, source, destination, helperMaps, false) == 1);
            Need(Syn.EnemyOf(Msbb.Read(Path.Combine(helperMaps, "m24_01_00_00.msb")), "spawned").NpcParamId == 6000001);
            Directory.Delete(helperMaps, true); Directory.CreateDirectory(helperMaps); File.Copy(Path.Combine(destination, "m24_01_00_00.msb"), Path.Combine(helperMaps, "m24_01_00_00.msb"));
            HelperEvidence(false);
            Refused(() => BossActorTransplant.Apply(helperPlan, source, destination, helperMaps, false), "lacks the attested NPC clone");

            var stalePin = new { addition.source_map, addition.source_part, addition.source_anchor_part, addition.source_entity_id, addition.source_part_kind,
                addition.source_archetype, source_provenance = new { format = "bb-boss-actor-pin-v1", part_sha256 = new string('0', 64), addition.source_provenance.anchor_sha256 },
                addition.source_initialization, addition.destination_map, addition.destination_anchor_part, addition.destination_part, addition.destination_entity_id };
            WritePlan(stalePin);
            Refused(() => BossActorTransplant.Apply(planPath, source, destination, Path.Combine(root, "stale"), false), "provenance pin drift");
            var wrongInit = new { addition.source_map, addition.source_part, addition.source_anchor_part, addition.source_entity_id, addition.source_part_kind,
                addition.source_archetype, addition.source_provenance, source_initialization = new { talk_id = 999, unk_t18 = 94, init_anim_id = 95, damage_anim_id = 96 },
                addition.destination_map, addition.destination_anchor_part, addition.destination_part, addition.destination_entity_id };
            WritePlan(wrongInit);
            Refused(() => BossActorTransplant.Apply(planPath, source, destination, Path.Combine(root, "bad-init"), false), "initialization drift");
            var actorRegionCollision = new { addition.source_map, addition.source_part, addition.source_anchor_part, addition.source_entity_id,
                addition.source_part_kind, addition.source_archetype, addition.source_provenance, addition.source_initialization,
                addition.destination_map, addition.destination_anchor_part, destination_part = "actor_region_collision", destination_entity_id = 210 };
            WritePlan(actorRegionCollision);
            Refused(() => BossActorTransplant.Apply(planPath, source, destination, Path.Combine(root, "actor-region-collision"), false), "actor destination entity ID already exists");
            var actorEventCollision = new { addition.source_map, addition.source_part, addition.source_anchor_part, addition.source_entity_id,
                addition.source_part_kind, addition.source_archetype, addition.source_provenance, addition.source_initialization,
                addition.destination_map, addition.destination_anchor_part, destination_part = "actor_event_collision", destination_entity_id = 301 };
            WritePlan(actorEventCollision);
            Refused(() => BossActorTransplant.Apply(planPath, source, destination, Path.Combine(root, "actor-event-collision"), false), "actor destination entity ID already exists");
            var generatorCollision = new {
                generatorAddition.source_map, generatorAddition.source_event, generatorAddition.source_event_id, generatorAddition.source_entity_id, generatorAddition.source_fingerprint,
                generatorAddition.destination_map, generatorAddition.destination_event, generatorAddition.destination_event_id, destination_entity_id = 200,
                generatorAddition.destination_part_name, generatorAddition.destination_region_name, generatorAddition.spawn_part_map, generatorAddition.spawn_point_map,
            };
            WritePlan(addition, [generatorCollision]);
            Refused(() => BossActorTransplant.Apply(planPath, source, destination, Path.Combine(root, "generator-collision"), false), "generator destination identity already exists");
            var generatorRegionCollision = new {
                generatorAddition.source_map, generatorAddition.source_event, generatorAddition.source_event_id, generatorAddition.source_entity_id, generatorAddition.source_fingerprint,
                generatorAddition.destination_map, generatorAddition.destination_event, generatorAddition.destination_event_id, destination_entity_id = 210,
                generatorAddition.destination_part_name, generatorAddition.destination_region_name, generatorAddition.spawn_part_map, generatorAddition.spawn_point_map,
            };
            WritePlan(addition, [generatorRegionCollision]);
            Refused(() => BossActorTransplant.Apply(planPath, source, destination, Path.Combine(root, "generator-region-collision"), false), "generator destination identity already exists");

            var dummy = new {
                source_map = "m23_00_00_00", source_part = "dummy_donor", source_anchor_part = "anchor", source_entity_id = 102,
                source_part_kind = "dummy_enemy", materialize_as = "enemy",
                source_archetype = new { model_name = "c9000", npc_param_id = 90, think_param_id = 91, chara_init_id = 92 },
                source_provenance = new { format = "bb-boss-actor-pin-v1", part_sha256 = BossActorTransplant.Fingerprint("m23_00_00_00", sourceRead, readDummy), anchor_sha256 = BossActorTransplant.Fingerprint("m23_00_00_00", sourceRead, readAnchor) },
                destination_map = "m24_01_00_00", destination_anchor_part = "target_anchor", destination_part = "materialized", destination_entity_id = 302,
            };
            WritePlan(dummy);
            Need(BossActorTransplant.Apply(planPath, source, destination, Path.Combine(root, "dummy"), false) == 1);
            var dummyOutput = Msbb.Read(Path.Combine(root, "dummy", "m24_01_00_00.msb"));
            Need(Syn.Has(dummyOutput, "materialized", MsbPartType.Enemy) && Syn.Part(dummyOutput, "materialized").EntityId == 302);
            var rejectedDummy = new { dummy.source_map, dummy.source_part, dummy.source_anchor_part, dummy.source_entity_id, dummy.source_part_kind,
                dummy.source_archetype, dummy.destination_map, dummy.destination_anchor_part, destination_part = "rejected", destination_entity_id = 303 };
            WritePlan(rejectedDummy);
            Refused(() => BossActorTransplant.Apply(planPath, source, destination, Path.Combine(root, "rejected-dummy"), false), "requires explicit materialize_as");
            var unpinnedDummy = new { dummy.source_map, dummy.source_part, dummy.source_anchor_part, dummy.source_entity_id, dummy.source_part_kind, dummy.materialize_as,
                dummy.source_archetype, dummy.destination_map, dummy.destination_anchor_part, destination_part = "unpinned", destination_entity_id = 304 };
            WritePlan(unpinnedDummy);
            Refused(() => BossActorTransplant.Apply(planPath, source, destination, Path.Combine(root, "unpinned-dummy"), false), "requires source provenance pin");

            // A dormant transformation body must not inherit an offstage
            // vertical displacement from the source arena.
            var grounded = JsonSerializer.SerializeToNode(addition)!.AsObject();
            grounded["placement_policy"] = "destination-anchor";
            WritePlan(grounded);
            string groundedOutput = Path.Combine(root, "grounded");
            Need(BossActorTransplant.Apply(planPath, source, destination, groundedOutput, false) == 1);
            var groundedMap = Msbb.Read(Path.Combine(groundedOutput, "m24_01_00_00.msb"));
            Need(Syn.Part(groundedMap, addition.destination_part).Position == Syn.Part(groundedMap, "target_anchor").Position);
            grounded["placement_policy"] = "misspelled-policy";
            WritePlan(grounded);
            Refused(() => BossActorTransplant.Apply(planPath, source, destination,
                Path.Combine(root, "bad-placement"), false), "unsupported actor placement policy");

            Console.WriteLine($"PASS: {assertions} boss actor transplant assertions");
        } finally { Directory.Delete(root, true); }
    }
}
