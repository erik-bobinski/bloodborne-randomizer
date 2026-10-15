using System.Numerics;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using BBFormats;

// Adds only reviewed source regions. Region geometry is copied exactly; only
// the explicitly named destination identity and anchor-relative transform vary.
internal static class BossRegionTransplant
{
    static readonly JsonSerializerOptions Json = new() {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        PropertyNameCaseInsensitive = true,
        WriteIndented = true,
        // Preserve reviewed provenance hashes on every host platform.
        NewLine = "\r\n",
    };

    internal sealed record RegionProvenance(string Format, string RegionSha256);
    internal sealed record AnchorProvenance(string Format, string PartSha256);
    internal sealed record Addition(
        string SourceMap, string SourceRegion, int SourceEntityId, RegionProvenance SourceProvenance,
        string SourceAnchorPart, AnchorProvenance SourceAnchorProvenance,
        string DestinationMap, string DestinationRegion, int DestinationEntityId,
        string DestinationAnchorPart, AnchorProvenance DestinationAnchorProvenance,
        string? PlacementPolicy = null);
    internal sealed record Applied(string DestinationMap, string DestinationRegion, int DestinationEntityId,
        string OutputRegionSha256);

    static void Need(bool value, string why) { if (!value) throw new InvalidDataException(why); }
    static string Bare(string map) => map.EndsWith(".msb.dcx", StringComparison.OrdinalIgnoreCase) ? map[..^8]
        : map.EndsWith(".msb", StringComparison.OrdinalIgnoreCase) ? map[..^4] : map;
    static string Hash(byte[] bytes) => Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();
    static void RequireHash(string? hash, string what) => Need(hash is { Length: 64 }
        && hash.All(c => char.IsAsciiHexDigit(c) && !char.IsUpper(c)), $"invalid {what} SHA256");
    static string Resolve(string root, string map) {
        Need(Path.GetFileName(map) == map && Bare(map).StartsWith("m", StringComparison.Ordinal), "invalid region map name");
        string bare = Bare(map);
        foreach (string ext in new[] { ".msb.dcx", ".msb" }) {
            string path = Path.Combine(root, bare + ext);
            if (File.Exists(path)) return path;
        }
        throw new FileNotFoundException("no MSBB for region addition " + map);
    }
    // Part of the region provenance pin; shape data is all f32.
    static object CanonicalShape(MsbRegion region) {
        byte[] data = region.ShapeData;
        return region.Shape switch {
            MsbRegion.Point => new { type = "point" },
            MsbRegion.Circle => new { type = "circle", radius = BlockBytes.F32(data, 0) },
            MsbRegion.Sphere => new { type = "sphere", radius = BlockBytes.F32(data, 0) },
            MsbRegion.Cylinder => new { type = "cylinder", radius = BlockBytes.F32(data, 0), height = BlockBytes.F32(data, 4) },
            MsbRegion.Box => new { type = "box", width = BlockBytes.F32(data, 0), depth = BlockBytes.F32(data, 4), height = BlockBytes.F32(data, 8) },
            _ => throw new InvalidDataException("unsupported MSBB region shape"),
        };
    }
    static object CanonicalRegion(string map, string label, MsbRegion region) => new {
        format = "bb-boss-region-pin-v1", map = Bare(map), name = label, entity_id = region.EntityId,
        shape = CanonicalShape(region), position = MapAccess.Values(region.Position), rotation = MapAccess.Values(region.Rotation),
    };
    internal static string Fingerprint(string map, Msbb msb, int index) =>
        Hash(Encoding.UTF8.GetBytes(JsonSerializer.Serialize(CanonicalRegion(map, msb.RegionLabels()[index], msb.Regions[index]), Json)));
    static int Region(Msbb map, string name, string role) => MapAccess.RequireRegion(map, name, role);
    static MsbPart Anchor(Msbb map, string name, out int index, string role) {
        index = MapAccess.PartIndex(map, name);
        Need(index >= 0, $"missing or ambiguous {role} anchor Part {name}"); return map.Parts[index];
    }
    static void RequireAnchor(string map, Msbb msb, int anchor, AnchorProvenance provenance, string role) {
        Need(provenance is not null && provenance.Format == "bb-boss-actor-pin-v1", $"unsupported {role} anchor provenance format");
        var expected = provenance ?? throw new InvalidDataException($"missing {role} anchor provenance");
        RequireHash(expected.PartSha256, role + " anchor provenance");
        Need(expected.PartSha256 == BossActorTransplant.Fingerprint(map, msb, anchor),
            $"{map}:{msb.PartLabels()[anchor]}: {role} anchor provenance pin drift");
    }
    static void RequireUnique(IEnumerable<Addition> additions) {
        Need(additions.Select(item => (Bare(item.DestinationMap), item.DestinationRegion)).Distinct().Count() == additions.Count(),
            "duplicate region destination name");
        var bound = additions.Where(item => item.DestinationEntityId >= 0).ToList();
        Need(bound.Select(item => (Bare(item.DestinationMap), item.DestinationEntityId)).Distinct().Count() == bound.Count,
            "duplicate region destination entity ID");
    }

