using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Nodes;
using BBFormats;

// Experimental static normalization. The original 7401..7413 area ladder is
// measured data; application at character construction still needs a live canary.
internal static class ScalingTransplant
{
    static readonly JsonSerializerOptions Json = new() {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        PropertyNameCaseInsensitive = true, WriteIndented = true,
    };
    static readonly Dictionary<string, int> MapLevels = new() {
        ["m21_00"] = 13, ["m22_00"] = 5, ["m23_00"] = 2, ["m24_00"] = 4,
        ["m24_01"] = 1, ["m25_00"] = 9, ["m26_00"] = 12, ["m27_00"] = 6,
        ["m28_00"] = 10, ["m32_00"] = 8, ["m33_00"] = 12,
        ["m34_00"] = 11, ["m35_00"] = 12, ["m36_00"] = 13,
    };
    static readonly string[] Attack = ["physicsAttackPowerRate", "magicAttackPowerRate", "fireAttackPowerRate", "thunderAttackPowerRate"];
    static readonly string[] Defense = ["physicsDiffenceRate", "magicDiffenceRate", "fireDiffenceRate", "thunderDiffenceRate"];
    static readonly int[] NativeBossEffects = [..Enumerable.Range(7001, 29), ..Enumerable.Range(7480, 8), 7611];
    static string Hash(byte[] bytes) => Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();
    static string HashFile(string path) => Hash(File.ReadAllBytes(path));
    static string Leaf(string path) => path.Replace('\\', '/').Split('/')[^1];
    static string Bare(string map) => map.EndsWith(".msb.dcx", StringComparison.OrdinalIgnoreCase) ? map[..^8]
        : map.EndsWith(".msb", StringComparison.OrdinalIgnoreCase) ? map[..^4] : map;
    static void Need(bool condition, string reason) { if (!condition) throw new InvalidDataException(reason); }
    static object Cell(ParamRow row, string field) => row.Has(field) ? row[field]
        : throw new InvalidDataException($"row {row.Id}: missing {field}");
    static double Number(ParamRow row, string field) => Convert.ToDouble(Cell(row, field));
    static void Set(ParamRow row, string field, double value) =>
        row[field] = Convert.ChangeType(value, Cell(row, field).GetType());
    static ParamRow Unique(Param table, int id) {
        var rows = table.Rows.Where(r => r.Id == id).ToList();
        Need(rows.Count == 1, $"{table.ParamType}: missing or ambiguous row {id}");
        return rows[0];
    }
    static string RowState(ParamRow row) => JsonSerializer.Serialize(new {
        row.Id, row.Name, cells = row.Values().Select(c => new {InternalName = c.Name, c.Value})
    }, Json);
    static void InsertRow(Param table, ParamRow row) {
        // Keep ordered tables ordered without rearranging any original rows
        // (some original SpEffect tables contain out-of-order entries).
        int index = table.Rows.FindIndex(existing => existing.Id > row.Id);
        if (index < 0) table.Rows.Add(row); else table.Rows.Insert(index, row);
    }
    internal static int NativeLevel(ParamRow row, bool bossTiers = false) {
        int id = (int)Number(row, "GameClearSpEffectID");
        if (id is >= 7401 and <= 7413) return id - 7400;
        return id switch {
            7420 or 7421 => 1, 7422 => 6, 7423 => 11, 7424 => 12, 7425 => 13,
            7426 or 7427 => 3, 7428 => 5, 7429 => 7,
            7490 or 7491 => 11, 7492 or 7493 or 7494 or 7497 => 12, 7495 or 7496 => 13,
            _ => 0,
        };
    }
    // The Upper Cathedral Ward boss arena has no ordinary-area entry because it
    // is reached through an alternate map state.  Its reviewed boss contract
    // pins the original destination NPC's named 7423 tier to level 11.
    // Keep this out of MapLevels: ordinary enemizer plans must retain their
    // existing area-level table.
    internal static int DestinationLevel(string map, bool bossPrepared) {
        string bare = map.Length >= 6 ? map[..6] : map;
        if (bossPrepared && bare == "m24_02") return 11;
        return MapLevels.GetValueOrDefault(bare);
    }

