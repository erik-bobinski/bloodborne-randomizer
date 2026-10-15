using System.Numerics;
using System.Text.Json;
using BBFormats;

if (args.Length == 5 && args[0] == "--player-inputs")
    return PlayerInputs.Extract(args[1], args[2], args[3], args[4]);

if (args.Length == 3 && args[0] == "--native-event-dump")
    return NativeEvents.Dump(args[1], args[2]);
if (args.Length == 4 && args[0] == "--native-event-write")
    return NativeEvents.Write(args[1], args[2], args[3]);

if (args.Length == 2 && args[0] == "--boss-event-recipe")
    return BossCanary.ExportRecipe(args[1]);
if (args.Length == 3 && args[0] == "--event-fingerprint")
    return WakeupFallback.PrintFingerprint(args[1], long.Parse(args[2], System.Globalization.CultureInfo.InvariantCulture));
if (args.Length == 5 && args[0] == "--wakeup-fallback")
    return WakeupFallback.Run(args[1], args[2], args[3], args[4]);
if (args.Length == 9 && args[0] == "--boss-native" && args[8] == "--apply")
    return BossCanary.Run(args[1], args[2], args[3], args[4], args[5], args[6], null, args[7]);
if (args.Length == 2 && args[0] == "--boss-event-pins")
    return BossCanary.Inspect(args[1]);
if (args.Length == 2 && args[0] == "--boss-encounter-pins")
    return BossEncounter.Inspect(args[1]);
if (args.Length == 2 && args[0] == "--boss-actor-pins")
    return BossActorTransplant.Inspect(args[1]);
if (args.Length == 2 && args[0] == "--boss-region-pins")
    return BossRegionTransplant.Inspect(args[1]);
if (args.Length == 2 && args[0] == "--boss-object-pins")
    return BossObjectTransplant.Inspect(args[1]);
if (args.Length == 2 && args[0] == "--boss-sfx-pins")
    return BossSfxTransplant.Inspect(args[1]);
if (args.Length == 4 && args[0] == "--boss-ffx-preflight")
    return FfxBundleTransplant.Preflight(args[1], args[2], args[3]);
if (args.Length == 14 && args[0] == "--boss-encounters" && args[9] == "--sfx" && args[11] == "--characters" && args[13] == "--apply")
    return BossEncounter.Run(args[1], args[2], args[3], args[4], args[5], args[6], args[7], args[8], args[10], args[12]);
if (args.Length == 12 && args[0] == "--boss-encounters" && args[9] == "--characters" && args[11] == "--apply")
    return BossEncounter.Run(args[1], args[2], args[3], args[4], args[5], args[6], args[7], args[8], charactersPath: args[10]);
if (args.Length == 12 && args[0] == "--boss-encounters" && args[9] == "--sfx" && args[11] == "--apply")
    return BossEncounter.Run(args[1], args[2], args[3], args[4], args[5], args[6], args[7], args[8], args[10]);
if (args.Length == 10 && args[0] == "--boss-encounters" && args[9] == "--apply")
    return BossEncounter.Run(args[1], args[2], args[3], args[4], args[5], args[6], args[7], args[8]);
if (args.Length == 10 && args[0] == "--boss-scaled" && args[9] == "--apply")
    return BossCanary.Run(args[1], args[2], args[3], args[4], args[5], args[6], args[7], args[8]);
if (args.Length == 8 && args[0] == "--scaled" && args[7] == "--apply")
    return ScalingTransplant.Run(args[1], args[2], args[3], args[4], args[5], args[6]);

if (args.Length == 7 && args[0] == "--ai" && args[6] == "--apply")
    return AiTransplant.Run(args[1], args[2], args[3], args[4], args[5], true);
if (args.Length == 6 && args[0] == "--audit-ai")
    return AiTransplant.Run(args[1], args[2], args[3], args[4], args[5], false);

