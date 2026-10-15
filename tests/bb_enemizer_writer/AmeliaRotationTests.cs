using System.Numerics;
using System.Text.Json;
using System.Text.Json.Nodes;
using BBFormats;

internal static class AmeliaRotationTests
{
    internal static void Run()
    {
        string root = Path.Combine(Path.GetTempPath(), "bb-amelia-rotation-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(root);
        try {
            string source = Path.Combine(root, "source"), destination = Path.Combine(root, "destination"), output = Path.Combine(root, "output");
            foreach (string path in new[] { source, destination, output }) Directory.CreateDirectory(path);
            var donor = new Msbb();
            Syn.Model(donor, MsbPartType.Enemy, "c5020");
            Syn.Enemy(donor, "amelia", 2400800, "c5020", npc: 502000, think: 502000, chara: 0);
            string sourcePath = Path.Combine(source, "m24_00_00_00.msb");
            MapAccess.Save(donor, sourcePath);
            donor = Msbb.Read(sourcePath);
            var arena = new Msbb();
            Syn.Model(arena, MsbPartType.Enemy, "c5000");
            Syn.Enemy(arena, "boss", 2410800, "c5000", position: new Vector3(11, 22, 33), rotation: new Vector3(7, -73, 13));
            string arenaPath = Path.Combine(destination, "m24_01_00_00.msb"), outputPath = Path.Combine(output, "m24_01_00_00.msb");
            MapAccess.Save(arena, arenaPath);
            arena = Msbb.Read(arenaPath);
            var target = Syn.Part(arena, "boss");
            target.ModelIndex = Syn.Model(arena, MsbPartType.Enemy, "c5020");
            var enemy = new MsbEnemyBlock(target); enemy.NpcParamId = enemy.ThinkParamId = 502000; enemy.CharaInitId = 0;
            MapAccess.Save(arena, outputPath);
            var init = Syn.EnemyOf(donor, "amelia");
            var plan = JsonSerializer.SerializeToNode(new { boss_actor_initializations = new[] { new {
                source_map = "m24_00_00_00", source_part = "amelia", source_entity_id = 2400800,
                source_archetype = new { model_name = "c5020", npc_param_id = 502000, think_param_id = 502000, chara_init_id = 0 },
                source_provenance = new { format = "bb-boss-actor-pin-v1", part_sha256 = BossActorTransplant.Fingerprint("m24_00_00_00", donor, Syn.Index(donor, "amelia")) },
                source_initialization = new { talk_id = init.TalkId, unk_t18 = init.UnkT18, init_anim_id = init.InitAnimId, damage_anim_id = init.DamageAnimId },
                destination_map = "m24_01_00_00", destination_part = "boss", destination_entity_id = 2410800,
                destination_yaw_offset_degrees = 180,
            } } })!;
            string planPath = Path.Combine(root, "plan.json");
            File.WriteAllText(planPath, plan.ToJsonString());
            for (int repeat = 0; repeat < 2; repeat++) {
                BossActorTransplant.ApplyActorsAndPrimary(planPath, source, destination, output, false);
                var persisted = Syn.Part(Msbb.Read(outputPath), "boss");
                if (persisted.Rotation != new Vector3(7, 107, 13) || persisted.Position != new Vector3(11, 22, 33))
                    throw new Exception("Amelia rotation did not preserve the original arena basis on repeated writes");
            }
            foreach (string mutation in new[] { "offset", "source-map", "source-entity", "model", "npc", "think", "chara", "native" }) {
                var changed = plan.DeepClone(); var row = changed["boss_actor_initializations"]![0]!;
                switch (mutation) {
                    case "offset": row["destination_yaw_offset_degrees"] = 90; break;
                    case "source-map": row["source_map"] = "m33_00_00_00"; break;
                    case "source-entity": row["source_entity_id"] = 2400801; break;
                    case "model": row["source_archetype"]!["model_name"] = "c5030"; break;
                    case "npc": row["source_archetype"]!["npc_param_id"] = 503000; break;
                    case "think": row["source_archetype"]!["think_param_id"] = 503000; break;
                    case "chara": row["source_archetype"]!["chara_init_id"] = 1; break;
                    case "native": row["destination_entity_id"] = 2400800; break;
                }
                File.WriteAllText(planPath, changed.ToJsonString());
                bool rejected = false;
                try { BossActorTransplant.ReadPrimaryInitializations(planPath, true); }
                catch (InvalidDataException) { rejected = true; }
                if (!rejected) throw new Exception("Amelia rotation accepted unsupported " + mutation);
            }
            Console.WriteLine("PASS: Amelia MSB rotation round trips, repeat application and eight provenance refusals");
        } finally { Directory.Delete(root, true); }
    }
}