    internal static List<Addition> Read(string planPath, bool required) {
        using var doc = JsonDocument.Parse(File.ReadAllText(planPath));
        if (!doc.RootElement.TryGetProperty("boss_region_additions", out var node)) {
            Need(!required, "missing boss_region_additions"); return [];
        }
        var additions = node.Deserialize<List<Addition>>(Json) ?? throw new InvalidDataException("invalid boss_region_additions");
        Need(additions.Count > 0, "boss_region_additions must not be empty");
        Need(additions.All(item => item.PlacementPolicy is null or "source-relative" or "destination-anchor"),
            "unsupported region placement policy");
        RequireUnique(additions); return additions;
    }
    internal static void ValidatePlan(string planPath, bool required) { _ = Read(planPath, required); }

    static void RequireCurrentOriginalRegions(Msbb original, Msbb current, string map) {
        Need(current.Regions.Count == original.Regions.Count,
            "region output contains undeclared pre-existing additions");
        for (int index = 0; index < original.Regions.Count; index++)
            Need(Fingerprint(map, current, index) == Fingerprint(map, original, index),
                "region output changed an original region before reviewed additions");
    }
    static void VerifyFinalMap(string originalPath, string outputPath, string map, IReadOnlyList<Applied> expected) {
        var original = Msbb.Read(originalPath); var check = Msbb.Read(outputPath);
        Need(check.Regions.Count == original.Regions.Count + expected.Count,
            "region round-trip count differs");
        for (int index = 0; index < original.Regions.Count; index++)
            Need(Fingerprint(map, check, index) == Fingerprint(map, original, index),
                "region round-trip changed an original region or order");
        foreach (var item in expected) {
            int region = Region(check, item.DestinationRegion, "persisted destination");
            Need(check.Regions[region].EntityId == item.DestinationEntityId && Fingerprint(map, check, region) == item.OutputRegionSha256,
                "region round-trip changed a reviewed addition");
        }
    }