if (args.Length != 4 || args[3] != "--apply")
{
    Console.Error.WriteLine(
        "usage: BBEnemizerWriter <manifest.json> <MapStudio-input> <output-root> --apply");
    Console.Error.WriteLine(
        "AI: BBEnemizerWriter --ai <manifest.json> <gameparam> <paramdef> <script-input> <script-output> --apply");
    Console.Error.WriteLine(
        "Audit: BBEnemizerWriter --audit-ai <manifest.json> <gameparam> <paramdef> <script-input> <report.json>");
    Console.Error.WriteLine(
        "Scaling (experimental): BBEnemizerWriter --scaled <manifest.json> <built-gameparam> <paramdef> <MapStudio-input> <script-input> <new-output-root> --apply");
    Console.Error.WriteLine(
        "Boss canary (experimental): BBEnemizerWriter --boss-scaled <plan> <built-gameparam> <paramdef> <maps> <scripts> <original-event> <compiled-event> <new-output-root> --apply");
    Console.Error.WriteLine(
        "Native boss canary: BBEnemizerWriter --boss-native <plan> <built-gameparam> <paramdef> <maps> <scripts> <original-event> <new-output-root> --apply");
    Console.Error.WriteLine(
        "Boss encounters: BBEnemizerWriter --boss-encounters <plan> <built-gameparam> <paramdef> <maps> <scripts> <event-input-dir> <compiled-event-dir> <new-output-root> [--sfx <original-sfx-dir>] [--characters <original-character-dir>] --apply");
    Console.Error.WriteLine("Actor evidence: BBEnemizerWriter --boss-actor-pins <original-map.msb.dcx>");
    Console.Error.WriteLine("Region evidence: BBEnemizerWriter --boss-region-pins <original-map.msb.dcx>");
    Console.Error.WriteLine("Object evidence: BBEnemizerWriter --boss-object-pins <original-map.msb.dcx>");
    Console.Error.WriteLine("SFX evidence: BBEnemizerWriter --boss-sfx-pins <original-map.msb.dcx>");
    Console.Error.WriteLine("FFX preflight: BBEnemizerWriter --boss-ffx-preflight <plan.json> <original-sfx-dir> <report.json>");
    Console.Error.WriteLine("Native events: BBEnemizerWriter --native-event-dump <source-or-directory> <output.json>");
    Console.Error.WriteLine("Native event recipe: BBEnemizerWriter --native-event-write <original> <recipe.json> <output>");
    Console.Error.WriteLine("Refuses to write without the explicit --apply argument.");
    return 2;
}

return MapTransplant.Run(args[0], args[1], args[2]);

