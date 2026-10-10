using System.Security.Cryptography;
using System.Text.Json;
using System.Text.RegularExpressions;
using SoulsFormats;

// Typed NPC behavior/Bullet roots. This proves direct FXR delivery, not recursive FXR closure.
internal static class BulletFfxRequirements
{
    static readonly JsonSerializerOptions Json = new() {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower, PropertyNameCaseInsensitive = true,
    };
    internal sealed record Requirement(string Format, string SourceMap, string SourcePart,
        int SourceEntityId, string DestinationMap, string DestinationPart, int DestinationEntityId,
        int SourceNpcParamId, int BehaviorVariationId, string SourceBehaviorParamSha256,
        string SourceBulletParamSha256, string SourceFfxFile, string DestinationFfxFile,
        List<int> RequiredEffectIds);
    internal sealed record Verified(Requirement Requirement, List<int> BehaviorIds,
        List<int> BulletIds, List<int> DirectEffectIds, List<int> ExternalBankEffectIds,
        List<int> OriginalMissingBulletIds);
    static void Need(bool condition, string message) {
        if (!condition) throw new InvalidDataException(message);
    }
    static string Hash(byte[] bytes) => Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();
    static string Leaf(string path) => Path.GetFileName(path.Replace('\\', '/'));
    static int Value(PARAM.Row row, string field) => Convert.ToInt32(row.Cells.Single(cell => cell.Def.InternalName == field).Value);
    static BinderFile Table(BND4 binder, string name) => binder.Files.Single(file => Leaf(file.Name) == name + ".param");
    static PARAM Decode(BinderFile file, PARAMDEF[] definitions) {
        var table = PARAM.Read(file.Bytes);
        table.ApplyParamdef(definitions.Single(definition => definition.ParamType == table.ParamType));
        return table;
    }
    static string Bank(string map, string file) {
        Need(Regex.IsMatch(map, @"^m\d{2}_\d{2}_\d{2}_\d{2}$")
            && file == "frpg_sfxbnd_" + map[..3] + ".ffxbnd.dcx", "Bullet FFX bank does not match actor map");
        return file;
    }
    static Dictionary<int, byte[]> Roots(string path) => BND4.Read(path).Files
        .Where(file => Regex.IsMatch(Leaf(file.Name), @"^f\d{9}\.fxr$"))
        .ToDictionary(file => int.Parse(Leaf(file.Name)[1..10]), file => file.Bytes);
    internal static List<Verified> Validate(string planPath, string gamePath, string defsPath, string? sfxPath)
    {
        using var document = JsonDocument.Parse(File.ReadAllText(planPath));
        if (!document.RootElement.TryGetProperty("boss_bullet_ffx_requirements", out var node)) return [];
        var requirements = node.Deserialize<List<Requirement>>(Json) ?? throw new InvalidDataException("invalid Bullet FFX requirements");
        Need(requirements.Count > 0 && sfxPath is not null, "Bullet FFX requirements need original SFX inputs");
        Need(requirements.Select(row => (row.DestinationMap, row.DestinationPart)).Distinct().Count() == requirements.Count,
            "duplicate Bullet FFX actor requirement");
        var binder = BND4.Read(gamePath);
        var definitions = BND4.Read(defsPath).Files.Select(file => PARAMDEF.Read(file.Bytes)).ToArray();
        var behaviorFile = Table(binder, "BehaviorParam"); var bulletFile = Table(binder, "Bullet");
        var behaviors = Decode(behaviorFile, definitions); var bullets = Decode(bulletFile, definitions);
        var npcs = Decode(Table(binder, "NpcParam"), definitions);
        var result = new List<Verified>();
        foreach (var requirement in requirements) {
            Need(requirement.Format == "bb-boss-bullet-ffx-requirement-v1", "unsupported Bullet FFX requirement format");
            Need(Hash(behaviorFile.Bytes) == requirement.SourceBehaviorParamSha256
                && Hash(bulletFile.Bytes) == requirement.SourceBulletParamSha256, "Bullet/behavior param provenance drift");
            Need(Value(npcs.Rows.Single(row => row.ID == requirement.SourceNpcParamId), "behaviorVariationId") == requirement.BehaviorVariationId,
                "Bullet FFX source NPC behavior variation drift");
            Bank(requirement.SourceMap, requirement.SourceFfxFile); Bank(requirement.DestinationMap, requirement.DestinationFfxFile);
            var bindings = new List<JsonElement>();
            foreach (string property in new[] { "boss_actor_initializations", "boss_actor_additions" })
                if (document.RootElement.TryGetProperty(property, out var actors)) bindings.AddRange(actors.EnumerateArray());
            Need(bindings.Count(actor => actor.GetProperty("source_map").GetString() == requirement.SourceMap
                && actor.GetProperty("source_part").GetString() == requirement.SourcePart
                && actor.GetProperty("source_entity_id").GetInt32() == requirement.SourceEntityId
                && actor.GetProperty("destination_map").GetString() == requirement.DestinationMap
                && actor.GetProperty("destination_part").GetString() == requirement.DestinationPart
                && actor.GetProperty("destination_entity_id").GetInt32() == requirement.DestinationEntityId
                && actor.GetProperty("source_archetype").GetProperty("npc_param_id").GetInt32() == requirement.SourceNpcParamId) == 1,
                "Bullet FFX requirement lacks an exact transplanted actor binding");
            var sourceBehaviors = behaviors.Rows.Where(row => Value(row, "variationId") == requirement.BehaviorVariationId
                && Value(row, "refType") == 1).ToList();
            Need(sourceBehaviors.Count > 0, "Bullet FFX source has no bullet behaviors");
            var visited = new HashSet<int>(); var pending = new Queue<int>(sourceBehaviors.Select(row => Value(row, "refId")));
            var effects = new HashSet<int>(); var missing = new HashSet<int>();
            while (pending.TryDequeue(out int id)) {
                if (!visited.Add(id)) continue;
                var matches = bullets.Rows.Where(row => row.ID == id).ToList();
                Need(matches.Count <= 1, "ambiguous original Bullet row");
                // Unchanged vanilla tables may contain unused dangling behavior references.
                // Record them explicitly; this witness covers existing typed projectile rows.
                if (matches.Count == 0) { missing.Add(id); continue; }
                var bullet = matches[0];
                foreach (string field in new[] { "sfxId_Bullet", "sfxId_Hit", "sfxId_Flick" }) {
                    int effect = Value(bullet, field); if (effect > 0) effects.Add(effect);
                }
                int child = Value(bullet, "HitBulletID"); if (child > 0) pending.Enqueue(child);
            }
            var sourceRoots = Roots(Path.Combine(sfxPath!, requirement.SourceFfxFile));
            var delivered = effects.Where(sourceRoots.ContainsKey).Order().ToList();
            Need(delivered.Count > 0 && delivered.SequenceEqual(requirement.RequiredEffectIds),
                "Bullet FFX roots do not exactly cover donor-bank projectile effects");
            result.Add(new Verified(requirement, sourceBehaviors.Select(row => row.ID).Order().ToList(),
                visited.Except(missing).Order().ToList(), effects.Order().ToList(), effects.Except(delivered).Order().ToList(),
                missing.Order().ToList()));
        }
        return result;
    }
    internal static void VerifyDelivered(List<Verified> verified, string gamePath, string originals, string outputSfx)
    {
        if (verified.Count == 0) return;
        var binder = BND4.Read(gamePath);
        foreach (var item in verified) {
            var requirement = item.Requirement;
            Need(Hash(Table(binder, "BehaviorParam").Bytes) == requirement.SourceBehaviorParamSha256
                && Hash(Table(binder, "Bullet").Bytes) == requirement.SourceBulletParamSha256,
                "output changed original Bullet/behavior params");
            var source = Roots(Path.Combine(originals, requirement.SourceFfxFile));
            var output = Roots(Path.Combine(outputSfx, requirement.DestinationFfxFile));
            foreach (int effect in requirement.RequiredEffectIds)
                Need(output.TryGetValue(effect, out var bytes) && source[effect].SequenceEqual(bytes),
                    "Bullet FXR was not delivered intact: " + effect);
        }
    }
}
