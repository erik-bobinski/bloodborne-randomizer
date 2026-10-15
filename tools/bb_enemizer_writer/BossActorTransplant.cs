using System.Numerics;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using BBFormats;

// Adds reviewed combat actors and MSB generator events. There is deliberately
// no native ID allocator: every output name and ID is witnessed in the plan.
internal static class BossActorTransplant
{
    static readonly JsonSerializerOptions Json = new() {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        PropertyNameCaseInsensitive = true,
        WriteIndented = true,
        // Reviewed provenance pins were generated with Windows JSON newlines.
        NewLine = "\r\n",
    };
    internal sealed record Addition(
        string SourceMap, string SourcePart, string SourceAnchorPart, int SourceEntityId,
        Archetype SourceArchetype, string DestinationMap, string DestinationAnchorPart,
        string DestinationPart, int DestinationEntityId,
        string? SourcePartKind = null, string? MaterializeAs = null,
        SourceProvenance? SourceProvenance = null, SourceInitialization? SourceInitialization = null,
        string? PlacementPolicy = null);
    internal sealed record SourceProvenance(string Format, string PartSha256, string AnchorSha256);
    internal sealed record SourceInitialization(int TalkId, int UnkT18, int InitAnimId, int DamageAnimId);
    internal sealed record PrimaryProvenance(string Format, string PartSha256);
    internal sealed record PrimaryInitialization(
        string SourceMap, string SourcePart, int SourceEntityId, Archetype SourceArchetype,
        PrimaryProvenance SourceProvenance, SourceInitialization SourceInitialization,
        string DestinationMap, string DestinationPart, int DestinationEntityId,
        int? DestinationTalkIdOverride = null, int? DestinationYawOffsetDegrees = null);
    sealed record PrimarySwap(string LogicalKey, List<string> DestinationKeys, Archetype Target, Archetype? UnscaledTarget);
    sealed record PrimaryPlan(string Format, bool DryRun, List<PrimarySwap> Swaps, PrimaryScaling Scaling);
    sealed record PrimaryScaling(bool Enabled, string Mechanism, int ChangeCount, bool Applied, List<PrimaryScale> Changes);
    sealed record PrimaryScale(string LogicalKey, int SourceNpcParamId, int ClonedNpcParamId,
        string SpEffectSlot, int MintedSpEffectId, double HaveSoulRate, int SourceLevel,
        int DestinationLevel, double HpMultiplier, double AttackMultiplier, double DefenseMultiplier);
    sealed record ScalingReport(string Format, bool Applied, string SourcePlanSha256,
        string OutputPlanSha256, string OutputGameparamSha256, List<PrimaryScale> Changes,
        List<HelperReport>? HelperChanges = null);
    internal sealed record HelperScale(string ParentLogicalKey,
        string SourceMap, string SourcePart, int SourceEntityId, Archetype SourceArchetype,
        SourceProvenance SourceProvenance, SourceInitialization SourceInitialization,
        string DestinationMap, string DestinationPart, int DestinationEntityId,
        int ClonedNpcParamId, string SpEffectSlot);
    sealed record HelperReport(string ParentLogicalKey, int SourceNpcParamId, int ClonedNpcParamId,
        int SourceLevel, int DestinationLevel, string SpEffectSlot, int MintedSpEffectId);
    internal sealed record GeneratorAddition(
        string SourceMap, string SourceEvent, int SourceEventId, int SourceEntityId, string SourceFingerprint,
        string DestinationMap, string DestinationEvent, int DestinationEventId, int DestinationEntityId,
        string? DestinationPartName, string? DestinationRegionName,
        Dictionary<string, string> SpawnPartMap, Dictionary<string, string> SpawnPointMap);

    static void Need(bool value, string why) { if (!value) throw new InvalidDataException(why); }
    static string Bare(string map) => map.EndsWith(".msb.dcx", StringComparison.OrdinalIgnoreCase) ? map[..^8]
        : map.EndsWith(".msb", StringComparison.OrdinalIgnoreCase) ? map[..^4] : map;
    static string Resolve(string root, string map) {
        Need(Path.GetFileName(map) == map && Bare(map).StartsWith("m", StringComparison.Ordinal), "invalid actor map name");
        string bare = Bare(map);
        foreach (string ext in new[] { ".msb.dcx", ".msb" }) { string path = Path.Combine(root, bare + ext); if (File.Exists(path)) return path; }
        if (System.Text.RegularExpressions.Regex.IsMatch(bare, @"^m29_\d{2}_\d{2}_\d{2}$")) {
            string directory = bare[..^2] + "00";
            foreach (string ext in new[] { ".msb.dcx", ".msb" }) {
                string path = Path.Combine(root, directory, bare + ext);
                if (File.Exists(path)) return path;
            }
        }
        throw new FileNotFoundException("no MSBB for actor addition " + map);
    }
    static int Part(Msbb map, string name, string role) => MapAccess.RequirePart(map, name, role);
    static string Hash(byte[] bytes) => Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();
    static string HashFile(string path) => Hash(File.ReadAllBytes(path));
    static void RequireHash(string? hash, string what) => Need(hash is { Length: 64 }
        && hash.All(c => char.IsAsciiHexDigit(c) && !char.IsUpper(c)), $"invalid {what} SHA256");

