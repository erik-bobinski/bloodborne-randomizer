using System.Numerics;
using System.Text.Json;
using BBFormats;

internal static class BossObjectTests
{
    internal static void Run()
    {
        int assertions = 0;
        void Need(bool value, string message) { assertions++; if (!value) throw new Exception(message); }
        void Refused(Action action, string fragment) { try { action(); throw new Exception("expected object refusal: " + fragment); } catch (InvalidDataException error) { Need(error.Message.Contains(fragment), error.Message); } }
        string root = Path.Combine(Path.GetTempPath(), "bb-boss-object-" + Guid.NewGuid().ToString("N")); Directory.CreateDirectory(root);
        try {
            string source = Path.Combine(root, "source"), destination = Path.Combine(root, "destination"), plan = Path.Combine(root, "plan.json"); Directory.CreateDirectory(source); Directory.CreateDirectory(destination);
            string sourcePath = Path.Combine(source, "m23_00_00_00.msb"), destinationPath = Path.Combine(destination, "m26_00_00_00.msb");
            var donor = new Msbb();
            Syn.Enemy(donor, "source_anchor", 100, "c9000", new Vector3(10, 0, 10), new Vector3(0, 15, 0));
            var marker = Syn.Object(donor, "source_marker", 101, "o269800", "N:\\obj\\o269800.sib");
            marker.Comment = "marker"; marker.InstanceId = 7; marker.Position = new Vector3(12, 1, 13); marker.Rotation = new Vector3(10, 30, 20); marker.Scale = new Vector3(2, 3, 4);
            byte[] entityBytes = [14, 15, 16, 17]; entityBytes.CopyTo(marker.Entity, 4);
            marker.Entity[12] = 18; marker.Entity[13] = 19; marker.Entity[14] = 20; marker.Entity[15] = 21;
            var block = marker.TypeBlock!; block[0x0C] = 2; block[0x0D] = 3; block[0x0E] = 1; block[0x0F] = 1;
            for (int i = 0; i < 4; i++) { BlockBytes.I16(block, 0x10 + 2 * i, (short)(i + 1)); BlockBytes.I16(block, 0x18 + 2 * i, (short)(i + 5)); }
            marker.DrawGroups = [99, ..marker.DrawGroups[1..]]; marker.DisplayGroups = [98, ..marker.DisplayGroups[1..]]; marker.BackreadGroups = [97, ..marker.BackreadGroups[1..]];
            for (int i = 0; i < 4; i++) BlockBytes.I32(marker.Gparam!, 4 * i, 5 + i);
            MapAccess.Save(donor, sourcePath);
            var target = new Msbb();
            var anchor = Syn.Enemy(target, "destination_anchor", 200, "c1000", new Vector3(50, 0, 40), new Vector3(0, 105, 0));
            anchor.DrawGroups = [7, ..anchor.DrawGroups[1..]]; anchor.DisplayGroups = [8, ..anchor.DisplayGroups[1..]]; anchor.BackreadGroups = [9, ..anchor.BackreadGroups[1..]];
            Syn.Object(target, "existing_object", 205, "oexisting");
            Syn.Region(target, "existing_region", 210);
            Syn.Generator(target, "existing_event", 300, 301);
            MapAccess.Save(target, destinationPath);
            var sourceRead = Msbb.Read(sourcePath); var destinationRead = Msbb.Read(destinationPath);
            int readMarker = Syn.Index(sourceRead, "source_marker"), sourceAnchor = Syn.Index(sourceRead, "source_anchor");
            int destinationAnchor = Syn.Index(destinationRead, "destination_anchor"), existing = Syn.Index(destinationRead, "existing_object");
            var addition = new { source_map = "m23_00_00_00", source_part = "source_marker", source_entity_id = 101, source_provenance = new { format = "bb-boss-object-pin-v1", part_sha256 = BossObjectTransplant.Fingerprint("m23_00_00_00", sourceRead, readMarker) }, source_anchor_part = "source_anchor", source_anchor_provenance = new { format = "bb-boss-actor-pin-v1", part_sha256 = BossActorTransplant.Fingerprint("m23_00_00_00", sourceRead, sourceAnchor) }, destination_map = "m26_00_00_00", destination_part = "destination_marker", destination_entity_id = 300, destination_anchor_part = "destination_anchor", destination_anchor_provenance = new { format = "bb-boss-actor-pin-v1", part_sha256 = BossActorTransplant.Fingerprint("m26_00_00_00", destinationRead, destinationAnchor) } };
            void WritePlan(object item) => File.WriteAllText(plan, JsonSerializer.Serialize(new { boss_object_additions = new[] { item } }));
            WritePlan(addition); string output = Path.Combine(root, "output"); var applied = BossObjectTransplant.Apply(plan, source, destination, output, false); Need(applied.Count == 1 && applied[0].DestinationPart == "destination_marker", "one reviewed object applied"); BossObjectTransplant.VerifyFinal(applied, destination, output);
            var written = Msbb.Read(Path.Combine(output, "m26_00_00_00.msb")); var clone = Syn.Part(written, "destination_marker");
            Need(clone.EntityId == 300 && written.ModelNameOf(clone) == "o269800" && written.Models.Single(item => item.Type == MsbPartType.Object && item.Name == "o269800").SibPath == "N:\\obj\\o269800.sib", "object model resource retained");
            Need(Vector3.Distance(clone.Position, new Vector3(53, 1, 38)) < .001f && MathF.Abs(clone.Rotation.Y - 120) < .001f && clone.Scale == new Vector3(2,3,4), "object uses degree-relative anchor transform");
            Need(clone.DrawGroups[0] == 7 && clone.DisplayGroups[0] == 8 && clone.BackreadGroups[0] == 9, "object loading groups remain destination-owned");
            var cloneBlock = clone.TypeBlock!;
            Need(Enumerable.Range(0, 4).All(i => BlockBytes.I16(cloneBlock, 0x10 + 2 * i) == i + 1 && BlockBytes.I16(cloneBlock, 0x18 + 2 * i) == i + 5)
                && BlockBytes.I32(clone.Gparam!, 12) == 8 && cloneBlock[0x0C] == 2 && cloneBlock[0x0D] == 3 && clone.Entity[4] == 14 && clone.Entity[13] == 19 && clone.Entity[15] == 21, "object native type data retained");
            Need(BossObjectTransplant.Fingerprint("m26_00_00_00", written, Syn.Index(written, "existing_object")) == BossObjectTransplant.Fingerprint("m26_00_00_00", destinationRead, existing), "original destination object unchanged");
            var sourceBytes = File.ReadAllBytes(sourcePath);
            var destinationBytes = File.ReadAllBytes(destinationPath);
            var drift = Msbb.Read(sourcePath); Syn.Part(drift, "source_marker").Position += Vector3.UnitX; MapAccess.Save(drift, sourcePath); Refused(() => BossObjectTransplant.Apply(plan, source, destination, Path.Combine(root, "source-drift"), false), "object provenance pin drift"); File.WriteAllBytes(sourcePath, sourceBytes);
            var anchorDrift = Msbb.Read(destinationPath); Syn.Part(anchorDrift, "destination_anchor").Position += Vector3.UnitX; MapAccess.Save(anchorDrift, destinationPath); Refused(() => BossObjectTransplant.Apply(plan, source, destination, Path.Combine(root, "anchor-drift"), false), "destination object anchor provenance pin drift"); File.WriteAllBytes(destinationPath, destinationBytes);
            var nameCollision = new { addition.source_map, addition.source_part, addition.source_entity_id, addition.source_provenance, addition.source_anchor_part, addition.source_anchor_provenance, addition.destination_map, destination_part = "existing_object", addition.destination_entity_id, addition.destination_anchor_part, addition.destination_anchor_provenance }; WritePlan(nameCollision); Refused(() => BossObjectTransplant.Apply(plan, source, destination, Path.Combine(root, "name-collision"), false), "object destination Part already exists");
            var regionCollision = new { addition.source_map, addition.source_part, addition.source_entity_id, addition.source_provenance, addition.source_anchor_part, addition.source_anchor_provenance, addition.destination_map, destination_part = "region-collision", destination_entity_id = 210, addition.destination_anchor_part, addition.destination_anchor_provenance }; WritePlan(regionCollision); Refused(() => BossObjectTransplant.Apply(plan, source, destination, Path.Combine(root, "region-collision"), false), "object destination entity ID already exists");
            var eventCollision = new { addition.source_map, addition.source_part, addition.source_entity_id, addition.source_provenance, addition.source_anchor_part, addition.source_anchor_provenance, addition.destination_map, destination_part = "event-collision", destination_entity_id = 301, addition.destination_anchor_part, addition.destination_anchor_provenance }; WritePlan(eventCollision); Refused(() => BossObjectTransplant.Apply(plan, source, destination, Path.Combine(root, "event-collision"), false), "object destination entity ID already exists");
            var collisionMap = Msbb.Read(sourcePath); Syn.Collision(collisionMap, "source_collision");
            new MsbObjectBlock(Syn.Part(collisionMap, "source_marker")).CollisionPartIndex = Syn.Index(collisionMap, "source_collision"); MapAccess.Save(collisionMap, sourcePath);
            var collisionRead = Msbb.Read(sourcePath); var collisionAddition = new { addition.source_map, addition.source_part, addition.source_entity_id, source_provenance = new { format = "bb-boss-object-pin-v1", part_sha256 = BossObjectTransplant.Fingerprint("m23_00_00_00", collisionRead, Syn.Index(collisionRead, "source_marker")) }, addition.source_anchor_part, addition.source_anchor_provenance, addition.destination_map, destination_part = "foreign-collision", destination_entity_id = 302, addition.destination_anchor_part, addition.destination_anchor_provenance }; WritePlan(collisionAddition); Refused(() => BossObjectTransplant.Apply(plan, source, destination, Path.Combine(root, "foreign-collision"), false), "object source collision mapping unsupported"); File.WriteAllBytes(sourcePath, sourceBytes);
            File.WriteAllText(plan, JsonSerializer.Serialize(new { format = "bb-enemizer-plan-v2", dry_run = true, swaps = Array.Empty<object>(), boss_object_additions = new[] { addition } })); Refused(() => MapTransplant.Run(plan, destination, Path.Combine(root, "nonboss")), "boss object additions require --boss-encounters");
            Console.WriteLine($"PASS: {assertions} boss object transplant assertions");
        } finally { if (Path.GetDirectoryName(root) != Path.GetTempPath().TrimEnd(Path.DirectorySeparatorChar) || !Path.GetFileName(root).StartsWith("bb-boss-object-")) throw new Exception("unsafe cleanup path"); Directory.Delete(root, true); }
    }
}
