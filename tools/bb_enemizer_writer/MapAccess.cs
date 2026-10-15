using System.Numerics;
using BBFormats;

// Name-level access to an MSBB map. Plans, provenance pins and miner evidence
// name parts and regions by their labels (Msbb.Labels: the k-th duplicate of a
// name is "name {k}"), so every lookup here goes through labels. Events and
// models are not labelled; their raw names are used as-is.
internal static class MapAccess
{
    static void Need(bool value, string why) { if (!value) throw new InvalidDataException(why); }

    internal static bool IsEnemy(MsbPart part) => part.Type is MsbPartType.Enemy or MsbPartType.DummyEnemy;

    // The kind strings are part of the actor provenance pin.
    internal static string Kind(MsbPart part) => part.Type switch {
        MsbPartType.Enemy => "enemy",
        MsbPartType.DummyEnemy => "dummy_enemy",
        _ => Msbb.PartKind(part.Type),
    };

    internal static float[] Values(Vector3 value) => [value.X, value.Y, value.Z];

    internal static string? Label(IReadOnlyList<string> labels, int index) => index < 0 ? null : labels[index];

    internal static int IndexOf(IReadOnlyList<string> labels, string? label)
    {
        if (label is null) return -1;
        for (int i = 0; i < labels.Count; i++) if (labels[i] == label) return i;
        return -1;
    }

    internal static int PartIndex(Msbb map, string? label) => IndexOf(map.PartLabels(), label);
    internal static int RegionIndex(Msbb map, string? label) => IndexOf(map.RegionLabels(), label);
    internal static bool HasPart(Msbb map, string? label) => PartIndex(map, label) >= 0;
    internal static bool HasRegion(Msbb map, string? label) => RegionIndex(map, label) >= 0;

    /// <summary>The one part with this label, or an error naming the role.</summary>
    internal static int RequirePart(Msbb map, string label, string role)
    {
        int index = PartIndex(map, label);
        Need(index >= 0, $"missing or ambiguous {role} Part {label}");
        return index;
    }

    internal static int RequireRegion(Msbb map, string label, string role)
    {
        int index = RegionIndex(map, label);
        Need(index >= 0, $"missing or ambiguous {role} region {label}");
        return index;
    }

    internal static IEnumerable<MsbEvent> Events(Msbb map, int type) => map.Events.Where(e => e.Opaque is null && e.Type == type);

    /// <summary>Every entity id in parts, regions and events, unfiltered.</summary>
    internal static IEnumerable<int> AllEntityIds(Msbb map) => map.Parts.Select(p => p.EntityId)
        .Concat(map.Regions.Select(r => r.EntityId))
        .Concat(map.Events.Select(e => e.EntityId));

    /// <summary>Every bound (non-negative) entity id in parts, regions and events.</summary>
    internal static IEnumerable<int> EntityIds(Msbb map) => AllEntityIds(map).Where(id => id >= 0);

    internal static Archetype Archetype(Msbb map, MsbPart part)
    {
        var enemy = new MsbEnemyBlock(part);
        return new Archetype(map.ModelNameOf(part)!, enemy.NpcParamId, enemy.ThinkParamId, enemy.CharaInitId);
    }

    /// <summary>
    /// Index of the model a part should name. Only models of <paramref name="type"/> are considered; a
    /// missing one is added with the given SIB path. Adding a model renumbers every model reference.
    /// </summary>
    internal static int EnsureModel(Msbb map, string name, int type, string sibPath, out bool added)
    {
        for (int i = 0; i < map.Models.Count; i++)
            if (map.Models[i].Type == type && map.Models[i].Name == name) { added = false; return i; }
        added = true;
        return map.AddModel(new MsbModel(type, name, sibPath));
    }

    internal static int EnsureModel(Msbb map, string name, int type, string sibPath = "") =>
        EnsureModel(map, name, type, sibPath, out _);

    /// <summary>Write a map in the container its file name says: ".msb" plain, anything else DCX.</summary>
    internal static void Save(Msbb map, string path) =>
        File.WriteAllBytes(path, path.EndsWith(".msb", StringComparison.OrdinalIgnoreCase) ? map.Write() : map.WriteDcx());
}