    // The canonical JSON below is hashed into reviewed provenance pins. Field
    // names, order and value types are part of the pin; reproduced exactly for
    // every part of all 24 main maps against pins made before this port.
    static object CanonicalPart(string map, Msbb msb, int index) {
        var part = msb.Parts[index];
        var labels = msb.PartLabels();
        object? enemy = null;
        if (MapAccess.IsEnemy(part)) {
            var block = new MsbEnemyBlock(part);
            var regions = msb.RegionLabels();
            var gparam = part.Gparam!;
            enemy = new {
                npc_param_id = block.NpcParamId, think_param_id = block.ThinkParamId,
                talk_id = block.TalkId, chara_init_id = block.CharaInitId, unk_t18 = block.UnkT18,
                collision_name = MapAccess.Label(labels, block.CollisionPartIndex), unk_t20 = block.UnkT20,
                move_point_names = Enumerable.Range(0, 8).Select(i => MapAccess.Label(regions, block.MovementRegion(i))).ToArray(),
                init_anim_id = block.InitAnimId, damage_anim_id = block.DamageAnimId,
                gparam = new { light_set_id = BlockBytes.I32(gparam, 0), fog_param_id = BlockBytes.I32(gparam, 4),
                    light_scattering_id = BlockBytes.I32(gparam, 8), env_map_id = BlockBytes.I32(gparam, 12) },
            };
        }
        return new {
            format = "bb-boss-actor-pin-v1", map = Bare(map), kind = MapAccess.Kind(part),
            name = labels[index], entity_id = part.EntityId, model_name = msb.ModelNameOf(part),
            description = part.Comment, instance_id = part.InstanceId, sib_path = part.SibPath,
            position = MapAccess.Values(part.Position), rotation = MapAccess.Values(part.Rotation), scale = MapAccess.Values(part.Scale),
            draw_groups = part.DrawGroups, disp_groups = part.DisplayGroups, backread_groups = part.BackreadGroups,
            unk_e04 = part.Entity[4], unk_e05 = part.Entity[5], unk_e06 = part.Entity[6], unk_e07 = part.Entity[7],
            lantern_id = part.Entity[12], lod_param_id = part.Entity[13], unk_e0e = part.Entity[14], unk_e0f = part.Entity[15],
            enemy,
        };
    }
    internal static string Fingerprint(string map, Msbb msb, int index) =>
        Hash(Encoding.UTF8.GetBytes(JsonSerializer.Serialize(CanonicalPart(map, msb, index), Json)));

    // Generator settings block (+0x00..+0x13), field widths and signedness
    // fixed by reproducing every generator pin of the 24 main maps.
    static object CanonicalGenerator(string map, Msbb msb, MsbEvent item) {
        var block = item.TypeBlock; var generator = new MsbGeneratorBlock(item);
        var parts = msb.PartLabels(); var regions = msb.RegionLabels();
        return new {
            format = "bb-boss-generator-pin-v1", map = Bare(map), name = item.Name,
            event_id = (int)item.EventId, entity_id = item.EntityId,
            part_name = MapAccess.Label(parts, item.PartIndex), region_name = MapAccess.Label(regions, item.RegionIndex),
            unk_e0c = item.Common[12], unk_e0d = item.Common[13], unk_e0e = item.Common[14], unk_e0f = item.Common[15],
            max_num = block[0x00], gen_type = (sbyte)block[0x01], limit_num = BlockBytes.I16(block, 0x02),
            min_gen_num = BlockBytes.I16(block, 0x04), max_gen_num = BlockBytes.I16(block, 0x06),
            min_interval = BlockBytes.F32(block, 0x08), max_interval = BlockBytes.F32(block, 0x0C),
            initial_spawn_count = block[0x10], unk_t11 = block[0x11], unk_t12 = block[0x12], unk_t13 = block[0x13],
            spawn_part_names = SpawnPartNames(msb, generator, parts), spawn_point_names = SpawnPointNames(generator, regions),
        };
    }
    static string?[] SpawnPartNames(Msbb msb, MsbGeneratorBlock generator, IReadOnlyList<string>? labels = null) {
        labels ??= msb.PartLabels();
        return Enumerable.Range(0, MsbGeneratorBlock.PartSlots).Select(i => MapAccess.Label(labels, generator.SpawnPart(i))).ToArray();
    }
    static string?[] SpawnPointNames(MsbGeneratorBlock generator, IReadOnlyList<string> regions) =>
        Enumerable.Range(0, MsbGeneratorBlock.RegionSlots).Select(i => MapAccess.Label(regions, generator.SpawnRegion(i))).ToArray();
    internal static string GeneratorFingerprint(string map, Msbb msb, MsbEvent item) =>
        Hash(Encoding.UTF8.GetBytes(JsonSerializer.Serialize(CanonicalGenerator(map, msb, item), Json)));
    static void RequireArchetype(Msbb map, int index, Addition add) => Need(map.Parts[index].EntityId == add.SourceEntityId
        && MapAccess.Archetype(map, map.Parts[index]) == add.SourceArchetype,
        $"{add.SourceMap}:{add.SourcePart}: donor provenance drift");
    static void RequireUnique(IEnumerable<Addition> additions) {
        Need(additions.Select(a => (Bare(a.DestinationMap), a.DestinationPart)).Distinct().Count() == additions.Count(), "duplicate actor destination Part");
        Need(additions.Select(a => (Bare(a.DestinationMap), a.DestinationEntityId)).Distinct().Count() == additions.Count(), "duplicate actor destination entity ID");
    }
    static void RequireUniqueGenerators(IEnumerable<GeneratorAddition> additions) {
        Need(additions.Select(a => (Bare(a.DestinationMap), a.DestinationEvent)).Distinct().Count() == additions.Count(), "duplicate generator destination event name");
        Need(additions.Select(a => (Bare(a.DestinationMap), a.DestinationEventId)).Distinct().Count() == additions.Count(), "duplicate generator destination event ID");
        Need(additions.Select(a => (Bare(a.DestinationMap), a.DestinationEntityId)).Distinct().Count() == additions.Count(), "duplicate generator destination entity ID");
    }
    // MSBB stores rotations in degrees, while System.Numerics rotation
    // constructors take radians.
    internal static Vector3 RotateOffset(Vector3 offset, float yawDegrees) =>
        Vector3.TransformNormal(offset, Matrix4x4.CreateRotationY(yawDegrees * MathF.PI / 180f));

