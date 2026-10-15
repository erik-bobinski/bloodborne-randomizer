using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using BBFormats;

// Adds only source-pinned MSBB SFX events for reviewed encounters.
// An MSBB effect id is only an event reference: this class deliberately does
// not claim that the destination FFXBND contains the referenced FXR files.
internal static class BossSfxTransplant
{
    static readonly JsonSerializerOptions Json = new() {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        PropertyNameCaseInsensitive = true,
        WriteIndented = true,
        // Preserve reviewed provenance hashes on every host platform.
        NewLine = "\r\n",
    };

    internal sealed record SfxProvenance(string Format, string EventSha256);
    internal sealed record AnchorProvenance(string Format, string PartSha256);
    internal sealed record Addition(
        string SourceMap, string SourceEvent, int SourceEventId, int SourceEntityId,
        SfxProvenance SourceProvenance, string SourceAnchorPart, AnchorProvenance SourceAnchorProvenance,
        string DestinationMap, string DestinationEvent, int DestinationEventId, int DestinationEntityId,
        string DestinationPartName, string DestinationRegionName,
        string DestinationAnchorPart, AnchorProvenance DestinationAnchorProvenance);
    internal sealed record Applied(string SourceMap, string DestinationMap, string DestinationEvent, int DestinationEventId,
        int DestinationEntityId, int EffectId, string OutputEventSha256);

    static void Need(bool value, string why) { if (!value) throw new InvalidDataException(why); }
    static string Bare(string map) => map.EndsWith(".msb.dcx", StringComparison.OrdinalIgnoreCase) ? map[..^8]
        : map.EndsWith(".msb", StringComparison.OrdinalIgnoreCase) ? map[..^4] : map;
    static string Hash(byte[] bytes) => Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();
    static void RequireHash(string? hash, string what) => Need(hash is { Length: 64 }
        && hash.All(c => char.IsAsciiHexDigit(c) && !char.IsUpper(c)), $"invalid {what} SHA256");
    static string Resolve(string root, string map) {
        Need(Path.GetFileName(map) == map && Bare(map).StartsWith("m", StringComparison.Ordinal), "invalid SFX map name");
        foreach (string ext in new[] { ".msb.dcx", ".msb" }) {
            string path = Path.Combine(root, Bare(map) + ext);
            if (File.Exists(path)) return path;
        }
        throw new FileNotFoundException("no MSBB for SFX addition " + map);
    }
    static List<MsbEvent> SfxEvents(Msbb map) => MapAccess.Events(map, MsbEventType.Sfx).ToList();
    // Part of the SFX provenance pin; reproduced for every SFX event of the 24 main maps.
    static object CanonicalSfx(string map, Msbb msb, MsbEvent item) {
        var block = new MsbSfxBlock(item);
        return new {
            format = "bb-boss-sfx-pin-v1", map = Bare(map), name = item.Name, event_id = (int)item.EventId,
            entity_id = item.EntityId, part_name = MapAccess.Label(msb.PartLabels(), item.PartIndex),
            region_name = MapAccess.Label(msb.RegionLabels(), item.RegionIndex),
            unk_e0c = item.Common[12], unk_e0d = item.Common[13], unk_e0e = item.Common[14], unk_e0f = item.Common[15],
            effect_id = block.EffectId, start_disabled = block.StartDisabled,
        };
    }
    internal static string Fingerprint(string map, Msbb msb, MsbEvent item) =>
        Hash(Encoding.UTF8.GetBytes(JsonSerializer.Serialize(CanonicalSfx(map, msb, item), Json)));
    static MsbEvent Sfx(Msbb map, string name, int eventId, int entityId, string role) {
        var rows = SfxEvents(map).Where(item => item.Name == name && (int)item.EventId == eventId && item.EntityId == entityId).ToList();
        Need(rows.Count == 1, $"missing or ambiguous {role} SFX event {name}/{eventId}/{entityId}"); return rows[0];
    }
    static int Anchor(Msbb map, string name, string role) {
        int index = MapAccess.PartIndex(map, name);
        Need(index >= 0, $"missing or ambiguous {role} anchor Part {name}"); return index;
    }
    static void RequireAnchor(string map, Msbb msb, int anchor, AnchorProvenance provenance, string role) {
        Need(provenance is not null && provenance.Format == "bb-boss-actor-pin-v1", $"unsupported {role} anchor provenance format");
        var expected = provenance ?? throw new InvalidDataException($"missing {role} anchor provenance");
        RequireHash(expected.PartSha256, role + " anchor provenance");
        Need(expected.PartSha256 == BossActorTransplant.Fingerprint(map, msb, anchor),
            $"{map}:{msb.PartLabels()[anchor]}: {role} anchor provenance pin drift");
    }
    static void RequireUnique(IReadOnlyList<Addition> additions) {
        Need(additions.Select(item => (Bare(item.DestinationMap), item.DestinationEvent)).Distinct().Count() == additions.Count,
            "duplicate SFX destination event name");
        Need(additions.Select(item => (Bare(item.DestinationMap), item.DestinationEventId)).Distinct().Count() == additions.Count,
            "duplicate SFX destination event ID");
        Need(additions.Select(item => (Bare(item.DestinationMap), item.DestinationEntityId)).Distinct().Count() == additions.Count,
            "duplicate SFX destination entity ID");
    }

