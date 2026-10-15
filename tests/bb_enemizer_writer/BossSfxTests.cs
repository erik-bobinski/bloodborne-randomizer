using System.Text.Json;
using BBFormats;

internal static class BossSfxTests
{
    internal static void Run()
    {
        int assertions = 0;
        void Need(bool value, string message) { assertions++; if (!value) throw new Exception(message); }
        void Refused(Action action, string fragment) {
            try { action(); throw new Exception("expected SFX refusal: " + fragment); }
            catch (InvalidDataException error) { Need(error.Message.Contains(fragment), error.Message); }
        }
        string root = Path.Combine(Path.GetTempPath(), "bb-boss-sfx-" + Guid.NewGuid().ToString("N")); Directory.CreateDirectory(root);
        try {
            string source = Path.Combine(root, "source"), destination = Path.Combine(root, "destination"), plan = Path.Combine(root, "plan.json");
            Directory.CreateDirectory(source); Directory.CreateDirectory(destination);
            string sourcePath = Path.Combine(source, "m35_00_00_00.msb"), destinationPath = Path.Combine(destination, "m34_00_00_00.msb");
            var donor = new Msbb();
            Syn.Enemy(donor, "source_anchor", 3500800, "c4030");
            Syn.Enemy(donor, "source_part", 3500801, "c4030");
            Syn.Region(donor, "source_region", -1);
            Syn.Sfx(donor, "source_sfx", 144, 3503850, "source_part", "source_region", 640320, false, 11, 12, 13, 14);
            MapAccess.Save(donor, sourcePath);
            var target = new Msbb();
            Syn.Enemy(target, "destination_anchor", 3400800, "c3400");
            Syn.Enemy(target, "destination_part", 3400801, "c3400");
            Syn.Region(target, "destination_region", -1);
            Syn.Region(target, "bound_region", 980030);
            Syn.Sfx(target, "original_sfx", 45, 3403850, "destination_part", "destination_region", 1, true);
            Syn.Generator(target, "existing_generator", 46, 3403851);
            MapAccess.Save(target, destinationPath);
            var sourceRead = Msbb.Read(sourcePath); var destinationRead = Msbb.Read(destinationPath);
            var sourceSfx = Syn.Event(sourceRead, MsbEventType.Sfx, "source_sfx"); int sourceAnchor = Syn.Index(sourceRead, "source_anchor");
            int destinationAnchor = Syn.Index(destinationRead, "destination_anchor"); var originalSfx = Syn.Event(destinationRead, MsbEventType.Sfx, "original_sfx");
            var addition = new {
                source_map = "m35_00_00_00", source_event = "source_sfx", source_event_id = 144, source_entity_id = 3503850,
                source_provenance = new { format = "bb-boss-sfx-pin-v1", event_sha256 = BossSfxTransplant.Fingerprint("m35_00_00_00", sourceRead, sourceSfx) },
                source_anchor_part = "source_anchor", source_anchor_provenance = new { format = "bb-boss-actor-pin-v1", part_sha256 = BossActorTransplant.Fingerprint("m35_00_00_00", sourceRead, sourceAnchor) },
                destination_map = "m34_00_00_00", destination_event = "ap_lf_sfx_1", destination_event_id = 900, destination_entity_id = 980027,
                destination_part_name = "destination_part", destination_region_name = "destination_region",
                destination_anchor_part = "destination_anchor", destination_anchor_provenance = new { format = "bb-boss-actor-pin-v1", part_sha256 = BossActorTransplant.Fingerprint("m34_00_00_00", destinationRead, destinationAnchor) },
            };
            var addition2 = new {
                addition.source_map, addition.source_event, addition.source_event_id, addition.source_entity_id, addition.source_provenance,
                addition.source_anchor_part, addition.source_anchor_provenance, addition.destination_map,
                destination_event = "ap_lf_sfx_2", destination_event_id = 899, destination_entity_id = 980028,
                addition.destination_part_name, addition.destination_region_name, addition.destination_anchor_part, addition.destination_anchor_provenance,
            };
            void WritePlan(params object[] items) => File.WriteAllText(plan, JsonSerializer.Serialize(new { boss_sfx_additions = items }));
            WritePlan(addition, addition2); string output = Path.Combine(root, "output");
            var applied = BossSfxTransplant.Apply(plan, source, destination, output, false);
            Need(applied.Select(item => item.DestinationEventId).SequenceEqual(new[] { 900, 899 })
                && applied.Select(item => item.DestinationEntityId).SequenceEqual(new[] { 980027, 980028 }),
                "reviewed SFX additions retain manifest order even when EventIDs descend");
            BossSfxTransplant.VerifyFinal(applied, destination, output);
            var written = Msbb.Read(Path.Combine(output, "m34_00_00_00.msb"));
            var sfx = MapAccess.Events(written, MsbEventType.Sfx).ToList();
            Need(sfx.Count == 3 && sfx.Select(item => (int)item.EventId).SequenceEqual(new[] { 45, 900, 899 }),
                "SFX additions append in reviewed order after preserved native SFX order");
            var clone = sfx.Single(item => item.Name == "ap_lf_sfx_1"); var cloneBlock = new MsbSfxBlock(clone);
            Need(clone.EventId == 900 && clone.EntityId == 980027 && clone.PartIndex == Syn.Index(written, "destination_part")
                && clone.RegionIndex == MapAccess.RegionIndex(written, "destination_region"),
                "SFX uses only declared destination identity and references");
            Need(cloneBlock.EffectId == 640320 && !cloneBlock.StartDisabled && clone.Common[12] == 11 && clone.Common[13] == 12 && clone.Common[14] == 13 && clone.Common[15] == 14,
                "SFX copies all source SFX event persisted fields");
            Need(BossSfxTransplant.Fingerprint("m34_00_00_00", written, sfx[0]) == BossSfxTransplant.Fingerprint("m34_00_00_00", destinationRead, originalSfx),
                "original destination SFX record remains byte-semantic identical");
            var sourceBytes = File.ReadAllBytes(sourcePath); var destinationBytes = File.ReadAllBytes(destinationPath);
            var sourceDrift = Msbb.Read(sourcePath); _ = new MsbSfxBlock(Syn.Event(sourceDrift, MsbEventType.Sfx, "source_sfx")) { EffectId = 640321 }; MapAccess.Save(sourceDrift, sourcePath);
            Refused(() => BossSfxTransplant.Apply(plan, source, destination, Path.Combine(root, "source-drift"), false), "SFX provenance pin drift"); File.WriteAllBytes(sourcePath, sourceBytes);
            var destinationDrift = Msbb.Read(destinationPath); Syn.Part(destinationDrift, "destination_anchor").EntityId++;
            MapAccess.Save(destinationDrift, destinationPath);
            Refused(() => BossSfxTransplant.Apply(plan, source, destination, Path.Combine(root, "anchor-drift"), false), "destination SFX anchor provenance pin drift"); File.WriteAllBytes(destinationPath, destinationBytes);
            var eventIdCollision = new { addition.source_map, addition.source_event, addition.source_event_id, addition.source_entity_id, addition.source_provenance, addition.source_anchor_part, addition.source_anchor_provenance, addition.destination_map, addition.destination_event, destination_event_id = 46, addition.destination_entity_id, addition.destination_part_name, addition.destination_region_name, addition.destination_anchor_part, addition.destination_anchor_provenance };
            WritePlan(eventIdCollision); Refused(() => BossSfxTransplant.Apply(plan, source, destination, Path.Combine(root, "event-id-collision"), false), "SFX destination event ID already exists");
            var entityCollision = new { addition.source_map, addition.source_event, addition.source_event_id, addition.source_entity_id, addition.source_provenance, addition.source_anchor_part, addition.source_anchor_provenance, addition.destination_map, addition.destination_event, addition.destination_event_id, destination_entity_id = 980030, addition.destination_part_name, addition.destination_region_name, addition.destination_anchor_part, addition.destination_anchor_provenance };
            WritePlan(entityCollision); Refused(() => BossSfxTransplant.Apply(plan, source, destination, Path.Combine(root, "entity-collision"), false), "SFX destination entity ID already exists");
            var missingRegion = new { addition.source_map, addition.source_event, addition.source_event_id, addition.source_entity_id, addition.source_provenance, addition.source_anchor_part, addition.source_anchor_provenance, addition.destination_map, addition.destination_event, addition.destination_event_id, addition.destination_entity_id, addition.destination_part_name, destination_region_name = "missing_region", addition.destination_anchor_part, addition.destination_anchor_provenance };
            WritePlan(missingRegion); Refused(() => BossSfxTransplant.Apply(plan, source, destination, Path.Combine(root, "missing-region"), false), "SFX destination Region missing_region is missing or ambiguous");
            File.WriteAllText(plan, JsonSerializer.Serialize(new { format = "bb-enemizer-plan-v2", dry_run = true, swaps = Array.Empty<object>(), boss_sfx_additions = new[] { addition } }));
            Refused(() => MapTransplant.Run(plan, destination, Path.Combine(root, "nonboss")), "boss SFX additions require --boss-encounters");
            Console.WriteLine($"PASS: {assertions} boss SFX transplant assertions");
        } finally {
            if (Path.GetDirectoryName(root) != Path.GetTempPath().TrimEnd(Path.DirectorySeparatorChar) || !Path.GetFileName(root).StartsWith("bb-boss-sfx-")) throw new Exception("unsafe cleanup path");
            Directory.Delete(root, true);
        }
    }
}