    internal static List<Addition> Read(string planPath, bool required) {
        using var doc = JsonDocument.Parse(File.ReadAllText(planPath));
        if (!doc.RootElement.TryGetProperty("boss_actor_additions", out var node)) {
            Need(!required, "missing boss_actor_additions"); return [];
        }
        var additions = node.Deserialize<List<Addition>>(Json) ?? throw new InvalidDataException("invalid boss_actor_additions");
        Need(additions.Count > 0, "boss_actor_additions must not be empty"); RequireUnique(additions); return additions;
    }
    internal static List<GeneratorAddition> ReadGenerators(string planPath, bool required) {
        using var doc = JsonDocument.Parse(File.ReadAllText(planPath));
        if (!doc.RootElement.TryGetProperty("boss_generator_additions", out var node)) {
            Need(!required, "missing boss_generator_additions"); return [];
        }
        var additions = node.Deserialize<List<GeneratorAddition>>(Json) ?? throw new InvalidDataException("invalid boss_generator_additions");
        Need(additions.Count > 0, "boss_generator_additions must not be empty"); RequireUniqueGenerators(additions); return additions;
    }
    internal static List<PrimaryInitialization> ReadPrimaryInitializations(string planPath, bool required) {
        using var doc = JsonDocument.Parse(File.ReadAllText(planPath));
        if (!doc.RootElement.TryGetProperty("boss_actor_initializations", out var node)) {
            Need(!required, "missing boss_actor_initializations"); return [];
        }
        var initializations = node.Deserialize<List<PrimaryInitialization>>(Json)
            ?? throw new InvalidDataException("invalid boss_actor_initializations");
        Need(initializations.Count > 0, "boss_actor_initializations must not be empty");
        Need(initializations.Select(item => (Bare(item.DestinationMap), item.DestinationPart)).Distinct().Count() == initializations.Count,
            "duplicate primary actor initialization destination Part");
        Need(initializations.Select(item => (Bare(item.DestinationMap), item.DestinationEntityId)).Distinct().Count() == initializations.Count,
            "duplicate primary actor initialization destination entity ID");
        foreach (var item in initializations) RequirePrimaryYawOffset(item);
        return initializations;
    }
    static void RequirePrimaryYawOffset(PrimaryInitialization item) {
        if (item.DestinationYawOffsetDegrees is null) return;
        Need(item.DestinationYawOffsetDegrees == 180
            && Bare(item.SourceMap).StartsWith("m24_00_", StringComparison.Ordinal)
            && item.SourceEntityId == 2400800
            && item.SourceArchetype == new Archetype("c5020", 502000, 502000, 0)
            && item.DestinationEntityId != 2400800,
            "primary yaw offset is restricted to transplanted Amelia's reviewed half-turn");
    }
    static Vector3 PrimaryDestinationRotation(PrimaryInitialization item, Vector3 originalRotation) {
        RequirePrimaryYawOffset(item);
        return originalRotation + new Vector3(0, item.DestinationYawOffsetDegrees ?? 0, 0);
    }
    static Dictionary<(string Map, string Part), HelperScale> ReadHelperScales(string planPath, List<Addition> additions) {
        using var doc = JsonDocument.Parse(File.ReadAllText(planPath));
        if (!doc.RootElement.TryGetProperty("boss_actor_scaling", out var node)) return [];
        var helpers = node.Deserialize<List<HelperScale>>(Json) ?? throw new InvalidDataException("invalid boss_actor_scaling");
        Need(helpers.Count > 0, "boss_actor_scaling must not be empty");
        var output = new Dictionary<(string, string), HelperScale>();
        foreach (var helper in helpers) {
            var key = (Bare(helper.DestinationMap), helper.DestinationPart);
            Need(output.TryAdd(key, helper), "duplicate helper scaling destination Part");
            var addition = additions.SingleOrDefault(add => Bare(add.DestinationMap) == key.Item1
                && add.DestinationPart == helper.DestinationPart && add.DestinationEntityId == helper.DestinationEntityId);
            Need(addition is not null && addition.SourceMap == helper.SourceMap && addition.SourcePart == helper.SourcePart
                && addition.SourceEntityId == helper.SourceEntityId && addition.SourceArchetype == helper.SourceArchetype
                && addition.SourceProvenance == helper.SourceProvenance && addition.SourceInitialization == helper.SourceInitialization,
                "helper scaling does not match reviewed actor addition");
        }
        return output;
    }
    internal static void ValidatePlan(string planPath, bool required) {
        _ = Read(planPath, required); _ = ReadPrimaryInitializations(planPath, false); _ = ReadGenerators(planPath, false);
    }