    internal sealed record Scaling(bool Enabled, string Mechanism, int ChangeCount, List<Scale> Changes);
    internal sealed record Scale(string LogicalKey, int SourceNpcParamId, int ClonedNpcParamId,
        string SpEffectSlot, int MintedSpEffectId, double HaveSoulRate, int SourceLevel,
        int DestinationLevel, double HpMultiplier, double AttackMultiplier, double DefenseMultiplier,
        int? SourceNativeEffectId = null, int? DestinationNativeEffectId = null,
        int? ChaliceReferenceNpcParamId = null, int[]? ChaliceHealthOwnerNpcParamIds = null,
        double[]? ChaliceAttackMultipliers = null, double[]? ChaliceDefenseMultipliers = null,
        double[]? NativeAttackMultipliers = null, double[]? NativeDefenseMultipliers = null);
    static readonly int[] ChaliceSources = [10305006, 210305016, 10216090, 10501006, 10504006,
        10750090, 10313090, 10509006, 10509010];
    static readonly int[] ChaliceDestinations = [500241,209000,508000,502000,512000,251000,271000,
        805000,452000,450000,403000,451000,232000,551000,6380,540000,454000,510000,
        212700,507000,210020,250080];
    internal static int[] ChaliceHealthOwners(int npc) => npc switch {
        // Solo chalice replacements in Celestial use nearby Ebrietas's stats.
        250080 => [251000],
        403000 => [403050], 212700 => [212700,212710,212720], 210020 => [210020,210020], _ => [npc],
    };
    static double[] PersistentRates(ParamRow row, Param effects) {
        string[] fields = ["maxHpRate", ..Attack, ..Defense];
        var rates = Enumerable.Repeat(1.0, fields.Length).ToArray();
        for (int slot = 0; slot < 8; slot++) {
            int id = (int)Number(row, $"spEffectID{slot}");
            if (id < 0) continue;
            var matches = effects.Rows.Where(r => r.Id == id).ToArray();
            // Original Moon Presence has a dangling effect marker; no row
            // exists, so there are no native stat rates for it to apply.
            if (matches.Length == 0 && row.Id == 540000 && slot == 7 && id == 71100) continue;
            Need(matches.Length == 1, "chalice native effect row missing or ambiguous");
            var effect = matches[0];
            var values = fields.Select(f => Number(effect,f)).ToArray();
            if (values.All(v => v == 1)) continue;
            Need(Number(effect,"spCategory") == 0 && Number(effect,"effectEndurance") == -1,
                "chalice native stat effect is not persistent category 0");
            Need(values.All(v => double.IsFinite(v) && v > 0), "invalid chalice native stat rate");
            for (int i = 0; i < rates.Length; i++) rates[i] *= values[i];
        }
        return rates;
    }
    static double ChaliceBaseHp(ParamRow row, Param? chara, Param? graphs) {
        double hp = Number(row,"hp");
        if (row.Id == 6380) {
            Need(hp == 0 && chara is not null && graphs is not null, "Micolash native HP provenance missing");
            var init = Unique(chara!,6380); var graph = Unique(graphs!,100);
            Need(Number(init,"baseHp") == 0 && Number(init,"baseVit") == 50
                && Number(graph,"stageMaxVal3") == 50 && Number(graph,"stageMaxGrowVal3") == 1500,
                "Micolash vitality HP knot drift");
            hp = 1500;
        }
        Need(double.IsFinite(hp) && hp > 0, "chalice native base HP must be positive");
        return hp;
    }
    // A multi-actor encounter has no second logical placement to normalize.  It
    // names the primary placement whose already-reviewed native ladder effect
    // it may reuse; the helper's original tier must prove that reuse is valid.
    internal sealed record HelperScale(string ParentLogicalKey,
        string SourceMap, string SourcePart, int SourceEntityId, Archetype SourceArchetype,
        BossActorTransplant.SourceProvenance SourceProvenance,
        BossActorTransplant.SourceInitialization SourceInitialization,
        string DestinationMap, string DestinationPart, int DestinationEntityId,
        int ClonedNpcParamId, string SpEffectSlot);