internal static class MapTransplant
{
public static int Run(string planPath, string mapsPath, string outputPath, bool scalingPrepared = false, bool bossPrepared = false)
{
string manifestPath = Path.GetFullPath(planPath);
string inputRoot = Path.GetFullPath(mapsPath);
string outputRoot = Path.GetFullPath(outputPath);
if (StringComparer.OrdinalIgnoreCase.Equals(inputRoot.TrimEnd(Path.DirectorySeparatorChar),
        outputRoot.TrimEnd(Path.DirectorySeparatorChar)))
{
    Console.Error.WriteLine("input and output roots must differ");
    return 2;
}

var jsonOptions = new JsonSerializerOptions {
    PropertyNameCaseInsensitive = true,
    PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
};
Manifest manifest = JsonSerializer.Deserialize<Manifest>(File.ReadAllText(manifestPath), jsonOptions)
    ?? throw new InvalidDataException("manifest is empty");
if (manifest.Format != "bb-enemizer-plan-v2" || !manifest.DryRun)
    throw new InvalidDataException("expected a dry-run bb-enemizer-plan-v2 manifest");

using var planDocument = JsonDocument.Parse(File.ReadAllText(manifestPath));
if (!bossPrepared && planDocument.RootElement.TryGetProperty("boss_adapter", out _))
    throw new InvalidDataException("boss plan requires --boss-scaled and its verified event adapter");
if (!bossPrepared && planDocument.RootElement.TryGetProperty("boss_encounters", out _))
    throw new InvalidDataException("boss encounter plan requires --boss-encounters and reviewed event manifests");
if (!bossPrepared && planDocument.RootElement.TryGetProperty("boss_contract", out _))
    throw new InvalidDataException("boss contract plan requires --boss-encounters and reviewed event manifests");
if (!bossPrepared && planDocument.RootElement.TryGetProperty("boss_actor_additions", out _))
    throw new InvalidDataException("boss actor additions require --boss-encounters and reviewed map evidence");
if (!bossPrepared && planDocument.RootElement.TryGetProperty("boss_actor_scaling", out _))
    throw new InvalidDataException("boss actor scaling requires --boss-encounters and reviewed map evidence");
if (!bossPrepared && planDocument.RootElement.TryGetProperty("boss_actor_initializations", out _))
    throw new InvalidDataException("boss actor initializations require --boss-encounters and reviewed map evidence");
if (!bossPrepared && planDocument.RootElement.TryGetProperty("boss_generator_additions", out _))
    throw new InvalidDataException("boss generator additions require --boss-encounters and reviewed map evidence");
if (!bossPrepared && planDocument.RootElement.TryGetProperty("boss_region_additions", out _))
    throw new InvalidDataException("boss region additions require --boss-encounters and reviewed map evidence");
if (!bossPrepared && planDocument.RootElement.TryGetProperty("boss_object_additions", out _))
    throw new InvalidDataException("boss object additions require --boss-encounters and reviewed map evidence");
if (!bossPrepared && planDocument.RootElement.TryGetProperty("boss_character_ffx_requirements", out _))
    throw new InvalidDataException("boss character FFX requirements require --boss-encounters and reviewed character evidence");
if (!bossPrepared && planDocument.RootElement.TryGetProperty("boss_character_ffx_bank_requirements", out _))
    throw new InvalidDataException("boss character FFX bank requirements require --boss-encounters and reviewed character and asset evidence");
if (!bossPrepared && planDocument.RootElement.TryGetProperty("boss_ffx_merges", out _))
    throw new InvalidDataException("boss FFX merges require --boss-encounters and reviewed asset evidence");
if (!bossPrepared && planDocument.RootElement.TryGetProperty("boss_sfx_additions", out _))
    throw new InvalidDataException("boss SFX additions require --boss-encounters and reviewed map evidence");
if (!bossPrepared && planDocument.RootElement.TryGetProperty("boss_external_references", out _))
    throw new InvalidDataException("boss external references require --boss-encounters and reviewed event evidence");
if (!scalingPrepared && planDocument.RootElement.TryGetProperty("scaling", out var scaling)
    && scaling.GetProperty("enabled").GetBoolean())
    throw new InvalidDataException("scaling requires --scaled; map-only mode cannot apply parameter clones");

var changesByMap = new Dictionary<string, List<Change>>(StringComparer.Ordinal);
foreach (Swap swap in manifest.Swaps)
{
    foreach (string destination in swap.DestinationKeys)
    {
        int split = destination.IndexOf(':');
        if (split <= 0 || split == destination.Length - 1)
            throw new InvalidDataException($"invalid destination key {destination}");
        string map = BareMap(destination[..split]);
        string part = destination[(split + 1)..];
        if (!swap.DestinationSources.TryGetValue(destination, out Archetype? physicalSource))
            throw new InvalidDataException($"{destination}: missing physical source provenance");
        changesByMap.GetOrAdd(map).Add(new Change(part, physicalSource, swap.Target));
    }
}

// Transactional preflight: resolve, parse, and source-check every requested
// map before creating the output root or writing the first file.
var loadedMaps = new Dictionary<string, (
    string Input,
    Msbb Msb,
    Dictionary<string, PartState> OriginalStates,
    HashSet<string> OriginalModels)>(StringComparer.Ordinal);
foreach ((string map, List<Change> changes) in changesByMap.OrderBy(entry => entry.Key))
{
    if (changes.Select(change => change.PartName).Distinct(StringComparer.Ordinal).Count() != changes.Count)
        throw new InvalidDataException($"{map}: duplicate physical destination Part alias");
    string input = ResolveMap(inputRoot, map);
    Msbb msb = Msbb.Read(input);
    var parts = PartsByName(msb);
    var originalStates = parts.ToDictionary(
        entry => entry.Key, entry => PartState.Capture(msb, entry.Value), StringComparer.Ordinal);
    var originalModels = EnemyModelNames(msb);
    foreach (Change change in changes)
    {
        if (!parts.TryGetValue(change.PartName, out int part))
            throw new InvalidDataException($"{map}: missing Part {change.PartName}");
        RequireSource(map, msb, part, change.Source);
    }
    loadedMaps.Add(map, (input, msb, originalStates, originalModels));
}

Directory.CreateDirectory(outputRoot);
int mapsWritten = 0, partsWritten = 0, modelsAdded = 0;
foreach ((string map, List<Change> changes) in changesByMap.OrderBy(entry => entry.Key))
{
    (string input, Msbb msb, Dictionary<string, PartState> originalStates,
        HashSet<string> originalModels) = loadedMaps[map];
    string output = Path.Combine(outputRoot, Path.GetFileName(input));
    var parts = PartsByName(msb);

    foreach (Change change in changes)
    {
        int index = parts[change.PartName];
        PartInvariant before = PartInvariant.Capture(msb, index);
        // Adding a model renumbers model references only; part indices are unchanged.
        int model = MapAccess.EnsureModel(msb, change.Target.ModelName, MsbPartType.Enemy, "", out bool added);
        if (added) modelsAdded++;
        MsbPart part = msb.Parts[index];
        var enemy = new MsbEnemyBlock(part);
        part.ModelIndex = model;
        enemy.NpcParamId = change.Target.NpcParamId;
        enemy.ThinkParamId = change.Target.ThinkParamId;
        enemy.CharaInitId = change.Target.CharaInitId;
        before.RequireUnchanged(map, msb, index);
        partsWritten++;
    }

    MapAccess.Save(msb, output);
    VerifyRoundTrip(output, changes, originalStates, originalModels);
    mapsWritten++;
}

Console.WriteLine(
    $"maps={mapsWritten} parts={partsWritten} models_added={modelsAdded} output={outputRoot}");
return 0;
}

static string BareMap(string map)
{
    if (map.EndsWith(".msb.dcx", StringComparison.OrdinalIgnoreCase))
        map = map[..^".msb.dcx".Length];
    if (map.EndsWith(".msb", StringComparison.OrdinalIgnoreCase))
        map = map[..^".msb".Length];
    return map.ToLowerInvariant();
}

static string ResolveMap(string root, string map)
{
    // Miner-derived plan keys retain the ".msb" extension because
    // Path.GetFileNameWithoutExtension strips only ".dcx"; accept bare map
    // ids and the miner-suffixed form alike.
    string bare = BareMap(map);
    string compressed = Path.Combine(root, bare + ".msb.dcx");
    if (File.Exists(compressed)) return compressed;
    string plain = Path.Combine(root, bare + ".msb");
    if (File.Exists(plain)) return plain;
    throw new FileNotFoundException($"no MSBB for {map} under {root} (tried {compressed}, {plain})");
}

// Enemy and dummy-enemy parts by label, enemies first.
static Dictionary<string, int> PartsByName(Msbb msb)
{
    var labels = msb.PartLabels();
    var result = new Dictionary<string, int>(StringComparer.Ordinal);
    foreach (int type in new[] { MsbPartType.Enemy, MsbPartType.DummyEnemy })
        for (int i = 0; i < msb.Parts.Count; i++)
            if (msb.Parts[i].Type == type) result.Add(labels[i], i);
    return result;
}

static HashSet<string> EnemyModelNames(Msbb msb) => msb.Models.Where(model => model.Type == MsbPartType.Enemy)
    .Select(model => model.Name).ToHashSet(StringComparer.Ordinal);

static void RequireSource(string map, Msbb msb, int index, Archetype expected)
{
    Archetype actual = MapAccess.Archetype(msb, msb.Parts[index]);
    if (actual != expected)
    {
        throw new InvalidDataException(
            $"{map}:{msb.PartLabels()[index]}: source drift; manifest expects "
            + $"{expected.ModelName}/{expected.NpcParamId}/{expected.ThinkParamId}/{expected.CharaInitId}, "
            + $"file has {actual.ModelName}/{actual.NpcParamId}/{actual.ThinkParamId}/{actual.CharaInitId}");
    }
}

static void VerifyRoundTrip(
    string path,
    List<Change> changes,
    Dictionary<string, PartState> originals,
    HashSet<string> originalModels)
{
    Msbb check = Msbb.Read(path);
    var parts = PartsByName(check);
    if (!parts.Keys.ToHashSet(StringComparer.Ordinal).SetEquals(originals.Keys))
        throw new InvalidDataException($"round-trip Part set changed: {path}");
    var changesByPart = changes.ToDictionary(change => change.PartName, StringComparer.Ordinal);
    foreach ((string name, int index) in parts)
    {
        PartState before = originals[name];
        before.Invariant.RequireSame(path, check, index);
        Archetype target = changesByPart.TryGetValue(name, out Change? change)
            ? change.Target : before.Archetype;
        if (MapAccess.Archetype(check, check.Parts[index]) != target)
            throw new InvalidDataException($"round-trip verification failed: {path}:{name}");
    }
    var outputModels = EnemyModelNames(check);
    if (!originalModels.IsSubsetOf(outputModels))
        throw new InvalidDataException($"round-trip removed an original enemy model: {path}");
}

}