    static void RequireProvenance(Addition add, Msbb map, int donor, int anchor) {
        if (add.SourceInitialization is not null)
            Need(add.SourceProvenance is not null, "donor initialization requires source provenance pin");
        if (add.SourceProvenance is null) return; // Compatibility for existing reviewed actor plans.
        var provenance = add.SourceProvenance!;
        Need(provenance.Format == "bb-boss-actor-pin-v1", "unsupported actor provenance format");
        RequireHash(provenance.PartSha256, "actor donor provenance"); RequireHash(provenance.AnchorSha256, "actor anchor provenance");
        Need(provenance.PartSha256 == Fingerprint(add.SourceMap, map, donor), $"{add.SourceMap}:{add.SourcePart}: donor provenance pin drift");
        Need(provenance.AnchorSha256 == Fingerprint(add.SourceMap, map, anchor), $"{add.SourceMap}:{add.SourceAnchorPart}: anchor provenance pin drift");
    }
    static void RequireInitialization(Addition add, MsbEnemyBlock donor) {
        if (add.SourceInitialization is null) return;
        var expected = add.SourceInitialization;
        Need(donor.TalkId == expected.TalkId && donor.UnkT18 == expected.UnkT18
            && donor.InitAnimId == expected.InitAnimId && donor.DamageAnimId == expected.DamageAnimId,
            $"{add.SourceMap}:{add.SourcePart}: donor initialization drift");
    }
    static void ApplyInitialization(Addition add, MsbEnemyBlock donor, MsbEnemyBlock spawned) {
        if (add.SourceInitialization is null) return;
        spawned.TalkId = donor.TalkId; spawned.UnkT18 = donor.UnkT18;
        spawned.InitAnimId = donor.InitAnimId; spawned.DamageAnimId = donor.DamageAnimId;
    }
    static void RequireReviewedHelperClone(string planPath, string outputMaps, HelperScale helper) {
        string root = OverlayRoot(outputMaps);
        string sourcePlan = Path.Combine(root, "source-enemizer-plan.json");
        string adjustedPlan = Path.Combine(root, "bb-enemizer-plan.json");
        string receiptPath = Path.Combine(root, "scaling-report.json");
        string outputGame = Path.Combine(root, "dvdroot_ps4", "param", "gameparam", "gameparam.parambnd.dcx");
        Need(File.Exists(sourcePlan) && File.Exists(adjustedPlan) && File.Exists(receiptPath) && File.Exists(outputGame)
            && File.ReadAllBytes(sourcePlan).SequenceEqual(File.ReadAllBytes(planPath)),
            "helper scaling requires native scaling evidence");
        var adjusted = JsonSerializer.Deserialize<PrimaryPlan>(File.ReadAllText(adjustedPlan), Json)
            ?? throw new InvalidDataException("invalid adjusted helper scaling plan");
        var sourceHelpers = JsonDocument.Parse(File.ReadAllText(planPath)).RootElement
            .GetProperty("boss_actor_scaling").Deserialize<List<HelperScale>>(Json) ?? [];
        var adjustedHelpers = JsonDocument.Parse(File.ReadAllText(adjustedPlan)).RootElement
            .GetProperty("boss_actor_scaling").Deserialize<List<HelperScale>>(Json) ?? [];
        Need(sourceHelpers.SequenceEqual(adjustedHelpers), "adjusted plan changed helper scaling evidence");
        var receipt = JsonSerializer.Deserialize<ScalingReport>(File.ReadAllText(receiptPath), Json)
            ?? throw new InvalidDataException("invalid helper scaling receipt");
        Need(receipt.Format == "bb-enemizer-scaling-v1" && receipt.Applied
            && receipt.SourcePlanSha256 == HashFile(planPath) && receipt.OutputPlanSha256 == HashFile(adjustedPlan)
            && receipt.OutputGameparamSha256 == HashFile(outputGame), "helper scaling receipt does not attest native output");
        var parent = adjusted.Scaling.Changes.SingleOrDefault(change => change.LogicalKey == helper.ParentLogicalKey);
        var helperReceipt = receipt.HelperChanges?.SingleOrDefault(change => change.ParentLogicalKey == helper.ParentLogicalKey
            && change.SourceNpcParamId == helper.SourceArchetype.NpcParamId && change.ClonedNpcParamId == helper.ClonedNpcParamId
            && change.SpEffectSlot == helper.SpEffectSlot);
        Need(parent is not null && helperReceipt is not null && helperReceipt.MintedSpEffectId == parent.MintedSpEffectId
            && helperReceipt.SourceLevel == parent.SourceLevel && helperReceipt.DestinationLevel == parent.DestinationLevel,
            "helper clone lacks matching native scaling change");
        var game = Bnd4.Read(outputGame);
        var npc = Param.Read(game.Files.Single(file => file.LeafName == "NpcParam.param").Data);
        Need(npc.Rows.Count(row => row.Id == helper.ClonedNpcParamId) == 1,
            "helper scaling output lacks the attested NPC clone");
    }
    static void ApplyActors(List<Addition> additions, Dictionary<(string Map, string Part), HelperScale> helpers,
        string planPath, string sourceMaps, string destinationMaps, string outputMaps) {
        if (additions.Count == 0) return;
        var sources = new Dictionary<string, Msbb>(StringComparer.Ordinal);
        var targets = new Dictionary<string, (Msbb Map, string Output, HashSet<string> OriginalNames, HashSet<int> OriginalIds, Dictionary<string, PartState> OriginalEnemies)>(StringComparer.Ordinal);
        Msbb Source(string map) { string key = Bare(map); if (!sources.TryGetValue(key, out var value)) sources[key] = value = Msbb.Read(Resolve(sourceMaps, key)); return value; }
        (Msbb Map, string Output, HashSet<string> OriginalNames, HashSet<int> OriginalIds, Dictionary<string, PartState> OriginalEnemies) Target(string map) {
            string key = Bare(map); if (targets.TryGetValue(key, out var value)) return value;
            string original = Resolve(destinationMaps, key), output = Path.Combine(outputMaps, Path.GetFileName(original));
            var loaded = File.Exists(output) ? Msbb.Read(output) : Msbb.Read(original);
            var labels = loaded.PartLabels();
            var enemies = new Dictionary<string, PartState>();
            for (int i = 0; i < loaded.Parts.Count; i++)
                if (MapAccess.IsEnemy(loaded.Parts[i])) enemies.Add(labels[i], PartState.Capture(loaded, i));
            value = (loaded, output, labels.ToHashSet(), loaded.Parts.Select(p => p.EntityId).ToHashSet(), enemies);
            targets[key] = value; return value;
        }
        foreach (var add in additions) {
            Need(add.SourceEntityId > 0 && add.DestinationEntityId > 0 && !string.IsNullOrWhiteSpace(add.DestinationPart), "invalid actor identity");
            var donorMap = Source(add.SourceMap);
            int donorIndex = Part(donorMap, add.SourcePart, "donor");
            var donorPart = donorMap.Parts[donorIndex];
            string donorKind = MapAccess.Kind(donorPart);
            if (add.SourcePartKind is not null) Need(add.SourcePartKind == donorKind, "actor source Part kind drift");
            Need(MapAccess.IsEnemy(donorPart) && donorKind is "enemy" or "dummy_enemy", "actor donor must be an Enemy or explicitly materialized DummyEnemy");
            if (donorKind == "dummy_enemy") {
                Need(add.MaterializeAs == "enemy", "dummy actor donor requires explicit materialize_as enemy");
                Need(add.SourceProvenance is not null, "dummy actor donor requires source provenance pin");
            }
            else Need(add.MaterializeAs is null or "enemy", "unsupported actor materialization");
            RequireArchetype(donorMap, donorIndex, add);
            var donor = new MsbEnemyBlock(donorPart);
            int donorAnchorIndex = Part(donorMap, add.SourceAnchorPart, "donor anchor");
            var donorAnchor = donorMap.Parts[donorAnchorIndex];
            RequireProvenance(add, donorMap, donorIndex, donorAnchorIndex); RequireInitialization(add, donor);
            var target = Target(add.DestinationMap);
            var destinationAnchor = target.Map.Parts[Part(target.Map, add.DestinationAnchorPart, "destination anchor")];
            Need(destinationAnchor.Type == MsbPartType.Enemy, "destination actor anchor must be an ordinary Enemy");
            Need(!MapAccess.HasPart(target.Map, add.DestinationPart), "actor destination Part already exists");
            Need(!MapAccess.EntityIds(target.Map).Contains(add.DestinationEntityId), "actor destination entity ID already exists");
            // Clone the destination anchor so its collision, groups, move points,
            // and local loading state stay destination-owned. The plan supplies
            // each imported donor field; it never imports ambient map settings.
            var spawned = destinationAnchor.Clone();
            float yaw = destinationAnchor.Rotation.Y - donorAnchor.Rotation.Y;
            spawned.Name = add.DestinationPart; spawned.EntityId = add.DestinationEntityId;
            spawned.Position = add.PlacementPolicy switch {
                null or "source-relative" => destinationAnchor.Position + RotateOffset(donorPart.Position - donorAnchor.Position, yaw),
                "destination-anchor" => destinationAnchor.Position,
                _ => throw new InvalidDataException("unsupported actor placement policy"),
            };
            spawned.Rotation = donorPart.Rotation + new Vector3(0, yaw, 0);
            helpers.TryGetValue((Bare(add.DestinationMap), add.DestinationPart), out var helper);
            if (helper is not null) RequireReviewedHelperClone(planPath, outputMaps, helper);
            // The clone is not in the map yet, so a model insertion cannot renumber it;
            // its model index is set from the insertion's result.
            spawned.ModelIndex = MapAccess.EnsureModel(target.Map, donorMap.ModelNameOf(donorPart)!, MsbPartType.Enemy);
            var block = new MsbEnemyBlock(spawned);
            block.NpcParamId = helper?.ClonedNpcParamId ?? donor.NpcParamId;
            block.ThinkParamId = donor.ThinkParamId; block.CharaInitId = donor.CharaInitId;
            ApplyInitialization(add, donor, block);
            // The clone's collision and move-point indices name destination entries;
            // AddPart renumbers them with the rest of the table.
            target.Map.AddPart(spawned);
        }
        foreach (var (map, output, names, ids, originals) in targets.Values) {
            Directory.CreateDirectory(Path.GetDirectoryName(output)!); MapAccess.Save(map, output);
            var check = Msbb.Read(output);
            var labels = check.PartLabels();
            Need(names.All(labels.Contains) && ids.All(id => check.Parts.Any(p => p.EntityId == id)), "actor round-trip lost an original Part");
            foreach (var (name, state) in originals) {
                int index = MapAccess.IndexOf(labels, name);
                Need(index >= 0 && MapAccess.IsEnemy(check.Parts[index]), "actor round-trip lost an original Enemy");
                Need(state.Archetype == MapAccess.Archetype(check, check.Parts[index]), "actor round-trip changed an original Enemy archetype");
                state.Invariant.RequireSame(Path.GetFileName(output), check, index);
            }
        }
    }
    static void ApplyPrimaryInitializations(List<PrimaryInitialization> initializations,
        string planPath, string sourceMaps, string destinationMaps, string outputMaps) {
        if (initializations.Count == 0) return;
        var sources = new Dictionary<string, Msbb>(StringComparer.Ordinal);
        Msbb Source(string map) { string key = Bare(map); if (!sources.TryGetValue(key, out var value)) sources[key] = value = Msbb.Read(Resolve(sourceMaps, key)); return value; }
        foreach (var item in initializations) {
            Need(item.SourceEntityId > 0 && item.DestinationEntityId > 0
                && !string.IsNullOrWhiteSpace(item.SourcePart) && !string.IsNullOrWhiteSpace(item.DestinationPart),
                "invalid primary actor initialization identity");
            var sourceMap = Source(item.SourceMap);
            int sourceIndex = Part(sourceMap, item.SourcePart, "primary initialization donor");
            Need(sourceMap.Parts[sourceIndex].Type == MsbPartType.Enemy, "primary initialization donor must be an ordinary Enemy");
            var sourceEnemy = new MsbEnemyBlock(sourceMap.Parts[sourceIndex]);
            RequireArchetype(sourceMap, sourceIndex, new Addition(item.SourceMap, item.SourcePart, "", item.SourceEntityId,
                item.SourceArchetype, item.DestinationMap, "", item.DestinationPart, item.DestinationEntityId));
            var provenance = item.SourceProvenance ?? throw new InvalidDataException("primary actor initialization requires source provenance pin");
            var initialization = item.SourceInitialization ?? throw new InvalidDataException("primary actor initialization requires source initialization tuple");
            Need(item.DestinationTalkIdOverride is null or 0,
                "primary actor initialization destination TalkID override must be 0");
            Need(provenance.Format == "bb-boss-actor-pin-v1", "unsupported primary actor provenance format");
            RequireHash(provenance.PartSha256, "primary actor donor provenance");
            Need(provenance.PartSha256 == Fingerprint(item.SourceMap, sourceMap, sourceIndex),
                $"{item.SourceMap}:{item.SourcePart}: primary actor donor provenance pin drift");
            RequireInitialization(new Addition(item.SourceMap, item.SourcePart, "", item.SourceEntityId,
                item.SourceArchetype, item.DestinationMap, "", item.DestinationPart, item.DestinationEntityId,
                SourceInitialization: initialization), sourceEnemy);
            string original = Resolve(destinationMaps, item.DestinationMap);
            string output = Path.Combine(outputMaps, Path.GetFileName(original));
            Need(File.Exists(output), "primary actor initialization requires prior map transplant output");
            var map = Msbb.Read(output);
            int targetIndex = Part(map, item.DestinationPart, "primary initialization destination");
            var targetPart = map.Parts[targetIndex];
            Need(MapAccess.IsEnemy(targetPart) && targetPart.EntityId == item.DestinationEntityId,
                "primary actor initialization destination provenance drift");
            var targetArchetype = MapAccess.Archetype(map, targetPart);
            if (targetArchetype != item.SourceArchetype) {
                Need(targetArchetype.ModelName == item.SourceArchetype.ModelName
                    && targetArchetype.ThinkParamId == item.SourceArchetype.ThinkParamId
                    && targetArchetype.CharaInitId == item.SourceArchetype.CharaInitId,
                    $"{item.DestinationMap}:{item.DestinationPart}:{item.DestinationEntityId}: "
                    + "primary actor initialization target does not match source combat archetype; "
                    + $"expected {item.SourceArchetype.ModelName}/{item.SourceArchetype.NpcParamId}/"
                    + $"{item.SourceArchetype.ThinkParamId}/{item.SourceArchetype.CharaInitId}, "
                    + $"file has {targetArchetype.ModelName}/{targetArchetype.NpcParamId}/"
                    + $"{targetArchetype.ThinkParamId}/{targetArchetype.CharaInitId}");
                RequireReviewedNormalizedClone(planPath, outputMaps, item, targetArchetype.NpcParamId);
            }
            var before = PartInvariant.Capture(map, targetIndex);
            var destinationRotation = targetPart.Rotation;
            if (item.DestinationYawOffsetDegrees is not null) {
                // Derive the half-turn from the untouched arena, so reapplying
                // initialization cannot rotate a previously written map again.
                var originalMap = Msbb.Read(original);
                int originalIndex = Part(originalMap, item.DestinationPart, "original primary destination");
                var originalPart = originalMap.Parts[originalIndex];
                Need(MapAccess.IsEnemy(originalPart) && originalPart.EntityId == item.DestinationEntityId,
                    "primary yaw original destination provenance drift");
                destinationRotation = PrimaryDestinationRotation(item, originalPart.Rotation);
                targetPart.Rotation = destinationRotation;
            }
            var targetEnemy = new MsbEnemyBlock(targetPart);
            int destinationTalkId = item.DestinationTalkIdOverride ?? sourceEnemy.TalkId;
            targetEnemy.TalkId = destinationTalkId; targetEnemy.UnkT18 = sourceEnemy.UnkT18;
            targetEnemy.InitAnimId = sourceEnemy.InitAnimId; targetEnemy.DamageAnimId = sourceEnemy.DamageAnimId;
            MapAccess.Save(map, output);
            var check = Msbb.Read(output);
            int persistedIndex = Part(check, item.DestinationPart, "persisted primary initialization destination");
            Need(MapAccess.IsEnemy(check.Parts[persistedIndex]), "primary actor initialization round-trip differs from reviewed tuple and override");
            var persisted = new MsbEnemyBlock(check.Parts[persistedIndex]);
            Need(persisted.TalkId == destinationTalkId && persisted.UnkT18 == initialization.UnkT18
                && persisted.InitAnimId == initialization.InitAnimId && persisted.DamageAnimId == initialization.DamageAnimId,
                "primary actor initialization round-trip differs from reviewed tuple and override");
            (before with { TalkId = destinationTalkId, UnkT18 = initialization.UnkT18,
                InitAnimId = initialization.InitAnimId, DamageAnimId = initialization.DamageAnimId,
                Rotation = destinationRotation })
                .RequireSame(Path.GetFileName(output), check, persistedIndex);
        }
    }
    static string OverlayRoot(string outputMaps) {
        var studio = new DirectoryInfo(Path.GetFullPath(outputMaps));
        var map = studio.Parent;
        var dvd = map?.Parent;
        var root = dvd?.Parent;
        Need(studio.Name == "MapStudio" && map?.Name == "map"
            && dvd?.Name == "dvdroot_ps4" && root is not null,
            "scaled primary initialization output layout is invalid");
        return root!.FullName;
    }
    static bool IsPhysicalDestinationKey(string key, PrimaryInitialization item) {
        int separator = key.LastIndexOf(':');
        return separator > 0 && key.IndexOf(':') == separator
            && Bare(key[..separator]) == Bare(item.DestinationMap)
            && key[(separator + 1)..] == item.DestinationPart;
    }
    static void RequireReviewedNormalizedClone(string planPath, string outputMaps,
        PrimaryInitialization item, int actualNpcParamId) {
        string root = OverlayRoot(outputMaps);
        string sourcePlan = Path.Combine(root, "source-enemizer-plan.json");
        string adjustedPlan = Path.Combine(root, "bb-enemizer-plan.json");
        string receiptPath = Path.Combine(root, "scaling-report.json");
        string outputGame = Path.Combine(root, "dvdroot_ps4", "param", "gameparam", "gameparam.parambnd.dcx");
        Need(File.Exists(sourcePlan) && File.Exists(adjustedPlan) && File.Exists(receiptPath) && File.Exists(outputGame),
            "scaled primary initialization requires native scaling evidence");
        Need(File.ReadAllBytes(sourcePlan).SequenceEqual(File.ReadAllBytes(planPath)),
            "scaled primary initialization source plan does not match requested plan");
        var original = JsonSerializer.Deserialize<PrimaryPlan>(File.ReadAllText(planPath), Json)
            ?? throw new InvalidDataException("invalid primary initialization source plan");
        var adjusted = JsonSerializer.Deserialize<PrimaryPlan>(File.ReadAllText(adjustedPlan), Json)
            ?? throw new InvalidDataException("invalid adjusted primary initialization plan");
        var receipt = JsonSerializer.Deserialize<ScalingReport>(File.ReadAllText(receiptPath), Json)
            ?? throw new InvalidDataException("invalid scaling receipt");
        Need(original.Format == "bb-enemizer-plan-v2" && original.DryRun, "invalid primary initialization source plan format");
        Need(adjusted.Format == original.Format && adjusted.DryRun == original.DryRun
            && adjusted.Scaling.Enabled && adjusted.Scaling.Applied
            && adjusted.Scaling.Mechanism == "inferred_static_npc_clone_sp_effect",
            "adjusted plan lacks applied native scaling");
        Need(receipt.Format == "bb-enemizer-scaling-v1" && receipt.Applied
            && receipt.SourcePlanSha256 == HashFile(planPath) && receipt.OutputPlanSha256 == HashFile(adjustedPlan)
            && receipt.OutputGameparamSha256 == HashFile(outputGame),
            "scaled primary initialization receipt does not attest native output");
        var sourceSwaps = original.Swaps.Where(s => s.DestinationKeys.Any(key => IsPhysicalDestinationKey(key, item))).ToList();
        Need(sourceSwaps.Count == 1 && sourceSwaps[0].Target == item.SourceArchetype,
            "primary actor initialization source does not match logical swap");
        var sourceSwap = sourceSwaps[0];
        var adjustedSwaps = adjusted.Swaps.Where(s => s.LogicalKey == sourceSwap.LogicalKey).ToList();
        Need(adjustedSwaps.Count == 1 && adjustedSwaps[0].UnscaledTarget == sourceSwap.Target
            && adjustedSwaps[0].Target.ModelName == sourceSwap.Target.ModelName
            && adjustedSwaps[0].Target.ThinkParamId == sourceSwap.Target.ThinkParamId
            && adjustedSwaps[0].Target.CharaInitId == sourceSwap.Target.CharaInitId
            && adjustedSwaps[0].Target.NpcParamId == actualNpcParamId,
            "primary actor initialization target is not reviewed normalized clone");
        var planChanges = adjusted.Scaling.Changes.Where(change => change.LogicalKey == sourceSwap.LogicalKey).ToList();
        var receiptChanges = receipt.Changes.Where(change => change.LogicalKey == sourceSwap.LogicalKey).ToList();
        Need(planChanges.Count == 1 && receiptChanges.Count == 1
            && planChanges[0] == receiptChanges[0]
            && planChanges[0].SourceNpcParamId == item.SourceArchetype.NpcParamId
            && planChanges[0].ClonedNpcParamId == actualNpcParamId
            && actualNpcParamId is >= 6000000 and <= 6099999,
            "primary actor initialization clone lacks matching native scaling change");
    }
    static List<MsbEvent> Generators(Msbb map) => MapAccess.Events(map, MsbEventType.Generator).ToList();
    static MsbEvent Generator(Msbb map, string name, int eventId, int entityId, string role) {
        var rows = Generators(map).Where(e => e.Name == name && (int)e.EventId == eventId && e.EntityId == entityId).ToList();
        Need(rows.Count == 1, $"missing or ambiguous {role} generator {name}"); return rows[0];
    }
    static string[] Named(string?[] names) => names.Where(name => !string.IsNullOrEmpty(name)).Select(name => name!)
        .Distinct(StringComparer.Ordinal).Order().ToArray();
    static void RequireMap(Dictionary<string, string>? mapping, string[] source, Func<string, bool> target, string role) {
        Need(mapping is not null && mapping.Count == source.Length && mapping.Keys.ToHashSet(StringComparer.Ordinal).SetEquals(source), $"generator {role} map must cover exactly the source references");
        var actual = mapping!;
        Need(actual.Values.All(value => !string.IsNullOrWhiteSpace(value) && target(value)), $"generator {role} map references a missing destination entry");
        Need(actual.Values.Distinct(StringComparer.Ordinal).Count() == actual.Count, $"generator {role} map aliases destination entries");
    }
    static void ApplyGenerators(List<GeneratorAddition> additions, string sourceMaps, string destinationMaps, string outputMaps) {
        if (additions.Count == 0) return;
        var sources = new Dictionary<string, Msbb>(StringComparer.Ordinal);
        var targets = new Dictionary<string, (Msbb Map, string Output, Dictionary<string, string> Original)>(StringComparer.Ordinal);
        Msbb Source(string map) { string key = Bare(map); if (!sources.TryGetValue(key, out var value)) sources[key] = value = Msbb.Read(Resolve(sourceMaps, key)); return value; }
        (Msbb Map, string Output, Dictionary<string, string> Original) Target(string map) {
            string key = Bare(map); if (targets.TryGetValue(key, out var value)) return value;
            string original = Resolve(destinationMaps, key), output = Path.Combine(outputMaps, Path.GetFileName(original));
            var loaded = File.Exists(output) ? Msbb.Read(output) : Msbb.Read(original);
            var generators = Generators(loaded);
            Need(generators.Select(e => e.Name).Distinct().Count() == generators.Count, "ambiguous destination generator name");
            value = (loaded, output, generators.ToDictionary(e => e.Name, e => GeneratorFingerprint(key, loaded, e))); targets[key] = value; return value;
        }
        var expected = new Dictionary<(string Map, string Name), string>();
        foreach (var add in additions) {
            Need(add.SourceEntityId > 0 && add.DestinationEntityId > 0
                && !string.IsNullOrWhiteSpace(add.SourceEvent) && !string.IsNullOrWhiteSpace(add.DestinationEvent),
                "invalid generator identity");
            RequireHash(add.SourceFingerprint, "generator source");
            var sourceMap = Source(add.SourceMap);
            var source = Generator(sourceMap, add.SourceEvent, add.SourceEventId, add.SourceEntityId, "source");
            Need(add.SourceFingerprint == GeneratorFingerprint(add.SourceMap, sourceMap, source), $"{add.SourceMap}:{add.SourceEvent}: generator provenance pin drift");
            var target = Target(add.DestinationMap);
            Need(!target.Map.Events.Any(e => e.Name == add.DestinationEvent || (int)e.EventId == add.DestinationEventId
                    || e.EntityId == add.DestinationEntityId)
                && !target.Map.Parts.Any(part => part.EntityId == add.DestinationEntityId)
                && !target.Map.Regions.Any(region => region.EntityId == add.DestinationEntityId),
                "generator destination identity already exists");
            var sourceParts = sourceMap.PartLabels(); var sourceRegions = sourceMap.RegionLabels();
            var sourceGenerator = new MsbGeneratorBlock(source);
            var sourceSpawnParts = SpawnPartNames(sourceMap, sourceGenerator, sourceParts);
            var sourceSpawnPoints = SpawnPointNames(sourceGenerator, sourceRegions);
            RequireMap(add.SpawnPartMap, Named(sourceSpawnParts), name => MapAccess.HasPart(target.Map, name), "spawn Part");
            RequireMap(add.SpawnPointMap, Named(sourceSpawnPoints), name => MapAccess.HasRegion(target.Map, name), "spawn point");
            string? sourcePart = MapAccess.Label(sourceParts, source.PartIndex);
            string? sourceRegion = MapAccess.Label(sourceRegions, source.RegionIndex);
            if (string.IsNullOrEmpty(sourcePart)) sourcePart = null;
            if (string.IsNullOrEmpty(sourceRegion)) sourceRegion = null;
            Need((sourcePart is null) == string.IsNullOrEmpty(add.DestinationPartName), "generator destination event Part mapping is missing or unexpected");
            Need((sourceRegion is null) == string.IsNullOrEmpty(add.DestinationRegionName), "generator destination event Region mapping is missing or unexpected");
            if (sourcePart is not null) Need(MapAccess.HasPart(target.Map, add.DestinationPartName), "generator destination event Part is missing");
            if (sourceRegion is not null) Need(MapAccess.HasRegion(target.Map, add.DestinationRegionName), "generator destination event Region is missing");
            // Every index in the clone is re-pointed at the destination map; the
            // settings bytes and unknown common bytes travel unchanged.
            var clone = source.Clone();
            clone.Name = add.DestinationEvent; clone.EventId = (uint)add.DestinationEventId; clone.EntityId = add.DestinationEntityId;
            clone.PartIndex = string.IsNullOrEmpty(add.DestinationPartName) ? -1 : MapAccess.PartIndex(target.Map, add.DestinationPartName);
            clone.RegionIndex = string.IsNullOrEmpty(add.DestinationRegionName) ? -1 : MapAccess.RegionIndex(target.Map, add.DestinationRegionName);
            var generator = new MsbGeneratorBlock(clone);
            for (int i = 0; i < MsbGeneratorBlock.PartSlots; i++)
                generator.SpawnPart(i, string.IsNullOrEmpty(sourceSpawnParts[i]) ? -1 : MapAccess.PartIndex(target.Map, add.SpawnPartMap[sourceSpawnParts[i]!]));
            for (int i = 0; i < MsbGeneratorBlock.RegionSlots; i++)
                generator.SpawnRegion(i, string.IsNullOrEmpty(sourceSpawnPoints[i]) ? -1 : MapAccess.RegionIndex(target.Map, add.SpawnPointMap[sourceSpawnPoints[i]!]));
            // Events are not referenced by index, so adding one moves nothing.
            target.Map.AddEvent(clone);
            expected[(Bare(add.DestinationMap), add.DestinationEvent)] = GeneratorFingerprint(Bare(add.DestinationMap), target.Map, clone);
        }
        foreach (var (map, target) in targets) {
            var (targetMap, output, originals) = target;
            Directory.CreateDirectory(Path.GetDirectoryName(output)!); MapAccess.Save(targetMap, output);
            var check = Msbb.Read(output);
            var generators = Generators(check);
            Need(generators.Select(e => e.Name).Distinct().Count() == generators.Count, "generator round-trip duplicate name");
            foreach (var (name, pin) in originals) {
                var item = generators.SingleOrDefault(e => e.Name == name);
                Need(item is not null && GeneratorFingerprint(map, check, item) == pin, "generator round-trip changed an original generator");
            }
            foreach (var item in generators.Where(e => expected.ContainsKey((map, e.Name))))
                Need(GeneratorFingerprint(map, check, item) == expected[(map, item.Name)], "generator round-trip changed a reviewed addition");
            Need(generators.Count == originals.Count + expected.Keys.Count(key => key.Map == map), "generator round-trip event count differs");
        }
    }