    public static int Run(string planPath, string gamePath, string defsPath,
        string mapsPath, string scriptsPath, string outputPath, bool bossPrepared = false)
    {
        string output = Path.GetFullPath(outputPath);
        Need(!Directory.Exists(output) && !File.Exists(output), "scaled output must not exist");
        foreach (string input in new[] {mapsPath, scriptsPath, Path.GetDirectoryName(Path.GetFullPath(gamePath))!,
            Path.GetDirectoryName(Path.GetFullPath(defsPath))!, Path.GetDirectoryName(Path.GetFullPath(planPath))!}) {
            string relative = Path.GetRelativePath(Path.GetFullPath(input), output);
            Need(relative.StartsWith(".." + Path.DirectorySeparatorChar, StringComparison.Ordinal) || Path.IsPathRooted(relative),
                "scaled output must be outside every input directory");
        }
        var plan = JsonNode.Parse(File.ReadAllText(planPath))!.AsObject();
        Need(bossPrepared || !plan.ContainsKey("boss_adapter"),
            "boss plan requires --boss-scaled and its verified event adapter");
        Need(bossPrepared || !plan.ContainsKey("boss_encounters"),
            "boss encounter plan requires --boss-encounters and reviewed event manifests");
        Need(bossPrepared || !plan.ContainsKey("boss_contract"),
            "boss contract plan requires --boss-encounters and reviewed event manifests");
        Need(bossPrepared || !plan.ContainsKey("boss_actor_additions"),
            "boss actor additions require --boss-encounters and reviewed map evidence");
        Need(bossPrepared || !plan.ContainsKey("boss_actor_scaling"),
            "boss actor scaling requires --boss-encounters and reviewed map evidence");
        Need(bossPrepared || !plan.ContainsKey("boss_actor_initializations"),
            "boss actor initializations require --boss-encounters and reviewed map evidence");
        Need(bossPrepared || !plan.ContainsKey("boss_generator_additions"),
            "boss generator additions require --boss-encounters and reviewed map evidence");
        Need(bossPrepared || !plan.ContainsKey("boss_region_additions"),
            "boss region additions require --boss-encounters and reviewed map evidence");
        Need(bossPrepared || !plan.ContainsKey("boss_object_additions"),
            "boss object additions require --boss-encounters and reviewed map evidence");
        Need(bossPrepared || !plan.ContainsKey("boss_bullet_ffx_requirements"),
            "boss Bullet FFX requirements require --boss-encounters and reviewed parameter and asset evidence");
        Need(bossPrepared || !plan.ContainsKey("boss_ffx_merges"),
            "boss FFX merges require --boss-encounters and reviewed asset evidence");
        Need(bossPrepared || !plan.ContainsKey("boss_sfx_additions"),
            "boss SFX additions require --boss-encounters and reviewed map evidence");
        Need(bossPrepared || !plan.ContainsKey("boss_external_references"),
            "boss external references require --boss-encounters and reviewed event evidence");
        var manifest = plan.Deserialize<Manifest>(Json)!;
        Need(manifest.Format == "bb-enemizer-plan-v2" && manifest.DryRun && manifest.Swaps.Count > 0, "expected non-empty dry-run enemizer plan");
        var scaling = plan["scaling"]?.Deserialize<Scaling>(Json)
            ?? throw new InvalidDataException("missing scaling section");
        Need(scaling.Enabled && scaling.Mechanism == "inferred_static_npc_clone_sp_effect", "expected enabled static normalization");
        Need(scaling.Changes.Count > 0 && scaling.ChangeCount == scaling.Changes.Count, "invalid scaling change count");
        Need(manifest.Swaps.Select(s => s.LogicalKey).Distinct().Count() == manifest.Swaps.Count, "duplicate logical swap");
        Need(scaling.Changes.Select(s => s.LogicalKey).Distinct().Count() == scaling.Changes.Count, "duplicate scaling placement");
        Need(scaling.Changes.Select(s => s.ClonedNpcParamId).Distinct().Count() == scaling.Changes.Count, "duplicate clone ID");
        var actorAdditions = BossActorTransplant.Read(planPath, required: false);
        var helperScales = plan["boss_actor_scaling"]?.Deserialize<List<HelperScale>>(Json) ?? [];
        if (plan.ContainsKey("boss_actor_scaling")) Need(helperScales.Count > 0, "boss_actor_scaling must not be empty");
        Need(helperScales.Select(h => (Bare(h.DestinationMap), h.DestinationPart)).Distinct().Count() == helperScales.Count,
            "duplicate helper scaling destination Part");
        Need(helperScales.Select(h => (Bare(h.DestinationMap), h.DestinationEntityId)).Distinct().Count() == helperScales.Count,
            "duplicate helper scaling destination entity ID");
        foreach (var helper in helperScales) {
            var addition = actorAdditions.SingleOrDefault(add => Bare(add.DestinationMap) == Bare(helper.DestinationMap)
                && add.DestinationPart == helper.DestinationPart && add.DestinationEntityId == helper.DestinationEntityId);
            Need(addition is not null && addition.SourceMap == helper.SourceMap && addition.SourcePart == helper.SourcePart
                && addition.SourceEntityId == helper.SourceEntityId && addition.SourceArchetype == helper.SourceArchetype
                && addition.SourceProvenance == helper.SourceProvenance && addition.SourceInitialization == helper.SourceInitialization,
                "helper scaling does not match reviewed actor addition");
            Need(addition!.SourceProvenance is not null && addition.SourceInitialization is not null,
                "normalized helper requires source provenance and initialization pins");
        }
        // A repeated boss places the same source helper several times, even in
        // one map, each under its own parent. Each destination Part is unique
        // (above) and receives its own helper's clone (BossActorTransplant).

        var binder = Bnd4.Read(gamePath);
        var defs = Bnd4.Read(defsPath);
        var originalFiles = binder.Files.Select(f => Hash(f.Data)).ToArray();
        var npcFile = binder.Files.Single(f => Leaf(f.Name) == "NpcParam.param");
        var effectFile = binder.Files.Single(f => Leaf(f.Name) == "SpEffectParam.param");
        Param Read(Bnd4File file) {
            var table = Param.Read(file.Data);
            table.Bind(Paramdef.FindFor(defs, table));
            return table;
        }
        var npcs = Read(npcFile);
        var effects = Read(effectFile);
        Need(!npcs.Rows.Any(r => r.Id is >= 6000000 and <= 6099999), "NpcParam clone range collision");
        Need(!effects.Rows.Any(r => r.Id is >= 60000 and <= 60497), "SpEffect clone range collision");
        var npcStates = npcs.Rows.Select(RowState).ToArray();
        var effectStates = effects.Rows.Select(RowState).ToArray();
        var template = Unique(effects, 7401);
        // Observed persistent category-0, iconless NG+ template, CUSA03173 01.09.
        foreach (var (field, expected) in new Dictionary<string, double> {
            ["spCategory"] = 0, ["effectEndurance"] = -1, ["iconId"] = -1,
            ["useSpEffectEffect"] = 0, ["behaviorId"] = -1, ["animIdOffset"] = -1,
            ["replaceSpEffectId"] = -1, ["cycleOccurrenceSpEffectId"] = -1,
            ["atkOccurrenceSpEffectId"] = -1, ["bGameClearBonus"] = 1,
            ["soulRate"] = 1, ["soul"] = 0, ["clearSoul"] = 0,
            ["soulStealRate"] = 1, ["itemDropRate"] = 0,
        }) Need(Number(template, field) == expected, $"unsafe scaling template field {field}");
        var swaps = manifest.Swaps.ToDictionary(s => s.LogicalKey);
        var minted = new Dictionary<int, string>();
        foreach (var change in scaling.Changes.OrderBy(c => c.LogicalKey, StringComparer.Ordinal)) {
            Need(swaps.TryGetValue(change.LogicalKey, out var swap), "scaling placement is not a swap");
            Need(swap!.Target.NpcParamId == change.SourceNpcParamId, "scaling donor does not match swap target");
            Need(change.ClonedNpcParamId is >= 6000000 and <= 6099999, "clone ID outside claimed range");
            bool nativeChalice = change.ChaliceReferenceNpcParamId is not null;
            Need((nativeChalice ? change.SourceLevel == 0 : change.SourceLevel is >= 1 and <= 13)
                && change.DestinationLevel is >= 1 and <= 13, "invalid scaling tier");
            bool nativeLaurence = change.SourceNativeEffectId is not null || change.DestinationNativeEffectId is not null;
            bool elementalLaurence = nativeLaurence && change.DestinationNativeEffectId == 7611;
            Need(elementalLaurence || (change.NativeAttackMultipliers is null && change.NativeDefenseMultipliers is null),
                "native elemental scaling is restricted to Laurence at Micolash");
            if (!nativeLaurence && !nativeChalice)
                Need(change.MintedSpEffectId == 60000 + (change.SourceLevel - 1) * 13 + change.DestinationLevel - 1, "effect ID does not match tier pair");
            Need(change.HaveSoulRate == 1, "scaling must be echo-neutral");
            var donor = Unique(npcs, change.SourceNpcParamId);
            Need(nativeChalice ? Number(donor,"GameClearSpEffectID") == -1
                : NativeLevel(donor, bossPrepared) == change.SourceLevel, "source tier drift");
            string map = change.LogicalKey.Split(':')[0];
            Need(map.Length >= 6 && DestinationLevel(map, bossPrepared) == change.DestinationLevel, "destination tier drift");
            Need(Enumerable.Range(0, 8).Select(i => $"spEffectID{i}").Contains(change.SpEffectSlot), "invalid effect slot");
            Need(Number(donor, change.SpEffectSlot) < 0, "scaling effect slot is occupied");
            ParamRow source, dest;
            if (nativeChalice) {
                int reference = change.ChaliceReferenceNpcParamId!.Value;
                int donorIndex = Array.IndexOf(ChaliceSources,change.SourceNpcParamId);
                int referenceIndex = Array.IndexOf(ChaliceDestinations,reference);
                Need(bossPrepared && !nativeLaurence && donorIndex >= 0 && referenceIndex >= 0
                    && swap.Source.NpcParamId == reference, "unreviewed chalice source or reference NPC");
                Need(change.MintedSpEffectId == 60300 + donorIndex * ChaliceDestinations.Length + referenceIndex,
                    "chalice effect ID does not match native reference pair");
                int[] owners = ChaliceHealthOwners(reference);
                Need(change.ChaliceHealthOwnerNpcParamIds is not null
                    && owners.SequenceEqual(change.ChaliceHealthOwnerNpcParamIds), "chalice native health-owner drift");
                var sourceRates = PersistentRates(donor,effects);
                var referenceRates = PersistentRates(Unique(npcs,owners[0]),effects);
                Param? chara = null, graphs = null;
                if (reference == 6380) {
                    chara = Read(binder.Files.Single(f => Leaf(f.Name) == "CharaInitParam.param"));
                    graphs = Read(binder.Files.Single(f => Leaf(f.Name) == "CalcCorrectGraph.param"));
                }
                double sourceHp = ChaliceBaseHp(donor,chara,graphs)*sourceRates[0];
                double targetHp = owners.Sum(id => {
                    var native = Unique(npcs,id);
                    return ChaliceBaseHp(native,chara,graphs)*PersistentRates(native,effects)[0];
                });
                Need(double.IsFinite(change.HpMultiplier) && change.HpMultiplier > 0
                    && Math.Abs(Math.Round(targetHp/sourceHp,6)-change.HpMultiplier)<0.000002,
                    "chalice HP multiplier differs from native encounter health");
                foreach (var (multipliers,offset,primary) in new[] {
                    (change.ChaliceAttackMultipliers,1,change.AttackMultiplier),
                    (change.ChaliceDefenseMultipliers,5,change.DefenseMultiplier)}) {
                    Need(multipliers is {Length:4} && primary == multipliers[0], "chalice elemental rate shape drift");
                    for (int i=0;i<4;i++) Need(double.IsFinite(multipliers![i]) && multipliers[i]>0
                        && Math.Abs(Math.Round(referenceRates[i+offset]/sourceRates[i+offset],6)-multipliers[i])<0.000002,
                        "chalice multiplier differs from original native elemental stat rate");
                }
                source = dest = template; // Legacy ladder verification is bypassed below.
            } else if (nativeLaurence) {
                Need(bossPrepared && change.SourceNpcParamId == 450000 && change.SourceNativeEffectId == 7484,
                    "native-rate normalization is reserved for reviewed Laurence boss placements");
                Need(change.DestinationNativeEffectId is not null, "missing native destination effect");
                int targetEffect = change.DestinationNativeEffectId!.Value;
                int targetIndex = Array.IndexOf(NativeBossEffects, targetEffect);
                Need(targetIndex >= 0 && change.MintedSpEffectId == 60169 + targetIndex,
                    "Laurence effect ID differs from native destination effect");
                Need(Number(donor, "spEffectID6") == 7484
                    && Number(Unique(npcs, swap.Source.NpcParamId), "spEffectID6") == targetEffect,
                    "Laurence native scaling effect provenance drift");
                source = Unique(effects, 7484);
                dest = Unique(effects, targetEffect);
                if (elementalLaurence) {
                    Need(swap.Source.NpcParamId == 6380,
                        "Laurence elemental reference is restricted to native Micolash");
                    foreach (var (fields, multipliers) in new[] {
                        (Attack, change.NativeAttackMultipliers), (Defense, change.NativeDefenseMultipliers) }) {
                        Need(multipliers is not null && multipliers.Length == 4,
                            "Laurence elemental scaling requires four native rates");
                        for (int i = 0; i < 4; i++) {
                            double a = Number(source, fields[i]), b = Number(dest, fields[i]);
                            Need(double.IsFinite(a) && double.IsFinite(b) && a > 0 && b > 0
                                && double.IsFinite(multipliers![i]) && multipliers[i] >= 0.05 && multipliers[i] <= 4
                                && Math.Abs(Math.Round(b / a, 6) - multipliers[i]) < 0.000002,
                                "Laurence elemental multiplier differs from native reference");
                        }
                    }
                }
            } else {
                source = Unique(effects, 7400 + change.SourceLevel);
                dest = Unique(effects, 7400 + change.DestinationLevel);
            }
            foreach (var rung in nativeChalice ? Array.Empty<ParamRow>() : new[] {source, dest}) {
                Need(Number(rung, "spCategory") == 0 && Number(rung, "effectEndurance") == -1, "unsafe native ladder category or duration");
                foreach (var fields in elementalLaurence && rung == dest ? Array.Empty<string[]>() : new[] {Attack, Defense})
                    Need(fields.All(f => Number(rung, f) == Number(rung, fields[0])), "inconsistent elemental native ladder");
            }
            foreach (var (field, multiplier) in new[] {("maxHpRate", change.HpMultiplier),
                (Attack[0], change.AttackMultiplier), (Defense[0], change.DefenseMultiplier)}) {
                if (nativeChalice) continue;
                double a = Number(source, field), b = Number(dest, field);
                Need(double.IsFinite(a) && double.IsFinite(b) && a > 0 && b > 0, "invalid native ladder rate");
                double expected = Math.Round(nativeLaurence ? b / a : Math.Clamp(a / b, 0.25, 4.0), 6);
                double minimum = nativeLaurence ? 0.05 : 0.25;
                Need(double.IsFinite(multiplier) && multiplier >= minimum && multiplier <= 4.0 && Math.Abs(expected - multiplier) < 0.000002,
                    $"scaling multiplier does not match native ladder: {field}");
            }
            var effect = template.Clone(change.MintedSpEffectId, $"AP normalization {change.SourceLevel} to {change.DestinationLevel}");
            Set(effect, "maxHpRate", change.HpMultiplier);
            for (int i=0;i<4;i++) Set(effect, Attack[i], nativeChalice ? change.ChaliceAttackMultipliers![i]
                : elementalLaurence ? change.NativeAttackMultipliers![i] : change.AttackMultiplier);
            for (int i=0;i<4;i++) Set(effect, Defense[i], nativeChalice ? change.ChaliceDefenseMultipliers![i]
                : elementalLaurence ? change.NativeDefenseMultipliers![i] : change.DefenseMultiplier);
            Set(effect, "haveSoulRate", 1);
            Set(effect, "staminaAttackRate", 1);
            Set(effect, "bGameClearBonus", 0);
            Need(Number(effect, "haveSoulRate") == 1, "minted effect changes echoes");
            string state = RowState(effect);
            if (minted.TryGetValue(effect.Id, out string? existing)) Need(existing == state, "conflicting effect ID");
            else { minted.Add(effect.Id, state); InsertRow(effects, effect); }
            var clone = donor.Clone(change.ClonedNpcParamId, $"AP normalized {donor.Id}");
            Set(clone, change.SpEffectSlot, effect.Id);
            if (nativeChalice) Set(clone,"GameClearSpEffectID",Number(Unique(npcs,
                ChaliceHealthOwners(change.ChaliceReferenceNpcParamId!.Value)[0]),"GameClearSpEffectID"));
            InsertRow(npcs, clone);
            var node = plan["swaps"]!.AsArray().Single(n => n!["logical_key"]!.GetValue<string>() == change.LogicalKey)!;
            node["unscaled_target"] = node["target"]!.DeepClone();
            node["target"]!["npc_param_id"] = clone.Id;
        }
        var helperReports = new List<object>();
        var primaryCloneIds = scaling.Changes.Select(change => change.ClonedNpcParamId).ToHashSet();
        foreach (var group in helperScales.GroupBy(helper => helper.ClonedNpcParamId).OrderBy(group => group.Key)) {
            var helper = group.First();
            Need(helper.ClonedNpcParamId is >= 6000000 and <= 6099999 && !primaryCloneIds.Contains(helper.ClonedNpcParamId),
                "helper clone ID must be a distinct shared clone allocation");
            Need(group.All(item => item.ParentLogicalKey == helper.ParentLogicalKey
                && item.SourceArchetype == helper.SourceArchetype && item.SpEffectSlot == helper.SpEffectSlot),
                "shared helper clone has non-identical source or parent evidence");
            var parentChange = scaling.Changes.SingleOrDefault(change => change.LogicalKey == helper.ParentLogicalKey)
                ?? throw new InvalidDataException("helper scaling parent has no reviewed primary change");
            var parentSwap = swaps[helper.ParentLogicalKey];
            var anchor = actorAdditions.Single(add => Bare(add.DestinationMap) == Bare(helper.DestinationMap)
                && add.DestinationPart == helper.DestinationPart && add.DestinationEntityId == helper.DestinationEntityId).DestinationAnchorPart;
            Need(parentSwap.DestinationKeys.Any(key => {
                int split = key.IndexOf(':'); return split > 0 && Bare(key[..split]) == Bare(helper.DestinationMap)
                    && key[(split + 1)..] == anchor;
            }), "helper parent does not own the destination anchor");
            Need(helper.SourceArchetype.NpcParamId != parentChange.SourceNpcParamId
                || group.All(item => actorAdditions.Single(add => Bare(add.DestinationMap) == Bare(item.DestinationMap)
                    && add.DestinationPart == item.DestinationPart).SourceAnchorPart != item.SourcePart),
                "same-NPC helper must be a distinct original actor");
            Need(Enumerable.Range(0, 8).Select(i => $"spEffectID{i}").Contains(helper.SpEffectSlot), "invalid helper scaling effect slot");
            var donor = Unique(npcs, helper.SourceArchetype.NpcParamId);
            Need(donor.Id == helper.SourceArchetype.NpcParamId && NativeLevel(donor, bossTiers: true) == parentChange.SourceLevel,
                "helper source tier does not support parent normalization ratio");
            Need(Number(donor, helper.SpEffectSlot) < 0, "helper scaling effect slot is occupied");
            Need(minted.ContainsKey(parentChange.MintedSpEffectId), "helper parent effect was not minted");
            var clone = donor.Clone(helper.ClonedNpcParamId, $"AP normalized helper {donor.Id}");
            Set(clone, helper.SpEffectSlot, parentChange.MintedSpEffectId);
            InsertRow(npcs, clone);
            helperReports.Add(new {
                parent_logical_key = helper.ParentLogicalKey, source_npc_param_id = donor.Id,
                cloned_npc_param_id = clone.Id, source_level = parentChange.SourceLevel,
                destination_level = parentChange.DestinationLevel, sp_effect_slot = helper.SpEffectSlot,
                minted_sp_effect_id = parentChange.MintedSpEffectId,
            });
        }
        plan["scaling"]!["applied"] = true;
        npcFile.Data = npcs.Write();
        effectFile.Data = effects.Write();
        string parent = Path.GetDirectoryName(output)!;
        Directory.CreateDirectory(parent);
        string staging = Path.Combine(parent, ".bb-scaled-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(staging);
        try {
            string paramPath = Path.Combine(staging, "dvdroot_ps4", "param", "gameparam", "gameparam.parambnd.dcx");
            Directory.CreateDirectory(Path.GetDirectoryName(paramPath)!);
            binder.Write(paramPath);
            var check = Bnd4.Read(paramPath);
            Need(check.Files.Count == binder.Files.Count, "binder file count changed");
            for (int i = 0; i < check.Files.Count; i++) {
                var before = binder.Files[i]; var after = check.Files[i];
                Need(before.Name == after.Name && before.Id == after.Id && before.Flags == after.Flags, "binder metadata changed");
                if (before != npcFile && before != effectFile) Need(Hash(after.Data) == originalFiles[i], "unrelated parameter changed");
            }
            void Verify(Param expected, Param actual, string[] originals, int firstNewId, int lastNewId) {
                Need(actual.Rows.Count == expected.Rows.Count, "parameter row count changed");
                Need(actual.Rows.Where(r => r.Id < firstNewId || r.Id > lastNewId).Select(RowState).SequenceEqual(originals),
                    "original parameter rows or relative order changed");
                Need(actual.Rows.Select(RowState).SequenceEqual(expected.Rows.Select(RowState)), "parameter round-trip differs");
            }
            Verify(npcs, Read(check.Files.Single(f => Leaf(f.Name) == "NpcParam.param")), npcStates, 6000000, 6099999);
            Verify(effects, Read(check.Files.Single(f => Leaf(f.Name) == "SpEffectParam.param")), effectStates, 60000, 60497);
            string adjustedPlan = Path.Combine(staging, "bb-enemizer-plan.json");
            File.Copy(planPath, Path.Combine(staging, "source-enemizer-plan.json"));
            File.WriteAllText(adjustedPlan, plan.ToJsonString(Json));
            IndependentNativeStages.Run(
                () => MapTransplant.Run(adjustedPlan, mapsPath, Path.Combine(staging, "dvdroot_ps4", "map", "MapStudio"), scalingPrepared: true, bossPrepared: bossPrepared),
                () => AiTransplant.Run(adjustedPlan, gamePath, defsPath, scriptsPath, Path.Combine(staging, "dvdroot_ps4", "script"), true, bossPrepared));
            var report = new {
                format = "bb-enemizer-scaling-v1", applied = true, live_validated = false,
                source_plan_sha256 = HashFile(planPath), source_gameparam_sha256 = HashFile(gamePath),
                paramdef_sha256 = HashFile(defsPath), output_gameparam_sha256 = HashFile(paramPath),
                output_plan_sha256 = HashFile(adjustedPlan), npc_clones = scaling.Changes.Count + helperReports.Count,
                minted_effects = minted.Count, changes = scaling.Changes, helper_changes = helperReports,
            };
            File.WriteAllText(Path.Combine(staging, "scaling-report.json"), JsonSerializer.Serialize(report, Json));
            Directory.Move(staging, output);
            Console.WriteLine($"scaled_npcs={scaling.Changes.Count} effects={minted.Count} output={output}");
            return 0;
        }
        finally {
            // Only the fresh sibling staging directory may be removed.
            if (Directory.Exists(staging) && Path.GetDirectoryName(staging) == parent
                && Path.GetFileName(staging).StartsWith(".bb-scaled-", StringComparison.Ordinal)) Directory.Delete(staging, true);
        }
    }
}
