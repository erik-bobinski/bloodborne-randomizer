using System.Globalization;
using System.Text;
using BBFormats;

if (args.Length is < 2 or > 3 || (args.Length == 3 && args[2] != "--fixed-maps-only"))
{
    Console.Error.WriteLine(
        "usage: MSBBMiner <mapstudio-root> <output-directory> [--fixed-maps-only]");
    return 2;
}

string root = Path.GetFullPath(args[0]);
string output = Path.GetFullPath(args[1]);
Directory.CreateDirectory(output);

SearchOption search = args.Length == 3 ? SearchOption.TopDirectoryOnly : SearchOption.AllDirectories;
string[] files = Directory.EnumerateFiles(root, "*", search)
    .Where(path => path.EndsWith(".msb", StringComparison.OrdinalIgnoreCase)
        || path.EndsWith(".msb.dcx", StringComparison.OrdinalIgnoreCase))
    .ToArray();
Array.Sort(files, StringComparer.OrdinalIgnoreCase);

using var treasures = Tsv("msb_treasures.tsv",
    "map_path", "map_name", "scope", "event_name", "event_id", "event_entity_id",
    "event_part_name", "event_region_name", "treasure_part_name", "part_match_count",
    "part_type", "part_entity_id", "model_name", "x", "y", "z",
    "item_lot_1", "item_lot_2", "item_lot_3", "in_chest", "start_disabled");
using var enemies = Tsv("msb_enemies.tsv",
    "map_path", "map_name", "part_name", "part_entity_id", "model_name", "npc_param_id",
    "think_param_id", "talk_id", "chara_init_id", "collision_name", "x", "y", "z", "dummy");
using var regions = Tsv("msb_regions.tsv",
    "map_path", "map_name", "region_name", "entity_id", "shape", "x", "y", "z");
using var failures = Tsv("msb_failures.tsv", "map_path", "error_type", "message");

int parsed = 0, treasureCount = 0, enemyCount = 0, regionCount = 0, failed = 0;
foreach (string file in files)
{
    string relative = Path.GetRelativePath(root, file).Replace('\\', '/');
    string mapName = Path.GetFileNameWithoutExtension(file);
    try
    {
        Msbb msb = Msbb.Read(file);
        // Part and region labels, not raw names: our TSVs have always carried them (events are raw).
        var partLabels = msb.PartLabels();
        var regionLabels = msb.RegionLabels();
        string? PartLabel(int i) => i < 0 ? null : partLabels[i];
        string? RegionLabel(int i) => i < 0 ? null : regionLabels[i];
        var parts = msb.Parts.Select((p, i) => (p, i)).GroupBy(x => partLabels[x.i], StringComparer.Ordinal)
            .ToDictionary(g => g.Key, g => g.Select(x => x.p).ToArray(), StringComparer.Ordinal);

        foreach (var (t, ti) in msb.Events.Select((e, i) => (e, i)).Where(x => x.e.Opaque is null && x.e.Type == MsbEventType.Treasure))
        {
            var block = new MsbTreasureBlock(t);
            string? treasurePart = PartLabel(block.TreasurePartIndex);
            parts.TryGetValue(treasurePart ?? "", out MsbPart[]? matches);
            MsbPart? part = matches?.Length == 1 ? matches[0] : null;
            Row(treasures, relative, mapName, Scope(relative, mapName), t.Name, (int)t.EventId, t.EntityId,
                PartLabel(t.PartIndex), RegionLabel(t.RegionIndex), treasurePart,
                matches?.Length ?? 0,
                part is null ? null : Msbb.PartKind(part.Type), part?.EntityId, part is null ? null : msb.ModelNameOf(part),
                part?.Position.X, part?.Position.Y, part?.Position.Z,
                block.ItemLot(1), block.ItemLot(2), block.ItemLot(3), block.InChest, block.StartDisabled);
            treasureCount++;
        }

        foreach (bool dummy in new[] { false, true })
            foreach (var (e, ei) in msb.Parts.Select((p, i) => (p, i)).Where(x => x.p.Type == (dummy ? MsbPartType.DummyEnemy : MsbPartType.Enemy)))
            {
                var block = new MsbEnemyBlock(e);
                Row(enemies, relative, mapName, partLabels[ei], e.EntityId, msb.ModelNameOf(e), block.NpcParamId,
                    block.ThinkParamId, block.TalkId, block.CharaInitId, PartLabel(block.CollisionPartIndex),
                    e.Position.X, e.Position.Y, e.Position.Z, dummy);
                enemyCount++;
            }

        foreach (var (r, ri) in msb.Regions.Select((r, i) => (r, i)).Where(x => x.r.EntityId > 0))
        {
            Row(regions, relative, mapName, regionLabels[ri], r.EntityId, Msbb.ShapeKind(r.Shape),
                r.Position.X, r.Position.Y, r.Position.Z);
            regionCount++;
        }
        parsed++;
    }
    catch (Exception ex)
    {
        Row(failures, relative, ex.GetType().Name, ex.Message);
        failed++;
    }
}

Console.WriteLine($"files={files.Length} parsed={parsed} failed={failed} treasures={treasureCount} enemies={enemyCount} entity_regions={regionCount}");
return failed == 0 ? 0 : 1;

StreamWriter Tsv(string name, params string[] header)
{
    var writer = new StreamWriter(Path.Combine(output, name), false, new UTF8Encoding(false));
    Row(writer, header.Cast<object?>().ToArray());
    return writer;
}

static void Row(StreamWriter writer, params object?[] values)
{
    writer.WriteLine(string.Join('\t', values.Select(Format)));
}

static string Format(object? value)
{
    string text = value switch
    {
        null => "",
        float f => f.ToString("R", CultureInfo.InvariantCulture),
        double d => d.ToString("R", CultureInfo.InvariantCulture),
        IFormattable formattable => formattable.ToString(null, CultureInfo.InvariantCulture) ?? "",
        _ => value.ToString() ?? "",
    };
    return text.Replace("\t", " ").Replace("\r", " ").Replace("\n", " ");
}

static string Scope(string relative, string mapName)
{
    if (relative.Contains('/', StringComparison.Ordinal) || mapName.StartsWith("m29_", StringComparison.Ordinal))
        return "chalice_template";
    return "fixed_map";
}