    // sourceMaps always remains original. destinationMaps is the original map
    // corpus, while outputMaps can already contain MapTransplant's primary edits.
    // Region additions must run after these map writes but before generators,
    // whose spawn points may name those regions.
    internal static int ApplyActorsAndPrimary(string planPath, string sourceMaps, string destinationMaps, string outputMaps, bool required) {
        var actors = Read(planPath, required); var primary = ReadPrimaryInitializations(planPath, false);
        var helpers = ReadHelperScales(planPath, actors);
        ApplyActors(actors, helpers, planPath, sourceMaps, destinationMaps, outputMaps);
        ApplyPrimaryInitializations(primary, planPath, sourceMaps, destinationMaps, outputMaps);
        return actors.Count + primary.Count;
    }
    internal static int ApplyGeneratorsOnly(string planPath, string sourceMaps, string destinationMaps, string outputMaps) {
        var generators = ReadGenerators(planPath, false);
        ApplyGenerators(generators, sourceMaps, destinationMaps, outputMaps);
        return generators.Count;
    }
    internal static int Apply(string planPath, string sourceMaps, string destinationMaps, string outputMaps, bool required) =>
        ApplyActorsAndPrimary(planPath, sourceMaps, destinationMaps, outputMaps, required)
        + ApplyGeneratorsOnly(planPath, sourceMaps, destinationMaps, outputMaps);

