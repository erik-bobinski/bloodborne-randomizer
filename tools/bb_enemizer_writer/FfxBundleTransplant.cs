using System.Security.Cryptography;
using System.Text.Json;
using System.Text.RegularExpressions;
using BBFormats;

// Conservative donor-bank closure, with separately pinned isolation exceptions.
// This does not pretend to infer transitive references from unparsed BB FXR data.
internal static class FfxBundleTransplant
{
    static readonly JsonSerializerOptions Json = new() {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower, PropertyNameCaseInsensitive = true, WriteIndented = true,
    };
    internal sealed record Merge(string SourceFile, string SourceSha256, string DestinationFile,
        string DestinationSha256, List<int> RequiredEffectIds, string Policy,
        List<int>? PreserveDestinationEffectIds = null);
    internal sealed record EmevdRequirement(string Format, string SourceMap, string DestinationMap,
        string SourceEventFile, string SourceEventSha256, long SourceEventId,
        string DestinationEventFile, long DestinationEventId, int EffectId, int OccurrenceCount = 1);
    internal sealed record Imported(string Name, int Id, string Sha256, int Size);
    internal sealed record Applied(string SourceFile, string DestinationFile, int SourceEntryCount,
        int RetainedEntryCount, List<Imported> ImportedEntries, string OutputSha256);
    internal sealed record Conflict(string DestinationFile, string LeftFile, string RightFile, string Entry);
    static void Need(bool value, string why) { if (!value) throw new InvalidDataException(why); }
    static string Hash(byte[] bytes) => Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();
    static string Resolve(string root, string name) {
        Need(Regex.IsMatch(name, @"^frpg_sfxbnd_(?:m\d{2}(?:_\d{2})?|m29[a-d])\.ffxbnd\.dcx$"), "invalid FFX binder filename");
        return Path.Combine(root, name);
    }
    static void RequireHash(string path, string expected) {
        Need(expected is { Length: 64 } && expected.All(c => char.IsAsciiHexDigit(c) && !char.IsUpper(c)), "invalid FFX provenance hash");
        Need(File.Exists(path) && Hash(File.ReadAllBytes(path)) == expected, "FFX binder provenance drift: " + Path.GetFileName(path));
    }
    static string Key(string name) {
        string path = "/" + name.Replace('\\', '/');
        int index = path.IndexOf("/sfx/", StringComparison.OrdinalIgnoreCase);
        Need(index >= 0, "FFX entry is outside the sfx namespace");
        string key = path[(index + 5)..];
        Need(!key.Split('/').Any(part => part is "" or "." or ".."), "invalid FFX entry name");
        return key;
    }
    static Dictionary<string, Bnd4File> Index(Bnd4 binder) {
        var result = new Dictionary<string, Bnd4File>(StringComparer.OrdinalIgnoreCase);
        var ids = new HashSet<int>();
        foreach (var file in binder.Files) {
            Need(result.TryAdd(Key(file.Name), file), "ambiguous FFX entry name");
            Need(file.Id >= 0 && ids.Add(file.Id), "ambiguous FFX entry ID");
        }
        return result;
    }
    internal static List<Merge> Read(string planPath) {
        using var doc = JsonDocument.Parse(File.ReadAllText(planPath));
        if (!doc.RootElement.TryGetProperty("boss_ffx_merges", out var node)) return [];
        var merges = node.Deserialize<List<Merge>>(Json) ?? throw new InvalidDataException("invalid boss_ffx_merges");
        Need(merges.Count > 0, "boss_ffx_merges must not be empty");
        Need(merges.Select(row => (row.SourceFile, row.DestinationFile)).Distinct().Count() == merges.Count, "duplicate FFX merge");
        foreach (var row in merges) {
            if (row.Policy == "preserve_destination_union_source_v1")
                Need(row.PreserveDestinationEffectIds is null, "whole-bank FFX policy cannot exclude entries");
            else if (row.Policy == "chalice_destination_literal_isolation_v1") ValidateChaliceIsolation(planPath, row);
            else if (row.Policy == "stable_bullet_destination_literal_isolation_v1") ValidateStableBulletIsolation(planPath, row);
            else if (row.Policy == "wet_nurse_m26_m36_literal_isolation_v1") ValidateWetNurseIsolation(planPath, row);
            else ValidateLudwigIsolation(planPath, row);
            _ = Resolve("", row.SourceFile); _ = Resolve("", row.DestinationFile);
            Need(row.SourceFile != row.DestinationFile || row.SourceSha256 == row.DestinationSha256,
                "same-bank FFX reuse requires identical source and destination pins");
            Need(row.RequiredEffectIds is { Count: > 0 } && row.RequiredEffectIds.All(id => id > 0)
                && row.RequiredEffectIds.Distinct().Count() == row.RequiredEffectIds.Count, "invalid required FFX effects");
        }
        return merges;
    }
    static readonly int[] BsbVariants = [620900, 620901, 620910, 620911, 620915,
        620921, 620955, 620961, 620965, 620990];
    static readonly int[] ChaliceEbrietasExcluded = [625105,625107,625108,625110,625120,
        625121,625130,625131,625132,1251401,1251420,1251421,1251501,1251520,1251521,
        10000050,10000051,10000052,10000053];
    static readonly int[] ChaliceAmeliaExcluded = [650410,650412,650413,650414,650415,
        650416,650418,650419,650420,650425,650426,650429,650430,650435,650436,650439,650455];
    static (int[] Excluded, int Retained) ChaliceProof(Merge row) {
        if (row.SourceFile == "frpg_sfxbnd_m29a.ffxbnd.dcx"
            && row.DestinationFile == "frpg_sfxbnd_m24_02.ffxbnd.dcx"
            && row.SourceSha256 == "0466ebd7125cc705e341cab18e18c3d1282000a8d54b0628d47da992daed0fd6"
            && row.DestinationSha256 == "6cab7031c5fafba95ed71c4ddb86e590b77b2d669988e8b53bed159e1dbc1015")
            return (ChaliceEbrietasExcluded,565);
        if (row.SourceFile == "frpg_sfxbnd_m29c.ffxbnd.dcx"
            && row.DestinationFile == "frpg_sfxbnd_m24_00.ffxbnd.dcx"
            && row.SourceSha256 == "f8981563a9d8dfeac4dc96be428e0a65e07dbfb624f61c62b8d3178c972e56e9"
            && row.DestinationSha256 == "890086d51e303165812e005a9eb289435c067dec75369c90a338d0db2f1961a6")
            return (ChaliceAmeliaExcluded,317);
        throw new InvalidDataException("unsupported Chalice destination isolation proof");
    }
    static void ValidateChaliceIsolation(string planPath, Merge row) {
        var proof = ChaliceProof(row);
        Need(row.PreserveDestinationEffectIds is not null
            && row.PreserveDestinationEffectIds.SequenceEqual(proof.Excluded)
            && !row.RequiredEffectIds.Intersect(proof.Excluded).Any(),
            "Chalice isolation excludes required roots or changed its pinned closure");
        var actors = BossActorTransplant.ReadPrimaryInitializations(planPath, required:false)
            .Where(a=>a.DestinationMap.StartsWith(row.DestinationFile.Contains("m24_02") ? "m24_02_" : "m24_00_")
                && a.SourceMap.StartsWith("m29_")).ToList();
        // Amelia and Laurence share a map bank. An unrelated story donor in
        // that bank does not participate in this Chalice bank delivery.
        Need(actors.Count>0 && actors.All(a=>a.SourceArchetype.ModelName
            is "c2160" or "c3050" or "c3130" or "c5010" or "c5040" or "c5090" or "c7500"),
            "Chalice isolation requires reviewed stable Chalice actor bindings");
    }
    static (int[] Excluded, int Retained) StableBulletProof(Merge row) {
        if (row.SourceFile == "frpg_sfxbnd_m23.ffxbnd.dcx" && row.DestinationFile == "frpg_sfxbnd_m24.ffxbnd.dcx"
            && row.SourceSha256 == "b92037c5ae58ac81e5e59f7b9596966faf65ea56bf1b9ea9913045097213cfec"
            && row.DestinationSha256 == "56103cdfe6b3f9298a32fc515be67c6117f555ae69cb87a8cbbb8bcba2abac99")
            return ([626200,626210,626217,626220,626221,626223,626224],270);
        if (row.SourceFile == "frpg_sfxbnd_m23.ffxbnd.dcx" && row.DestinationFile == "frpg_sfxbnd_m35.ffxbnd.dcx"
            && row.SourceSha256 == "b92037c5ae58ac81e5e59f7b9596966faf65ea56bf1b9ea9913045097213cfec"
            && row.DestinationSha256 == "fd656c4a23d3a45202e7d0a5aec1b4f3bea95f71d96af3d1b4b181bcf24b931e")
            return ([626200,626210,626217,626220,626221,626223,626224],270);
        if (row.SourceFile == "frpg_sfxbnd_m24.ffxbnd.dcx" && row.DestinationFile == "frpg_sfxbnd_m22.ffxbnd.dcx"
            && row.SourceSha256 == "56103cdfe6b3f9298a32fc515be67c6117f555ae69cb87a8cbbb8bcba2abac99"
            && row.DestinationSha256 == "b02ae9d7086e1306c52abae497eedf2ad97abbde41d103190ca21589af79195e")
            return ([626200,626210,626217,626220,626221,626223,626224],346);
        if (row.SourceFile == "frpg_sfxbnd_m36.ffxbnd.dcx" && row.DestinationFile == "frpg_sfxbnd_m26.ffxbnd.dcx"
            && row.SourceSha256 == "6b3a7971712c29fb16a4eec322254447dba1d8add16e4311d03ae9b24e34be73"
            && row.DestinationSha256 == "3c6867267f838ed63d7071f95466ba90c3046b302d590ce2780161c32db70bfb")
            return ([625601,926023],436);
        if (row.SourceFile == "frpg_sfxbnd_m36.ffxbnd.dcx" && row.DestinationFile == "frpg_sfxbnd_m28.ffxbnd.dcx"
            && row.SourceSha256 == "6b3a7971712c29fb16a4eec322254447dba1d8add16e4311d03ae9b24e34be73"
            && row.DestinationSha256 == "5bd699c3256482caa252964c553356e957ca0ec259480d090f0b0040bf3c0f6c")
            return ([926023],437);
        if (row.SourceFile == "frpg_sfxbnd_m36.ffxbnd.dcx" && row.DestinationFile == "frpg_sfxbnd_m33.ffxbnd.dcx"
            && row.SourceSha256 == "6b3a7971712c29fb16a4eec322254447dba1d8add16e4311d03ae9b24e34be73"
            && row.DestinationSha256 == "850e8354601f85e59166aaeceb0dea48018fd21afbad005f78b7732fc3889a29")
            return ([625601,926023],436);
        if (row.SourceFile == "frpg_sfxbnd_m24.ffxbnd.dcx" && row.DestinationFile == "frpg_sfxbnd_m28.ffxbnd.dcx"
            && row.SourceSha256 == "56103cdfe6b3f9298a32fc515be67c6117f555ae69cb87a8cbbb8bcba2abac99"
            && row.DestinationSha256 == "5bd699c3256482caa252964c553356e957ca0ec259480d090f0b0040bf3c0f6c")
            return ([610502,610516,620203,620213,620252,626200,626210,626217,626220,626221,626223,626224,627300,627305,627306,627307,627308,631310,651217],334);
        if (row.SourceFile == "frpg_sfxbnd_m35.ffxbnd.dcx" && row.DestinationFile == "frpg_sfxbnd_m28.ffxbnd.dcx"
            && row.SourceSha256 == "fd656c4a23d3a45202e7d0a5aec1b4f3bea95f71d96af3d1b4b181bcf24b931e"
            && row.DestinationSha256 == "5bd699c3256482caa252964c553356e957ca0ec259480d090f0b0040bf3c0f6c")
            return ([626200,626210,626217,626220,626221,626223,626224],338);
        if (row.SourceFile == "frpg_sfxbnd_m35.ffxbnd.dcx" && row.DestinationFile == "frpg_sfxbnd_m23.ffxbnd.dcx"
            && row.SourceSha256 == "fd656c4a23d3a45202e7d0a5aec1b4f3bea95f71d96af3d1b4b181bcf24b931e"
            && row.DestinationSha256 == "b92037c5ae58ac81e5e59f7b9596966faf65ea56bf1b9ea9913045097213cfec")
            return ([626200,626210,626217,626220,626221,626223,626224],338);
        if (row.SourceFile == "frpg_sfxbnd_m35.ffxbnd.dcx" && row.DestinationFile == "frpg_sfxbnd_m22.ffxbnd.dcx"
            && row.SourceSha256 == "fd656c4a23d3a45202e7d0a5aec1b4f3bea95f71d96af3d1b4b181bcf24b931e"
            && row.DestinationSha256 == "b02ae9d7086e1306c52abae497eedf2ad97abbde41d103190ca21589af79195e")
            return ([626200,626210,626217,626220,626221,626223,626224],338);
        throw new InvalidDataException("unsupported stable projectile isolation proof");
    }
    static void ValidateStableBulletIsolation(string planPath, Merge row) {
        var proof = StableBulletProof(row);
        Need(row.PreserveDestinationEffectIds is not null
            && row.PreserveDestinationEffectIds.SequenceEqual(proof.Excluded)
            && !row.RequiredEffectIds.Intersect(proof.Excluded).Any(),
            "stable projectile isolation excludes required roots or changed its pinned closure");
        string map = row.DestinationFile.Substring("frpg_sfxbnd_".Length,3);
        int[] allowed = row.SourceFile.Contains("m35") ? [452000,403000,403010,403020,403030,403050,403100]
            : row.SourceFile.Contains("m36") ? [454000,454100,454300]
            : row.SourceFile.Contains("m23") ? [209000] : [251001];
        bool primary = BossActorTransplant.ReadPrimaryInitializations(planPath, required:false).Any(a=>
            a.DestinationMap.StartsWith(map+"_") && Binder(a.SourceMap)==row.SourceFile
            && allowed.Contains(a.SourceArchetype.NpcParamId));
        bool helper = BossActorTransplant.Read(planPath, required:false).Any(a=>
            a.DestinationMap.StartsWith(map+"_") && Binder(a.SourceMap)==row.SourceFile
            && allowed.Contains(a.SourceArchetype.NpcParamId));
        Need(primary || helper,"stable projectile isolation lacks a reviewed donor binding");
    }
    const int LudwigRetainedFxrCount = 596;
    static void ValidateLudwigIsolation(string planPath, Merge row) {
        Need(row.Policy == "ludwig_m34_m23_preserve_bsb_literal_isolation_v1"
            && row.SourceFile == "frpg_sfxbnd_m34.ffxbnd.dcx"
            && row.DestinationFile == "frpg_sfxbnd_m23.ffxbnd.dcx"
            && row.SourceSha256 == "c02322d8ad0e50b18e5f678f3bbfe735971e24aa4c5484f3849ace93f1dfd3b3"
            && row.DestinationSha256 == "b92037c5ae58ac81e5e59f7b9596966faf65ea56bf1b9ea9913045097213cfec"
            && row.PreserveDestinationEffectIds is not null
            && row.PreserveDestinationEffectIds.SequenceEqual(BsbVariants)
            && !row.RequiredEffectIds.Intersect(BsbVariants).Any(),
            "unsupported or changed Ludwig FFX isolation proof");
        var primary = BossActorTransplant.ReadPrimaryInitializations(planPath, required: false);
        var helpers = BossActorTransplant.Read(planPath, required: false);
        var actors = primary.Select(a => (a.SourceMap, a.DestinationMap, a.SourceArchetype))
            .Concat(helpers.Select(a => (a.SourceMap, a.DestinationMap, a.SourceArchetype)))
            .Where(a => a.SourceMap.StartsWith("m34_") && a.DestinationMap.StartsWith("m23_")).ToList();
        Need(actors.Count > 0 && actors.All(a => a.SourceMap == "m34_00_00_00"
            && a.SourceArchetype.ModelName == "c4510"
            && a.SourceArchetype.NpcParamId is 451000 or 451001),
            "Ludwig FFX isolation requires reviewed Ludwig actor bindings");
    }
    static void ValidateWetNurseIsolation(string planPath, Merge row) {
        Need(row.SourceFile == "frpg_sfxbnd_m26.ffxbnd.dcx"
            && row.DestinationFile == "frpg_sfxbnd_m36.ffxbnd.dcx"
            && row.SourceSha256 == "3c6867267f838ed63d7071f95466ba90c3046b302d590ce2780161c32db70bfb"
            && row.DestinationSha256 == "6b3a7971712c29fb16a4eec322254447dba1d8add16e4311d03ae9b24e34be73"
            && row.PreserveDestinationEffectIds is not null
            && row.PreserveDestinationEffectIds.SequenceEqual(new[]{625601,926023})
            && row.RequiredEffectIds.Contains(655105)
            && !row.RequiredEffectIds.Intersect(new[]{625601,926023}).Any(),
            "Wet Nurse isolation provenance or required roots drift");
        var actors = BossActorTransplant.ReadPrimaryInitializations(planPath, required:false)
            .Select(a=>(a.SourceMap,a.DestinationMap,a.SourceArchetype))
            .Concat(BossActorTransplant.Read(planPath, required:false)
                .Select(a=>(a.SourceMap,a.DestinationMap,a.SourceArchetype)))
            .Where(a=>a.SourceMap.StartsWith("m26_") && a.DestinationMap.StartsWith("m36_")).ToList();
        Need(actors.Count > 0 && actors.All(a=>a.SourceMap == "m26_00_00_00"
            && a.SourceArchetype.ModelName == "c5510" && a.SourceArchetype.NpcParamId == 551000),
            "Wet Nurse isolation requires only reviewed Wet Nurse actors");
    }
    static HashSet<string> Preserved(Merge row) => (row.PreserveDestinationEffectIds ?? [])
        .Select(id => $"effect/f{id:D9}.fxr").ToHashSet(StringComparer.OrdinalIgnoreCase);
    static void ValidateLiteralIsolation(Merge row, Dictionary<string, Bnd4File> source,
        Dictionary<string, Bnd4File> destination) {
        if (row.PreserveDestinationEffectIds is null) return;
        var preserved = Preserved(row);
        foreach (string key in preserved)
            Need(source.ContainsKey(key) && (row.Policy is "chalice_destination_literal_isolation_v1" or "stable_bullet_destination_literal_isolation_v1"
                || destination.ContainsKey(key)), "missing pinned excluded effect");
        int count = 0;
        foreach (var (key, file) in source) {
            if (!key.StartsWith("effect/", StringComparison.OrdinalIgnoreCase)
                || !key.EndsWith(".fxr", StringComparison.OrdinalIgnoreCase) || preserved.Contains(key)) continue;
            count++;
            Need(file.Data.Length >= 8 && file.Data[0] == 'F' && file.Data[1] == 'X'
                && file.Data[2] == 'R' && BitConverter.ToUInt16(file.Data, 6) == 2,
                "isolation requires original Bloodborne FXR version 2");
            foreach (int id in row.PreserveDestinationEffectIds) {
                byte[] literal = BitConverter.GetBytes(id);
                Need(file.Data.AsSpan().IndexOf(literal) < 0,
                    "retained FXR references an excluded effect: " + key);
            }
        }
        Need(count == (row.Policy == "chalice_destination_literal_isolation_v1" ? ChaliceProof(row).Retained
            : row.Policy == "stable_bullet_destination_literal_isolation_v1" ? StableBulletProof(row).Retained
            : row.Policy == "wet_nurse_m26_m36_literal_isolation_v1" ? 231 : LudwigRetainedFxrCount),
            "isolated FXR count changed");
    }
    static string EventFile(string map) {
        Need(Regex.IsMatch(map, @"^m\d{2}_\d{2}_\d{2}_\d{2}$"), "invalid EMEVD FFX map");
        return map + ".emevd.dcx";
    }
    static string Binder(string map) {
        _ = EventFile(map);
        return "frpg_sfxbnd_" + map[..3] + ".ffxbnd.dcx";
    }
    internal static List<EmevdRequirement> ReadEmevdRequirements(string planPath) {
        using var doc = JsonDocument.Parse(File.ReadAllText(planPath));
        if (!doc.RootElement.TryGetProperty("boss_emevd_ffx_requirements", out var node)) return [];
        var rows = node.Deserialize<List<EmevdRequirement>>(Json)
            ?? throw new InvalidDataException("invalid boss_emevd_ffx_requirements");
        Need(rows.Count > 0, "boss_emevd_ffx_requirements must not be empty");
        Need(rows.Select(row => (row.SourceEventFile, row.SourceEventId, row.DestinationEventFile,
                    row.DestinationEventId, row.EffectId)).Distinct().Count() == rows.Count,
            "duplicate EMEVD FFX requirement");
        foreach (var row in rows) {
            Need(row.Format == "bb-boss-emevd-ffx-requirement-v1", "unsupported EMEVD FFX requirement format");
            Need(row.SourceEventFile == EventFile(row.SourceMap)
                 && row.DestinationEventFile == EventFile(row.DestinationMap),
                "EMEVD FFX event filename does not match map");
            Need(row.SourceEventSha256 is { Length: 64 }
                 && row.SourceEventSha256.All(c => char.IsAsciiHexDigit(c) && !char.IsUpper(c)),
                "invalid EMEVD FFX source provenance hash");
            Need(row.SourceEventId >= 0 && row.DestinationEventId >= 0 && row.EffectId > 0 && row.OccurrenceCount > 0,
                "invalid EMEVD FFX event, effect ID or occurrence count");
        }
        return rows;
    }
    static EmevdEvent OneEvent(Emevd file, long id, string role) {
        var events = file.Events.Where(item => item.Id == id).ToList();
        Need(events.Count == 1, $"missing or ambiguous {role} event {id}");
        return events[0];
    }
    static int SpawnEffect(EmevdInstruction instruction) {
        Need(instruction.Args.Length == 16, "malformed SpawnOneshotSFX instruction");
        return BitConverter.ToInt32(instruction.Args, 12);
    }
    static void RequireEffects(EmevdEvent item, int effectId, int occurrenceCount, string role) {
        var matches = item.Instructions.Select((instruction, index) => (instruction, index))
            .Where(pair => pair.instruction.Bank == 2006 && pair.instruction.Id == 3)
            .Where(pair => SpawnEffect(pair.instruction) == effectId).ToList();
        Need(matches.Count == occurrenceCount, $"{role} event must contain exactly {(occurrenceCount == 1 ? "one" : occurrenceCount.ToString())} declared SpawnOneshotSFX effect occurrences");
        var instructionIndices = matches.Select(pair => (long)pair.index).ToHashSet();
        Need(!item.Parameters.Any(parameter => instructionIndices.Contains(parameter.InstructionIndex)
                 && parameter.TargetStartByte < 16
                 && parameter.TargetStartByte + parameter.ByteCount > 12),
            $"{role} event parameterizes the declared SpawnOneshotSFX effect operand");
    }
    internal static List<EmevdRequirement> ValidateEmevdInputs(string planPath, string eventDirectory,
        IEnumerable<BossEncounter.Encounter> encounters) {
        var rows = ReadEmevdRequirements(planPath);
        var encounterList = encounters.ToList();
        foreach (var row in rows) {
            string sourcePath = Path.Combine(eventDirectory, row.SourceEventFile);
            Need(File.Exists(sourcePath) && Hash(File.ReadAllBytes(sourcePath)) == row.SourceEventSha256,
                "EMEVD FFX source provenance drift: " + row.SourceEventFile);
            // The reader accepts only the Bloodborne layout.
            var source = Emevd.Read(sourcePath);
            RequireEffects(OneEvent(source, row.SourceEventId, "EMEVD FFX source"), row.EffectId, row.OccurrenceCount,
                "EMEVD FFX source");
            var bound = encounterList.Where(encounter =>
                encounter.DestinationEventFile.Equals(row.DestinationEventFile, StringComparison.OrdinalIgnoreCase)
                && encounter.ChangedEventIds.Concat(encounter.AddedEventIds ?? []).Contains(row.DestinationEventId)).ToList();
            Need(bound.Count == 1, "EMEVD FFX destination event is not one reviewed encounter edit");
        }
        return rows;
    }
    internal static void ValidateEmevdFinal(IEnumerable<EmevdRequirement> requirements, string outputEventDirectory) {
        foreach (var group in requirements.GroupBy(row => row.DestinationEventFile, StringComparer.OrdinalIgnoreCase)) {
            string path = Path.Combine(outputEventDirectory, group.Key);
            Need(File.Exists(path), "missing final EMEVD FFX destination event file");
            var file = Emevd.Read(path);
            foreach (var row in group)
                RequireEffects(OneEvent(file, row.DestinationEventId, "EMEVD FFX destination"), row.EffectId, row.OccurrenceCount,
                    "EMEVD FFX destination");
        }
    }
    internal static void VerifyCoverage(string planPath, IEnumerable<BossSfxTransplant.Applied> effects,
        IEnumerable<CharacterFfxBankRequirements.Validated>? characterRoots = null,
        IEnumerable<BulletFfxRequirements.Verified>? bulletRoots = null) {
        var merges = Read(planPath);
        var expected = new Dictionary<(string SourceFile, string DestinationFile), HashSet<int>>();
        foreach (var effect in effects) {
            var key = (Binder(effect.SourceMap), Binder(effect.DestinationMap));
            if (!expected.TryGetValue(key, out var ids)) expected[key] = ids = [];
            ids.Add(effect.EffectId);
        }
        foreach (var requirement in ReadEmevdRequirements(planPath)) {
            var key = (Binder(requirement.SourceMap), Binder(requirement.DestinationMap));
            if (!expected.TryGetValue(key, out var ids)) expected[key] = ids = [];
            ids.Add(requirement.EffectId);
        }
        foreach (var requirement in characterRoots ?? []) {
            var key = (requirement.SourceBank, requirement.DestinationBank);
            if (!expected.TryGetValue(key, out var ids)) expected[key] = ids = [];
            foreach (var root in requirement.Roots) ids.Add(root.Witness.EffectId);
        }
        foreach (var requirement in bulletRoots ?? []) {
            var row = requirement.Requirement;
            var key = (row.SourceFfxFile, row.DestinationFfxFile);
            if (!expected.TryGetValue(key, out var ids)) expected[key] = ids = [];
            foreach (int effect in row.RequiredEffectIds) ids.Add(effect);
        }
        Need(merges.Count == expected.Count, "FFX merge manifest does not exactly cover declared SFX dependencies");
        foreach (var row in merges) {
            Need(expected.TryGetValue((row.SourceFile, row.DestinationFile), out var required)
                && required.SetEquals(row.RequiredEffectIds),
                "FFX merge required effects do not exactly cover declared SFX dependencies");
        }
    }
    static object Header(Bnd4 bnd) => new { bnd.Version, bnd.Format, Reserved04 = Convert.ToHexString(bnd.Reserved04), bnd.DcxTemplate };
    static void Verify(Bnd4 expected, Bnd4 actual) {
        Need(JsonSerializer.Serialize(Header(expected), Json) == JsonSerializer.Serialize(Header(actual), Json), "FFX binder header changed");
        Need(expected.Files.Count == actual.Files.Count, "FFX round-trip entry count changed");
        for (int i = 0; i < expected.Files.Count; i++) {
            var left = expected.Files[i]; var right = actual.Files[i];
            Need(left.Id == right.Id && left.Name == right.Name && left.Flags == right.Flags
                && left.Data.SequenceEqual(right.Data), "FFX round-trip entry or order changed");
        }
        _ = Index(actual);
    }
    internal static List<Conflict> FindConflicts(string planPath, string originals) {
        var merges = Read(planPath);
        if (merges.Count == 0) return [];
        Need(Directory.Exists(originals), "boss FFX preflight requires original --sfx inputs");
        var cache = new Dictionary<string, (string Sha256, Dictionary<string, Bnd4File> Entries)>(StringComparer.Ordinal);
        Dictionary<string, Bnd4File> Load(string name, string expected) {
            if (!cache.TryGetValue(name, out var bank)) {
                string path = Resolve(originals, name);
                RequireHash(path, expected);
                bank = (Hash(File.ReadAllBytes(path)), Index(Bnd4.Read(path)));
                cache.Add(name, bank);
            }
            Need(bank.Sha256 == expected, "FFX binder provenance drift: " + name);
            return bank.Entries;
        }
        var conflicts = new List<Conflict>();
        foreach (var group in merges.GroupBy(row => row.DestinationFile, StringComparer.Ordinal)
                     .OrderBy(group => group.Key, StringComparer.Ordinal)) {
            var sources = new SortedDictionary<string, Dictionary<string, Bnd4File>>(StringComparer.Ordinal);
            Dictionary<string, Bnd4File>? destination = null;
            foreach (var row in group.OrderBy(row => row.SourceFile, StringComparer.Ordinal)) {
                var source = Load(row.SourceFile, row.SourceSha256);
                destination ??= Load(row.DestinationFile, row.DestinationSha256);
                // A later row with the same destination must still prove its
                // own pin, even when that binder was already cached.
                _ = Load(row.DestinationFile, row.DestinationSha256);
                ValidateLiteralIsolation(row, source, destination!);
                foreach (var id in row.RequiredEffectIds)
                    Need(source.ContainsKey($"effect/f{id:D9}.fxr"), "declared FFX effect missing from donor binder");
                if (row.SourceFile != row.DestinationFile)
                    sources.Add(row.SourceFile, source.Where(item => !Preserved(row).Contains(item.Key))
                        .ToDictionary(item => item.Key, item => item.Value, StringComparer.OrdinalIgnoreCase));
            }
            Need(destination is not null, "FFX preflight has no destination bank");
            var banks = new List<(string Name, Dictionary<string, Bnd4File> Entries)> {
                (group.Key, destination!),
            };
            banks.AddRange(sources.Select(source => (source.Key, source.Value)));
            for (int left = 0; left < banks.Count; left++) {
                for (int right = left + 1; right < banks.Count; right++) {
                    string? entry = banks[left].Entries.Keys
                        .Where(key => banks[right].Entries.TryGetValue(key, out var other)
                                      && !banks[left].Entries[key].Data.SequenceEqual(other.Data))
                        .OrderBy(key => key, StringComparer.OrdinalIgnoreCase)
                        .ThenBy(key => key, StringComparer.Ordinal)
                        .FirstOrDefault();
                    if (entry is not null)
                        conflicts.Add(new Conflict(group.Key, banks[left].Name, banks[right].Name, entry));
                }
            }
        }
        return conflicts;
    }
    internal static int Preflight(string planPath, string originals, string reportPath) {
        string fullReport = Path.GetFullPath(reportPath), fullOriginals = Path.GetFullPath(originals);
        string relative = Path.GetRelativePath(fullOriginals, fullReport);
        Need(Path.GetFullPath(planPath) != fullReport, "FFX preflight report would replace its plan");
        Need(relative == ".." || relative.StartsWith(".." + Path.DirectorySeparatorChar, StringComparison.Ordinal)
             || Path.IsPathRooted(relative), "FFX preflight report must be outside original SFX inputs");
        Need(Directory.Exists(Path.GetDirectoryName(fullReport)), "FFX preflight report parent is missing");
        var conflicts = FindConflicts(planPath, originals);
        File.WriteAllText(fullReport, JsonSerializer.Serialize(new {
            format = "bb-boss-ffx-preflight-v1", conflicts,
        }, Json));
        Console.WriteLine($"ffx_conflicts={conflicts.Count} report={fullReport}");
        return 0;
    }
    internal static List<Applied> Apply(string planPath, string? originals, string outputSfx) {
        var merges = Read(planPath);
        if (merges.Count == 0) return [];
        Need(originals is not null && Directory.Exists(originals), "boss FFX merges require original --sfx inputs");
        var outputs = new Dictionary<string, Bnd4>(StringComparer.Ordinal);
        var reports = new List<(Merge Spec, int SourceCount, int RetainedCount, List<Imported> Imports)>();
        foreach (var row in merges.OrderBy(item => item.DestinationFile, StringComparer.Ordinal).ThenBy(item => item.SourceFile, StringComparer.Ordinal)) {
            string sourcePath = Resolve(originals!, row.SourceFile), destinationPath = Resolve(originals!, row.DestinationFile);
            RequireHash(sourcePath, row.SourceSha256); RequireHash(destinationPath, row.DestinationSha256);
            var source = Bnd4.Read(sourcePath); var sourceIndex = Index(source);
            var originalDestination = Index(Bnd4.Read(destinationPath));
            ValidateLiteralIsolation(row, sourceIndex, originalDestination);
            var preserved = Preserved(row);
            foreach (var id in row.RequiredEffectIds)
                Need(sourceIndex.ContainsKey($"effect/f{id:D9}.fxr"), "declared FFX effect missing from donor binder");
            if (!outputs.TryGetValue(row.DestinationFile, out var destination)) {
                Need(!File.Exists(Resolve(outputSfx, row.DestinationFile)), "refusing to replace staged FFX output");
                outputs[row.DestinationFile] = destination = Bnd4.Read(destinationPath);
            }
            var existing = Index(destination); int retained = destination.Files.Count;
            int nextId = destination.Files.Count == 0 ? 0 : checked(destination.Files.Max(file => file.Id) + 1);
            var imported = new List<Imported>();
            foreach (var file in source.Files) {
                string key = Key(file.Name);
                if (preserved.Contains(key)) {
                    Need(existing.TryGetValue(key, out var native)
                        && native.Data.SequenceEqual(originalDestination[key].Data),
                        "preserved destination effect differs from original destination");
                    continue;
                }
                if (existing.TryGetValue(key, out var retainedFile)) {
                    Need(retainedFile.Data.SequenceEqual(file.Data), "conflicting FFX entry: " + key);
                    continue;
                }
                var clone = new Bnd4File(nextId, file.Name, (byte[])file.Data.Clone()) { Flags = file.Flags };
                nextId = checked(nextId + 1);
                destination.Files.Add(clone); existing.Add(key, clone);
                imported.Add(new Imported(key, clone.Id, Hash(clone.Data), clone.Data.Length));
            }
            Need(sourceIndex.Where(item => !preserved.Contains(item.Key)).All(item => existing.TryGetValue(item.Key, out var found)
                && found.Data.SequenceEqual(item.Value.Data)), "FFX donor-bank closure incomplete");
            reports.Add((row, source.Files.Count, retained, imported));
        }
        Directory.CreateDirectory(outputSfx);
        var hashes = new Dictionary<string, string>(StringComparer.Ordinal);
        foreach (var (name, destination) in outputs) {
            string path = Resolve(outputSfx, name); destination.Write(path);
            Verify(destination, Bnd4.Read(path)); hashes[name] = Hash(File.ReadAllBytes(path));
        }
        return reports.Select(row => new Applied(row.Spec.SourceFile, row.Spec.DestinationFile,
            row.SourceCount, row.RetainedCount, row.Imports, hashes[row.Spec.DestinationFile])).ToList();
    }
}