    // sourceMaps and destinationMaps remain original inputs. outputMaps may
    // contain primary/actor writes, but destination anchor evidence is always
    // read from destinationMaps before those writes.
    internal static List<Applied> Apply(string planPath, string sourceMaps, string destinationMaps,
        string outputMaps, bool required) {
        var additions = Read(planPath, required);
        if (additions.Count == 0) return [];
        var sources = new Dictionary<string, Msbb>(StringComparer.Ordinal);
        var targets = new Dictionary<string, (Msbb Original, Msbb Current, string OriginalPath, string OutputPath,
            List<Applied> Expected)>(StringComparer.Ordinal);
        Msbb Source(string map) {
            string key = Bare(map); if (!sources.TryGetValue(key, out var value))
                sources[key] = value = Msbb.Read(Resolve(sourceMaps, key)); return value;
        }
        (Msbb Original, Msbb Current, string OriginalPath, string OutputPath, List<Applied> Expected) Target(string map) {
            string key = Bare(map); if (targets.TryGetValue(key, out var value)) return value;
            string originalPath = Resolve(destinationMaps, key), outputPath = Path.Combine(outputMaps, Path.GetFileName(originalPath));
            var original = Msbb.Read(originalPath);
            var current = File.Exists(outputPath) ? Msbb.Read(outputPath) : Msbb.Read(originalPath);
            RequireCurrentOriginalRegions(original, current, key);
            value = (original, current, originalPath, outputPath, []); targets[key] = value; return value;
        }
        foreach (var add in additions) {
            Need(!string.IsNullOrWhiteSpace(add.SourceRegion) && !string.IsNullOrWhiteSpace(add.DestinationRegion),
                "invalid region identity");
            var sourceMap = Source(add.SourceMap);
            int sourceIndex = Region(sourceMap, add.SourceRegion, "source");
            var source = sourceMap.Regions[sourceIndex];
            Need(source.EntityId == add.SourceEntityId, $"{add.SourceMap}:{add.SourceRegion}: region entity provenance drift");
            Need(add.SourceProvenance is not null && add.SourceProvenance.Format == "bb-boss-region-pin-v1",
                "unsupported region provenance format");
            var regionProvenance = add.SourceProvenance ?? throw new InvalidDataException("missing region provenance");
            RequireHash(regionProvenance.RegionSha256, "region provenance");
            Need(regionProvenance.RegionSha256 == Fingerprint(add.SourceMap, sourceMap, sourceIndex),
                $"{add.SourceMap}:{add.SourceRegion}: region provenance pin drift");
            var sourceAnchor = Anchor(sourceMap, add.SourceAnchorPart, out int sourceAnchorIndex, "source region");
            RequireAnchor(add.SourceMap, sourceMap, sourceAnchorIndex, add.SourceAnchorProvenance, "source region");
            var target = Target(add.DestinationMap);
            // Use this original anchor only for evidence and geometry. The staged
            // map may already carry an NPC/init transplant, but it may not pick a
            // different location or a replacement anchor to satisfy this region.
            var destinationAnchor = Anchor(target.Original, add.DestinationAnchorPart, out int destinationAnchorIndex, "destination region");
            RequireAnchor(add.DestinationMap, target.Original, destinationAnchorIndex, add.DestinationAnchorProvenance, "destination region");
            Need(!MapAccess.HasRegion(target.Current, add.DestinationRegion),
                "region destination name already exists");
            if (add.DestinationEntityId >= 0)
                Need(!MapAccess.EntityIds(target.Current).Contains(add.DestinationEntityId),
                    "region destination entity ID already exists");
            var clone = source.Clone();
            float yaw = destinationAnchor.Rotation.Y - sourceAnchor.Rotation.Y;
            clone.Name = add.DestinationRegion; clone.EntityId = add.DestinationEntityId;
            clone.Position = add.PlacementPolicy == "destination-anchor" ? destinationAnchor.Position
                : destinationAnchor.Position + BossActorTransplant.RotateOffset(source.Position - sourceAnchor.Position, yaw);
            clone.Rotation = source.Rotation + new Vector3(0, yaw, 0);
            int added = target.Current.AddRegion(clone);
            target.Expected.Add(new Applied(Bare(add.DestinationMap), add.DestinationRegion, clone.EntityId,
                Fingerprint(Bare(add.DestinationMap), target.Current, added)));
        }
        foreach (var (map, target) in targets) {
            Directory.CreateDirectory(Path.GetDirectoryName(target.OutputPath)!);
            MapAccess.Save(target.Current, target.OutputPath);
            VerifyFinalMap(target.OriginalPath, target.OutputPath, map, target.Expected);
        }
        return targets.Values.SelectMany(item => item.Expected).OrderBy(item => item.DestinationMap, StringComparer.Ordinal)
            .ThenBy(item => item.DestinationRegion, StringComparer.Ordinal).ToList();
    }

    internal static void VerifyFinal(IEnumerable<Applied> additions, string destinationMaps, string outputMaps) {
        foreach (var group in additions.GroupBy(item => Bare(item.DestinationMap), StringComparer.Ordinal)) {
            string original = Resolve(destinationMaps, group.Key);
            string output = Path.Combine(outputMaps, Path.GetFileName(original));
            Need(File.Exists(output), "region final output map missing");
            VerifyFinalMap(original, output, group.Key, group.ToList());
        }
    }

    internal static int Inspect(string path) {
        var map = Msbb.Read(path); string name = Bare(Path.GetFileName(path));
        var labels = map.RegionLabels();
        Console.WriteLine(JsonSerializer.Serialize(new {
            format = "bb-boss-region-pins-v1", map = name, map_sha256 = Hash(File.ReadAllBytes(path)),
            regions = Enumerable.Range(0, map.Regions.Count).OrderBy(i => labels[i], StringComparer.Ordinal).Select(i => new {
                name = labels[i], entity_id = map.Regions[i].EntityId, fingerprint = Fingerprint(name, map, i),
                shape = CanonicalShape(map.Regions[i]), position = MapAccess.Values(map.Regions[i].Position),
                rotation = MapAccess.Values(map.Regions[i].Rotation),
            }),
        }, Json));
        return 0;
    }
}
