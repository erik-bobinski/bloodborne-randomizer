using System.Numerics;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using BBFormats;

// Adds source-pinned MSBB Objects used by reviewed encounter controllers.
// Objects retain their donor model/type data. Their loading groups are copied
// from the destination anchor, because group masks describe destination map
// streaming/visibility rather than an object model's model-point geometry.
internal static class BossObjectTransplant
{
    // Preserve reviewed Windows provenance hashes on every host platform.
    static readonly JsonSerializerOptions Json = new() { PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower, PropertyNameCaseInsensitive = true, WriteIndented = true, NewLine = "\r\n" };
    internal sealed record ObjectProvenance(string Format, string PartSha256);
    internal sealed record AnchorProvenance(string Format, string PartSha256);
    internal sealed record Addition(string SourceMap, string SourcePart, int SourceEntityId, ObjectProvenance SourceProvenance,
        string SourceAnchorPart, AnchorProvenance SourceAnchorProvenance, string DestinationMap, string DestinationPart,
        int DestinationEntityId, string DestinationAnchorPart, AnchorProvenance DestinationAnchorProvenance);
    internal sealed record Applied(string DestinationMap, string DestinationPart, int DestinationEntityId, string OutputPartSha256);

    static void Need(bool value, string why) { if (!value) throw new InvalidDataException(why); }
    static string Bare(string map) => map.EndsWith(".msb.dcx", StringComparison.OrdinalIgnoreCase) ? map[..^8] : map.EndsWith(".msb", StringComparison.OrdinalIgnoreCase) ? map[..^4] : map;
    static string Hash(byte[] bytes) => Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();
    static void RequireHash(string? hash, string what) => Need(hash is { Length: 64 } && hash.All(c => char.IsAsciiHexDigit(c) && !char.IsUpper(c)), $"invalid {what} SHA256");
    static string Resolve(string root, string map) {
        Need(Path.GetFileName(map) == map && Bare(map).StartsWith("m", StringComparison.Ordinal), "invalid object map name");
        foreach (var ext in new[] { ".msb.dcx", ".msb" }) { var path = Path.Combine(root, Bare(map) + ext); if (File.Exists(path)) return path; }
        throw new FileNotFoundException("no MSBB for object addition " + map);
    }
    static List<int> ObjectIndices(Msbb map) => Enumerable.Range(0, map.Parts.Count).Where(i => map.Parts[i].Type == MsbPartType.Object).ToList();
    static List<MsbModel> ObjectModels(Msbb map) => map.Models.Where(model => model.Type == MsbPartType.Object).ToList();
    static object CanonicalModel(MsbModel model) => new { name = model.Name, sib_path = model.SibPath };
    static string ModelState(MsbModel model) => JsonSerializer.Serialize(CanonicalModel(model), Json);
    // Part of the object provenance pin; type-block field widths were fixed by
    // reproducing every object pin of the 24 main maps.
    static object CanonicalObject(string map, Msbb msb, int index) {
        var item = msb.Parts[index]; var block = item.TypeBlock!; var objectBlock = new MsbObjectBlock(item); var gparam = item.Gparam!;
        var labels = msb.PartLabels(); string modelName = msb.ModelNameOf(item)!;
        var models = ObjectModels(msb).Where(model => model.Name == modelName).ToList();
        Need(models.Count == 1, $"{Bare(map)}:{labels[index]}: missing or ambiguous object model {modelName}");
        return new {
            format = "bb-boss-object-pin-v1", map = Bare(map), name = labels[index], entity_id = item.EntityId,
            description = item.Comment, instance_id = item.InstanceId, model_name = modelName, model = CanonicalModel(models[0]), sib_path = item.SibPath,
            position = MapAccess.Values(item.Position), rotation = MapAccess.Values(item.Rotation), scale = MapAccess.Values(item.Scale),
            draw_groups = item.DrawGroups, disp_groups = item.DisplayGroups, backread_groups = item.BackreadGroups,
            unk_e04 = item.Entity[4], unk_e05 = item.Entity[5], unk_e06 = item.Entity[6], unk_e07 = item.Entity[7],
            lantern_id = item.Entity[12], lod_param_id = item.Entity[13], unk_e0e = item.Entity[14], unk_e0f = item.Entity[15],
            collision_name = MapAccess.Label(labels, objectBlock.CollisionPartIndex), break_term = objectBlock.BreakTerm, net_sync_type = block[0x0D],
            collision_filter = block[0x0E] != 0, set_main_obj_structure_booleans = block[0x0F] != 0,
            anim_ids = AnimIds(block), model_sfx_param_relative_ids = ModelSfxParamRelativeIds(block),
            gparam = Gparam(gparam),
        };
    }
    static short[] AnimIds(byte[] block) => Enumerable.Range(0, 4).Select(i => BlockBytes.I16(block, 0x10 + 2 * i)).ToArray();
    static short[] ModelSfxParamRelativeIds(byte[] block) => Enumerable.Range(0, 4).Select(i => BlockBytes.I16(block, 0x18 + 2 * i)).ToArray();
    static object Gparam(byte[] gparam) => new { light_set_id = BlockBytes.I32(gparam, 0), fog_param_id = BlockBytes.I32(gparam, 4),
        light_scattering_id = BlockBytes.I32(gparam, 8), env_map_id = BlockBytes.I32(gparam, 12) };
    internal static string Fingerprint(string map, Msbb msb, int index) => Hash(Encoding.UTF8.GetBytes(JsonSerializer.Serialize(CanonicalObject(map, msb, index), Json)));
    static int Object(Msbb map, string name, string role) { int index = MapAccess.PartIndex(map, name); Need(index >= 0 && map.Parts[index].Type == MsbPartType.Object, $"missing or ambiguous {role} object {name}"); return index; }
    static int Anchor(Msbb map, string name, string role) { int index = MapAccess.PartIndex(map, name); Need(index >= 0, $"missing or ambiguous {role} anchor Part {name}"); return index; }
    static void RequireAnchor(string map, Msbb msb, int anchor, AnchorProvenance provenance, string role) {
        Need(provenance is not null && provenance.Format == "bb-boss-actor-pin-v1", $"unsupported {role} anchor provenance format");
        var expected = provenance ?? throw new InvalidDataException($"missing {role} anchor provenance");
        RequireHash(expected.PartSha256, role + " anchor provenance");
        Need(expected.PartSha256 == BossActorTransplant.Fingerprint(map, msb, anchor), $"{map}:{msb.PartLabels()[anchor]}: {role} anchor provenance pin drift");
    }
    static void RequireUnique(List<Addition> additions) {
        Need(additions.Select(item => (Bare(item.DestinationMap), item.DestinationPart)).Distinct().Count() == additions.Count, "duplicate object destination Part");
        Need(additions.Select(item => (Bare(item.DestinationMap), item.DestinationEntityId)).Distinct().Count() == additions.Count, "duplicate object destination entity ID");
    }
    internal static List<Addition> Read(string planPath, bool required) {
        using var doc = JsonDocument.Parse(File.ReadAllText(planPath));
        if (!doc.RootElement.TryGetProperty("boss_object_additions", out var node)) { Need(!required, "missing boss_object_additions"); return []; }
        var additions = node.Deserialize<List<Addition>>(Json) ?? throw new InvalidDataException("invalid boss_object_additions");
        Need(additions.Count > 0, "boss_object_additions must not be empty"); RequireUnique(additions); return additions;
    }
    internal static void ValidatePlan(string planPath, bool required) { _ = Read(planPath, required); }
    // The i-th original object (and object model) must still be the i-th one.
    static void RequireOriginalObjects(Msbb original, Msbb current, string map, string countWhy, string modelCountWhy, string objectWhy, string modelWhy, bool allowMoreModels) {
        var before = ObjectIndices(original); var after = ObjectIndices(current);
        Need(after.Count == before.Count, countWhy);
        var beforeModels = ObjectModels(original); var afterModels = ObjectModels(current);
        Need(allowMoreModels ? afterModels.Count >= beforeModels.Count : afterModels.Count == beforeModels.Count, modelCountWhy);
        for (var i = 0; i < before.Count; i++) Need(Fingerprint(map, original, before[i]) == Fingerprint(map, current, after[i]), objectWhy);
        for (var i = 0; i < beforeModels.Count; i++) Need(ModelState(beforeModels[i]) == ModelState(afterModels[i]), modelWhy);
    }
    static void VerifyFinalMap(string originalPath, string outputPath, string map, IReadOnlyList<Applied> expected) {
        var original = Msbb.Read(originalPath); var check = Msbb.Read(outputPath);
        var before = ObjectIndices(original); var after = ObjectIndices(check);
        Need(after.Count == before.Count + expected.Count, "object round-trip count differs");
        for (var i = 0; i < before.Count; i++) Need(Fingerprint(map, original, before[i]) == Fingerprint(map, check, after[i]), "object round-trip changed an original object or order");
        var beforeModels = ObjectModels(original); var afterModels = ObjectModels(check);
        Need(afterModels.Count >= beforeModels.Count, "object round-trip lost an original model");
        for (var i = 0; i < beforeModels.Count; i++)
            Need(ModelState(beforeModels[i]) == ModelState(afterModels[i]), "object round-trip changed an original object model or order");
        foreach (var item in expected) { int output = Object(check, item.DestinationPart, "persisted destination"); Need(check.Parts[output].EntityId == item.DestinationEntityId && Fingerprint(map, check, output) == item.OutputPartSha256, "object round-trip changed a reviewed addition"); }
    }
    internal static List<Applied> Apply(string planPath, string sourceMaps, string destinationMaps, string outputMaps, bool required) {
        var additions = Read(planPath, required); if (additions.Count == 0) return [];
        var sources = new Dictionary<string, Msbb>(StringComparer.Ordinal);
        var targets = new Dictionary<string, (Msbb Original, Msbb Current, string OriginalPath, string OutputPath, List<Applied> Expected)>(StringComparer.Ordinal);
        Msbb Source(string map) { var key = Bare(map); if (!sources.TryGetValue(key, out var result)) sources[key] = result = Msbb.Read(Resolve(sourceMaps, key)); return result; }
        (Msbb Original, Msbb Current, string OriginalPath, string OutputPath, List<Applied> Expected) Target(string map) {
            var key = Bare(map); if (targets.TryGetValue(key, out var result)) return result;
            var originalPath = Resolve(destinationMaps, key); var outputPath = Path.Combine(outputMaps, Path.GetFileName(originalPath));
            var original = Msbb.Read(originalPath); var current = File.Exists(outputPath) ? Msbb.Read(outputPath) : Msbb.Read(originalPath);
            RequireOriginalObjects(original, current, key, "object output contains undeclared pre-existing additions", "object output contains undeclared pre-existing models",
                "object output changed an original object before reviewed additions", "object output changed an original object model before reviewed additions", allowMoreModels: false);
            return targets[key] = (original, current, originalPath, outputPath, []);
        }
        foreach (var add in additions) {
            Need(add.SourceEntityId > 0 && add.DestinationEntityId > 0 && !string.IsNullOrWhiteSpace(add.SourcePart) && !string.IsNullOrWhiteSpace(add.DestinationPart), "invalid object identity");
            var sourceMap = Source(add.SourceMap); int sourceIndex = Object(sourceMap, add.SourcePart, "source"); var source = sourceMap.Parts[sourceIndex];
            Need(source.EntityId == add.SourceEntityId, $"{add.SourceMap}:{add.SourcePart}: object entity provenance drift");
            Need(add.SourceProvenance is not null && add.SourceProvenance.Format == "bb-boss-object-pin-v1", "unsupported object provenance format");
            var provenance = add.SourceProvenance ?? throw new InvalidDataException("missing object provenance");
            RequireHash(provenance.PartSha256, "object provenance"); Need(provenance.PartSha256 == Fingerprint(add.SourceMap, sourceMap, sourceIndex), $"{add.SourceMap}:{add.SourcePart}: object provenance pin drift");
            Need(new MsbObjectBlock(source).CollisionPartIndex < 0, "object source collision mapping unsupported");
            int sourceAnchorIndex = Anchor(sourceMap, add.SourceAnchorPart, "source object"); RequireAnchor(add.SourceMap, sourceMap, sourceAnchorIndex, add.SourceAnchorProvenance, "source object");
            var sourceAnchor = sourceMap.Parts[sourceAnchorIndex];
            var target = Target(add.DestinationMap); int destinationAnchorIndex = Anchor(target.Original, add.DestinationAnchorPart, "destination object"); RequireAnchor(add.DestinationMap, target.Original, destinationAnchorIndex, add.DestinationAnchorProvenance, "destination object");
            var destinationAnchor = target.Original.Parts[destinationAnchorIndex];
            Need(!MapAccess.HasPart(target.Current, add.DestinationPart), "object destination Part already exists"); Need(!MapAccess.EntityIds(target.Current).Contains(add.DestinationEntityId), "object destination entity ID already exists");
            string modelName = sourceMap.ModelNameOf(source)!;
            var model = ObjectModels(sourceMap).SingleOrDefault(item => item.Name == modelName) ?? throw new InvalidDataException("source object model missing");
            var matchingModels = ObjectModels(target.Current).Where(item => item.Name == modelName).ToList(); Need(matchingModels.Count <= 1, "ambiguous destination object model");
            if (matchingModels.Count == 1) Need(ModelState(model) == ModelState(matchingModels[0]), "destination object model provenance drift");
            // The clone is not in the destination yet, so a model insertion cannot
            // renumber it; its model index comes from the insertion's result. Its
            // only part reference (collision) is empty, checked above.
            var clone = source.Clone(); var yaw = destinationAnchor.Rotation.Y - sourceAnchor.Rotation.Y;
            clone.ModelIndex = MapAccess.EnsureModel(target.Current, model.Name, MsbPartType.Object, model.SibPath);
            clone.Name = add.DestinationPart; clone.EntityId = add.DestinationEntityId; clone.Position = destinationAnchor.Position + BossActorTransplant.RotateOffset(source.Position - sourceAnchor.Position, yaw); clone.Rotation = source.Rotation + new Vector3(0, yaw, 0);
            // Preserve destination streaming/visibility semantics, never donor map group masks.
            clone.DrawGroups = destinationAnchor.DrawGroups; clone.DisplayGroups = destinationAnchor.DisplayGroups; clone.BackreadGroups = destinationAnchor.BackreadGroups;
            int added = target.Current.AddPart(clone);
            target.Expected.Add(new Applied(Bare(add.DestinationMap), add.DestinationPart, clone.EntityId, Fingerprint(Bare(add.DestinationMap), target.Current, added)));
        }
        foreach (var (map, target) in targets) { Directory.CreateDirectory(Path.GetDirectoryName(target.OutputPath)!); MapAccess.Save(target.Current, target.OutputPath); VerifyFinalMap(target.OriginalPath, target.OutputPath, map, target.Expected); }
        return targets.Values.SelectMany(item => item.Expected).OrderBy(item => item.DestinationMap, StringComparer.Ordinal).ThenBy(item => item.DestinationPart, StringComparer.Ordinal).ToList();
    }
    internal static void VerifyFinal(IEnumerable<Applied> additions, string destinationMaps, string outputMaps) { foreach (var group in additions.GroupBy(item => Bare(item.DestinationMap), StringComparer.Ordinal)) { var original = Resolve(destinationMaps, group.Key); var output = Path.Combine(outputMaps, Path.GetFileName(original)); Need(File.Exists(output), "object final output map missing"); VerifyFinalMap(original, output, group.Key, group.ToList()); } }
    internal static int Inspect(string path) {
        var map = Msbb.Read(path); var name = Bare(Path.GetFileName(path)); var labels = map.PartLabels();
        Console.WriteLine(JsonSerializer.Serialize(new { format = "bb-boss-object-pins-v1", map = name, map_sha256 = Hash(File.ReadAllBytes(path)), objects = ObjectIndices(map).OrderBy(i => labels[i], StringComparer.Ordinal).Select(i => {
            var item = map.Parts[i]; var block = item.TypeBlock!; var objectBlock = new MsbObjectBlock(item); string modelName = map.ModelNameOf(item)!;
            return new { name = labels[i], entity_id = item.EntityId, fingerprint = Fingerprint(name, map, i), description = item.Comment, instance_id = item.InstanceId, model_name = modelName, model_sib_path = ObjectModels(map).Single(model => model.Name == modelName).SibPath, position = MapAccess.Values(item.Position), rotation = MapAccess.Values(item.Rotation), scale = MapAccess.Values(item.Scale), draw_groups = item.DrawGroups, disp_groups = item.DisplayGroups, backread_groups = item.BackreadGroups, unk_e04 = item.Entity[4], unk_e05 = item.Entity[5], unk_e06 = item.Entity[6], unk_e07 = item.Entity[7], lantern_id = item.Entity[12], lod_param_id = item.Entity[13], unk_e0e = item.Entity[14], unk_e0f = item.Entity[15], collision_name = MapAccess.Label(labels, objectBlock.CollisionPartIndex), break_term = objectBlock.BreakTerm, net_sync_type = block[0x0D], collision_filter = block[0x0E] != 0, set_main_obj_structure_booleans = block[0x0F] != 0, anim_ids = AnimIds(block), model_sfx_param_relative_ids = ModelSfxParamRelativeIds(block), gparam = Gparam(item.Gparam!) };
        }) }, Json)); return 0;
    }
}