    internal static int Inspect(string path) {
        var map = Msbb.Read(path); string name = Bare(Path.GetFileName(path));
        var labels = map.PartLabels(); var regions = map.RegionLabels();
        Console.WriteLine(JsonSerializer.Serialize(new {
            format = "bb-boss-actor-pins-v1", map = name, map_sha256 = Hash(File.ReadAllBytes(path)),
            entity_ids = MapAccess.AllEntityIds(map).Distinct().Order().ToArray(),
            parts = Enumerable.Range(0, map.Parts.Count).OrderBy(i => labels[i], StringComparer.Ordinal).Select(i => {
                var part = map.Parts[i];
                bool enemy = MapAccess.IsEnemy(part);
                var block = enemy ? new MsbEnemyBlock(part) : default;
                return new {
                    name = labels[i], kind = MapAccess.Kind(part), entity_id = part.EntityId, fingerprint = Fingerprint(name, map, i),
                    source_archetype = enemy ? new { model_name = map.ModelNameOf(part), npc_param_id = block.NpcParamId, think_param_id = block.ThinkParamId, chara_init_id = block.CharaInitId } : null,
                    source_initialization = enemy ? new { talk_id = block.TalkId, unk_t18 = block.UnkT18, init_anim_id = block.InitAnimId, damage_anim_id = block.DamageAnimId } : null,
                };
            }),
            generators = Generators(map).OrderBy(item => item.Name, StringComparer.Ordinal).Select(item => {
                var generator = new MsbGeneratorBlock(item);
                return new {
                    name = item.Name, event_id = (int)item.EventId, entity_id = item.EntityId, fingerprint = GeneratorFingerprint(name, map, item),
                    part_name = MapAccess.Label(labels, item.PartIndex), region_name = MapAccess.Label(regions, item.RegionIndex),
                    spawn_part_names = SpawnPartNames(map, generator, labels), spawn_point_names = SpawnPointNames(generator, regions),
                };
            }),
        }, Json));
        return 0;
    }
}