sealed record Manifest(string Format, bool DryRun, List<Swap> Swaps);
sealed record Swap(
    string LogicalKey,
    List<string> DestinationKeys,
    Dictionary<string, Archetype> DestinationSources,
    Archetype Source,
    Archetype Target);
sealed record Archetype(string ModelName, int NpcParamId, int ThinkParamId, int CharaInitId);
sealed record Change(string PartName, Archetype Source, Archetype Target);
sealed record PartState(Archetype Archetype, PartInvariant Invariant)
{
    public static PartState Capture(Msbb map, int index) => new(
        MapAccess.Archetype(map, map.Parts[index]), PartInvariant.Capture(map, index));
}

sealed record PartInvariant(
    string Name, string Description, int InstanceId, string SibPath,
    Vector3 Position, Vector3 Rotation, Vector3 Scale,
    uint[] DrawGroups, uint[] DispGroups, uint[] BackreadGroups,
    int EntityId, byte UnkE04, byte UnkE05, byte UnkE06, byte UnkE07,
    byte LanternId, byte LodParamId, byte UnkE0E, byte UnkE0F,
    int TalkId, int UnkT18, string? CollisionName, short UnkT20,
    string?[] MovePointNames, int InitAnimId, int DamageAnimId)
{
    // Names are labels, and references are captured as the labels they resolve
    // to, so an edit that renumbers indices elsewhere in the map is not a change.
    public static PartInvariant Capture(Msbb map, int index)
    {
        var part = map.Parts[index];
        var enemy = new MsbEnemyBlock(part);
        var labels = map.PartLabels();
        var regions = map.RegionLabels();
        return new(
            labels[index], part.Comment, part.InstanceId, part.SibPath,
            part.Position, part.Rotation, part.Scale,
            part.DrawGroups, part.DisplayGroups, part.BackreadGroups, part.EntityId,
            part.Entity[4], part.Entity[5], part.Entity[6], part.Entity[7],
            part.Entity[12], part.Entity[13], part.Entity[14], part.Entity[15],
            enemy.TalkId, enemy.UnkT18, MapAccess.Label(labels, enemy.CollisionPartIndex), enemy.UnkT20,
            Enumerable.Range(0, 8).Select(i => MapAccess.Label(regions, enemy.MovementRegion(i))).ToArray(),
            enemy.InitAnimId, enemy.DamageAnimId);
    }

    public void RequireUnchanged(string map, Msbb msb, int index)
    {
        PartInvariant after = Capture(msb, index);
        bool same = this with { DrawGroups = [], DispGroups = [], BackreadGroups = [], MovePointNames = [] }
            == after with { DrawGroups = [], DispGroups = [], BackreadGroups = [], MovePointNames = [] };
        same &= DrawGroups.SequenceEqual(after.DrawGroups)
            && DispGroups.SequenceEqual(after.DispGroups)
            && BackreadGroups.SequenceEqual(after.BackreadGroups)
            && MovePointNames.SequenceEqual(after.MovePointNames);
        if (!same)
            throw new InvalidDataException($"{map}:{Name}: writer changed a protected Part field");
    }

    public void RequireSame(string map, Msbb msb, int index) => RequireUnchanged(map, msb, index);
}

static class DictionaryExtensions
{
    public static List<TValue> GetOrAdd<TKey, TValue>(
        this Dictionary<TKey, List<TValue>> dictionary, TKey key) where TKey : notnull
    {
        if (!dictionary.TryGetValue(key, out List<TValue>? values))
        {
            values = [];
            dictionary.Add(key, values);
        }
        return values;
    }
}
