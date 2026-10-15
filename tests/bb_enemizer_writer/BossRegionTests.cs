using System.Numerics;
using System.Text.Json;
using BBFormats;

internal static class BossRegionTests
{
    internal static void Run()
    {
        int assertions = 0;
        void Need(bool value, string message) { assertions++; if (!value) throw new Exception(message); }
        void Refused(Action action, string fragment) {
            try { action(); throw new Exception("expected region refusal: " + fragment); }
            catch (InvalidDataException error) { Need(error.Message.Contains(fragment), error.Message); }
        }
        string root = Path.Combine(Path.GetTempPath(), "bb-boss-region-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(root);
        try {
            string source = Path.Combine(root, "source"), destination = Path.Combine(root, "destination");
            Directory.CreateDirectory(source); Directory.CreateDirectory(destination);
            string sourcePath = Path.Combine(source, "m23_00_00_00.msb");
            string destinationPath = Path.Combine(destination, "m26_00_00_00.msb");
            var donor = new Msbb();
            Syn.Enemy(donor, "source_anchor", 100, position: new Vector3(10, 0, 10), rotation: new Vector3(0, 15, 0));
            Syn.Region(donor, "source_marker", 110, new Vector3(12, 1, 13), new Vector3(10, 30, 20), MsbRegion.Cylinder, 2, 4);
            Syn.Generator(donor, "source_gen", 400, 401, "source_anchor", "source_marker", maxNum: 4, genType: 2,
                spawnParts: ["source_anchor"], spawnPoints: ["source_marker"]);
            MapAccess.Save(donor, sourcePath);

            var target = new Msbb();
            Syn.Enemy(target, "destination_anchor", 200, position: new Vector3(50, 0, 40), rotation: new Vector3(0, 105, 0));
            Syn.Region(target, "existing_region", 210, new Vector3(40, 1, 40), default, MsbRegion.Box, 3, 4, 5);
            MapAccess.Save(target, destinationPath);

            var sourceRead = Msbb.Read(sourcePath); var targetRead = Msbb.Read(destinationPath);
            int sourceAnchor = Syn.Index(sourceRead, "source_anchor");
            int targetAnchor = Syn.Index(targetRead, "destination_anchor");
            int sourceRegion = MapAccess.RegionIndex(sourceRead, "source_marker");
            int originalRegion = MapAccess.RegionIndex(targetRead, "existing_region");
            var sourceGen = Syn.Event(sourceRead, MsbEventType.Generator, "source_gen");
            var region = new {
                source_map = "m23_00_00_00", source_region = "source_marker", source_entity_id = 110,
                source_provenance = new { format = "bb-boss-region-pin-v1", region_sha256 = BossRegionTransplant.Fingerprint("m23_00_00_00", sourceRead, sourceRegion) },
                source_anchor_part = "source_anchor",
                source_anchor_provenance = new { format = "bb-boss-actor-pin-v1", part_sha256 = BossActorTransplant.Fingerprint("m23_00_00_00", sourceRead, sourceAnchor) },
                destination_map = "m26_00_00_00", destination_region = "spawned_marker", destination_entity_id = 300,
                destination_anchor_part = "destination_anchor",
                destination_anchor_provenance = new { format = "bb-boss-actor-pin-v1", part_sha256 = BossActorTransplant.Fingerprint("m26_00_00_00", targetRead, targetAnchor) },
            };
            var generator = new {
                source_map = "m23_00_00_00", source_event = "source_gen", source_event_id = 400, source_entity_id = 401,
                source_fingerprint = BossActorTransplant.GeneratorFingerprint("m23_00_00_00", sourceRead, sourceGen),
                destination_map = "m26_00_00_00", destination_event = "spawned_gen", destination_event_id = 500, destination_entity_id = 501,
                destination_part_name = "destination_anchor", destination_region_name = "spawned_marker",
                spawn_part_map = new Dictionary<string, string> { ["source_anchor"] = "destination_anchor" }, spawn_point_map = new Dictionary<string, string> { ["source_marker"] = "spawned_marker" },
            };
            string plan = Path.Combine(root, "plan.json");
            File.WriteAllText(plan, JsonSerializer.Serialize(new { boss_region_additions = new[] { region }, boss_generator_additions = new[] { generator } }));
            string output = Path.Combine(root, "output");
            var applied = BossRegionTransplant.Apply(plan, source, destination, output, false);
            Need(applied.Count == 1 && applied[0].DestinationRegion == "spawned_marker", "one reviewed region applied");
            BossActorTransplant.ApplyGeneratorsOnly(plan, source, destination, output);
            BossRegionTransplant.VerifyFinal(applied, destination, output);
            var written = Msbb.Read(Path.Combine(output, "m26_00_00_00.msb"));
            var spawned = Syn.RegionOf(written, "spawned_marker");
            Need(spawned.EntityId == 300 && spawned.Shape == MsbRegion.Cylinder
                && BlockBytes.F32(spawned.ShapeData, 0) == 2 && BlockBytes.F32(spawned.ShapeData, 4) == 4,
                "region preserves source identity and full cylinder shape");
            Need(Vector3.Distance(spawned.Position, new Vector3(53, 1, 38)) < .001f
                && MathF.Abs(spawned.Rotation.Y - 120) < .001f,
                "region uses the same anchor-relative rotation and translation as actors");
            Need(BossRegionTransplant.Fingerprint("m26_00_00_00", written, 0)
                == BossRegionTransplant.Fingerprint("m26_00_00_00", targetRead, originalRegion), "original region is byte-model stable");
            var generated = Syn.Event(written, MsbEventType.Generator, "spawned_gen");
            int spawnedIndex = MapAccess.RegionIndex(written, "spawned_marker");
            Need(generated.RegionIndex == spawnedIndex && new MsbGeneratorBlock(generated).SpawnRegion(0) == spawnedIndex,
                "generator runs after and references the reviewed added region");

            byte[] sourceBytes = File.ReadAllBytes(sourcePath), destinationBytes = File.ReadAllBytes(destinationPath);
            object Placement(string policy) => new { region.source_map, region.source_region, region.source_entity_id,
                region.source_provenance, region.source_anchor_part, region.source_anchor_provenance,
                region.destination_map, region.destination_region, region.destination_entity_id,
                region.destination_anchor_part, region.destination_anchor_provenance, placement_policy = policy };
            File.WriteAllText(plan, JsonSerializer.Serialize(new { boss_region_additions = new[] { Placement("destination-anchor") } }));
            string anchoredOutput = Path.Combine(root, "anchored-output");
            var anchored = BossRegionTransplant.Apply(plan, source, destination, anchoredOutput, false);
            BossRegionTransplant.VerifyFinal(anchored, destination, anchoredOutput);
            var anchoredRegion = Syn.RegionOf(Msbb.Read(Path.Combine(anchoredOutput, "m26_00_00_00.msb")), "spawned_marker");
            Need(anchoredRegion.Position == targetRead.Parts[targetAnchor].Position && anchoredRegion.Shape == MsbRegion.Cylinder,
                "destination-anchor placement removes source arena offsets and preserves shape");
            File.WriteAllText(plan, JsonSerializer.Serialize(new { boss_region_additions = new[] { Placement("unsupported") } }));
            Refused(() => BossRegionTransplant.Read(plan, false), "unsupported region placement policy");
            File.WriteAllText(plan, JsonSerializer.Serialize(new { boss_region_additions = new[] { region }, boss_generator_additions = new[] { generator } }));
            var regionDrift = Msbb.Read(sourcePath); regionDrift.Regions.Single().Position += Vector3.UnitY; MapAccess.Save(regionDrift, sourcePath);
            Refused(() => BossRegionTransplant.Apply(plan, source, destination, Path.Combine(root, "region-drift"), false), "region provenance pin drift");
            File.WriteAllBytes(sourcePath, sourceBytes);
            var sourceDrift = Msbb.Read(sourcePath); Syn.Part(sourceDrift, "source_anchor").Position += Vector3.UnitX; MapAccess.Save(sourceDrift, sourcePath);
            Refused(() => BossRegionTransplant.Apply(plan, source, destination, Path.Combine(root, "source-drift"), false), "source region anchor provenance pin drift");
            File.WriteAllBytes(sourcePath, sourceBytes);
            var destinationDrift = Msbb.Read(destinationPath); Syn.Part(destinationDrift, "destination_anchor").Position += Vector3.UnitZ; MapAccess.Save(destinationDrift, destinationPath);
            Refused(() => BossRegionTransplant.Apply(plan, source, destination, Path.Combine(root, "destination-drift"), false), "destination region anchor provenance pin drift");
            File.WriteAllBytes(destinationPath, destinationBytes);

            var nameCollision = new { region.source_map, region.source_region, region.source_entity_id, region.source_provenance,
                region.source_anchor_part, region.source_anchor_provenance, region.destination_map, destination_region = "existing_region",
                region.destination_entity_id, region.destination_anchor_part, region.destination_anchor_provenance };
            File.WriteAllText(plan, JsonSerializer.Serialize(new { boss_region_additions = new[] { nameCollision } }));
            Refused(() => BossRegionTransplant.Apply(plan, source, destination, Path.Combine(root, "name-collision"), false), "region destination name already exists");
            var idCollision = new { region.source_map, region.source_region, region.source_entity_id, region.source_provenance,
                region.source_anchor_part, region.source_anchor_provenance, region.destination_map, region.destination_region,
                destination_entity_id = 200, region.destination_anchor_part, region.destination_anchor_provenance };
            File.WriteAllText(plan, JsonSerializer.Serialize(new { boss_region_additions = new[] { idCollision } }));
            Refused(() => BossRegionTransplant.Apply(plan, source, destination, Path.Combine(root, "id-collision"), false), "region destination entity ID already exists");
            File.WriteAllText(plan, JsonSerializer.Serialize(new { boss_region_additions = new[] { region, region } }));
            Refused(() => BossRegionTransplant.Read(plan, false), "duplicate region destination name");
            var unbound = new { region.source_map, region.source_region, region.source_entity_id, region.source_provenance,
                region.source_anchor_part, region.source_anchor_provenance, region.destination_map, destination_region = "unbound_marker",
                destination_entity_id = -1, region.destination_anchor_part, region.destination_anchor_provenance };
            File.WriteAllText(plan, JsonSerializer.Serialize(new { boss_region_additions = new[] { unbound } }));
            var unboundOutput = Path.Combine(root, "unbound-output");
            var unboundApplied = BossRegionTransplant.Apply(plan, source, destination, unboundOutput, false);
            Need(unboundApplied.Single().DestinationEntityId == -1
                && MapAccess.HasRegion(Msbb.Read(Path.Combine(unboundOutput, "m26_00_00_00.msb")), "unbound_marker"),
                "unbound source-style region identity remains name-addressable");

            string nonBossPlan = Path.Combine(root, "nonboss.json");
            File.WriteAllText(nonBossPlan, JsonSerializer.Serialize(new {
                format = "bb-enemizer-plan-v2", dry_run = true, swaps = Array.Empty<object>(), boss_region_additions = new[] { region },
            }));
            Refused(() => MapTransplant.Run(nonBossPlan, destination, Path.Combine(root, "nonboss-output")),
                "boss region additions require --boss-encounters");
            Console.WriteLine($"PASS: {assertions} boss region transplant assertions");
        }
        finally {
            if (Path.GetDirectoryName(root) != Path.GetTempPath().TrimEnd(Path.DirectorySeparatorChar)
                || !Path.GetFileName(root).StartsWith("bb-boss-region-")) throw new Exception("unsafe cleanup path");
            Directory.Delete(root, true);
        }
    }
}