    internal static List<Addition> Read(string planPath, bool required) {
        using var doc = JsonDocument.Parse(File.ReadAllText(planPath));
        if (!doc.RootElement.TryGetProperty("boss_sfx_additions", out var node)) {
            Need(!required, "missing boss_sfx_additions"); return [];
        }
        var additions = node.Deserialize<List<Addition>>(Json) ?? throw new InvalidDataException("invalid boss_sfx_additions");
        Need(additions.Count > 0, "boss_sfx_additions must not be empty"); RequireUnique(additions); return additions;
    }
    internal static void ValidatePlan(string planPath, bool required) { _ = Read(planPath, required); }

    static void RequireCurrentOriginalSfx(Msbb original, Msbb current, string map) {
        var before = SfxEvents(original); var after = SfxEvents(current);
        Need(after.Count == before.Count, "SFX output contains undeclared pre-existing additions");
        for (int index = 0; index < before.Count; index++)
            Need(Fingerprint(map, original, before[index]) == Fingerprint(map, current, after[index]),
                "SFX output changed an original SFX event before reviewed additions");
    }
    static void VerifyFinalMap(string originalPath, string outputPath, string map, IReadOnlyList<Applied> expected) {
        var original = Msbb.Read(originalPath); var check = Msbb.Read(outputPath);
        var before = SfxEvents(original); var after = SfxEvents(check);
        Need(after.Count == before.Count + expected.Count, "SFX round-trip count differs");
        for (int index = 0; index < before.Count; index++)
            Need(Fingerprint(map, original, before[index]) == Fingerprint(map, check, after[index]),
                "SFX round-trip changed an original SFX event or order");
        for (int index = 0; index < expected.Count; index++) {
            var item = expected[index];
            var output = Sfx(check, item.DestinationEvent, item.DestinationEventId, item.DestinationEntityId, "persisted destination");
            Need(Fingerprint(map, check, output) == item.OutputEventSha256, "SFX round-trip changed a reviewed addition");
            Need(Fingerprint(map, check, after[before.Count + index]) == item.OutputEventSha256,
                "SFX round-trip changed reviewed addition order");
        }
    }

    // Source and destination anchors are evidence that named map references
    // were reviewed against original maps. SFX records have no geometry to
    // transform; the part and region references are set only from the manifest.
    internal static List<Applied> Apply(string planPath, string sourceMaps, string destinationMaps,
        string outputMaps, bool required) {
        var additions = Read(planPath, required); if (additions.Count == 0) return [];
        var sources = new Dictionary<string, Msbb>(StringComparer.Ordinal);
        var targets = new Dictionary<string, (Msbb Original, Msbb Current, string OriginalPath, string OutputPath, List<Applied> Expected)>(StringComparer.Ordinal);
        Msbb Source(string map) { string key = Bare(map); if (!sources.TryGetValue(key, out var value)) sources[key] = value = Msbb.Read(Resolve(sourceMaps, key)); return value; }
        (Msbb Original, Msbb Current, string OriginalPath, string OutputPath, List<Applied> Expected) Target(string map) {
            string key = Bare(map); if (targets.TryGetValue(key, out var value)) return value;
            string originalPath = Resolve(destinationMaps, key), outputPath = Path.Combine(outputMaps, Path.GetFileName(originalPath));
            var original = Msbb.Read(originalPath); var current = File.Exists(outputPath) ? Msbb.Read(outputPath) : Msbb.Read(originalPath);
            RequireCurrentOriginalSfx(original, current, key); value = (original, current, originalPath, outputPath, []); targets[key] = value; return value;
        }
        foreach (var add in additions) {
            Need(add.SourceEventId > 0 && add.SourceEntityId > 0 && add.DestinationEventId > 0 && add.DestinationEntityId > 0
                && !string.IsNullOrWhiteSpace(add.SourceEvent) && !string.IsNullOrWhiteSpace(add.DestinationEvent), "invalid SFX identity");
            var sourceMap = Source(add.SourceMap); var source = Sfx(sourceMap, add.SourceEvent, add.SourceEventId, add.SourceEntityId, "source");
            Need(add.SourceProvenance is not null && add.SourceProvenance.Format == "bb-boss-sfx-pin-v1", "unsupported SFX provenance format");
            var provenance = add.SourceProvenance ?? throw new InvalidDataException("missing SFX provenance");
            RequireHash(provenance.EventSha256, "SFX provenance");
            Need(provenance.EventSha256 == Fingerprint(add.SourceMap, sourceMap, source),
                $"{add.SourceMap}:{add.SourceEvent}: SFX provenance pin drift");
            int sourceAnchor = Anchor(sourceMap, add.SourceAnchorPart, "source SFX"); RequireAnchor(add.SourceMap, sourceMap, sourceAnchor, add.SourceAnchorProvenance, "source SFX");
            var target = Target(add.DestinationMap); int destinationAnchor = Anchor(target.Original, add.DestinationAnchorPart, "destination SFX");
            RequireAnchor(add.DestinationMap, target.Original, destinationAnchor, add.DestinationAnchorProvenance, "destination SFX");
            string? sourcePart = MapAccess.Label(sourceMap.PartLabels(), source.PartIndex);
            string? sourceRegion = MapAccess.Label(sourceMap.RegionLabels(), source.RegionIndex);
            Need(!string.IsNullOrWhiteSpace(sourcePart) && !string.IsNullOrWhiteSpace(sourceRegion)
                && !string.IsNullOrWhiteSpace(add.DestinationPartName) && !string.IsNullOrWhiteSpace(add.DestinationRegionName),
                "SFX requires explicit source and destination Part/Region mappings");
            // Labels are unique, so "exactly one" is "present".
            Need(MapAccess.HasPart(sourceMap, sourcePart), "SFX source Part mapping is missing or ambiguous");
            Need(MapAccess.HasRegion(sourceMap, sourceRegion), "SFX source Region mapping is missing or ambiguous");
            Need(MapAccess.HasPart(target.Current, add.DestinationPartName), $"{add.DestinationMap}:{add.DestinationEvent}: SFX destination Part {add.DestinationPartName} is missing or ambiguous");
            Need(MapAccess.HasRegion(target.Current, add.DestinationRegionName), $"{add.DestinationMap}:{add.DestinationEvent}: SFX destination Region {add.DestinationRegionName} is missing or ambiguous");
            Need(!target.Current.Events.Any(item => item.Name == add.DestinationEvent), "SFX destination event name already exists");
            Need(!target.Current.Events.Any(item => (int)item.EventId == add.DestinationEventId), "SFX destination event ID already exists");
            Need(!MapAccess.EntityIds(target.Current).Contains(add.DestinationEntityId), "SFX destination entity ID already exists");
            var clone = source.Clone();
            clone.Name = add.DestinationEvent; clone.EventId = (uint)add.DestinationEventId; clone.EntityId = add.DestinationEntityId;
            clone.PartIndex = MapAccess.PartIndex(target.Current, add.DestinationPartName);
            clone.RegionIndex = MapAccess.RegionIndex(target.Current, add.DestinationRegionName);
            // Events are not referenced by index, so adding one moves nothing.
            target.Current.AddEvent(clone);
            target.Expected.Add(new Applied(Bare(add.SourceMap), Bare(add.DestinationMap), clone.Name, add.DestinationEventId,
                clone.EntityId, new MsbSfxBlock(clone).EffectId, Fingerprint(Bare(add.DestinationMap), target.Current, clone)));
        }
        foreach (var (map, target) in targets) {
            Directory.CreateDirectory(Path.GetDirectoryName(target.OutputPath)!); MapAccess.Save(target.Current, target.OutputPath);
            VerifyFinalMap(target.OriginalPath, target.OutputPath, map, target.Expected);
        }
        // The manifest order is the reviewed order within each map. Preserve
        // it here too, so VerifyFinal can prove the on-disk appended suffix.
        return additions.Select(add => targets[Bare(add.DestinationMap)].Expected.Single(item =>
            item.DestinationEvent == add.DestinationEvent && item.DestinationEventId == add.DestinationEventId
            && item.DestinationEntityId == add.DestinationEntityId)).ToList();
    }
    internal static void VerifyFinal(IEnumerable<Applied> additions, string destinationMaps, string outputMaps) {
        foreach (var group in additions.GroupBy(item => Bare(item.DestinationMap), StringComparer.Ordinal)) {
            string original = Resolve(destinationMaps, group.Key), output = Path.Combine(outputMaps, Path.GetFileName(original));
            Need(File.Exists(output), "SFX final output map missing"); VerifyFinalMap(original, output, group.Key, group.ToList());
        }
    }
    internal static int Inspect(string path) {
        var map = Msbb.Read(path); string name = Bare(Path.GetFileName(path));
        var parts = map.PartLabels(); var regions = map.RegionLabels();
        Console.WriteLine(JsonSerializer.Serialize(new {
            format = "bb-boss-sfx-pins-v1", map = name, map_sha256 = Hash(File.ReadAllBytes(path)),
            sfx = SfxEvents(map).OrderBy(item => item.Name, StringComparer.Ordinal).ThenBy(item => (int)item.EventId).Select(item => {
                var block = new MsbSfxBlock(item);
                return new {
                    name = item.Name, event_id = (int)item.EventId, entity_id = item.EntityId, fingerprint = Fingerprint(name, map, item),
                    part_name = MapAccess.Label(parts, item.PartIndex), region_name = MapAccess.Label(regions, item.RegionIndex),
                    unk_e0c = item.Common[12], unk_e0d = item.Common[13], unk_e0e = item.Common[14], unk_e0f = item.Common[15],
                    effect_id = block.EffectId, start_disabled = block.StartDisabled,
                };
            }),
        }, Json));
        return 0;
    }
}
