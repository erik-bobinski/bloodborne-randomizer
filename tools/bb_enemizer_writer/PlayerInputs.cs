using System.Globalization;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using SoulsFormats;

// Read-only extraction into a new private working directory. Nothing here is
// shipped as a pre-extracted table or written back to the player's game.
internal static class PlayerInputs
{
    static string Text(object? value) => value switch {
        null => "", bool flag => flag ? "true" : "false",
        IFormattable number => number.ToString(null, CultureInfo.InvariantCulture),
        _ => value.ToString() ?? "",
    };
    static string Hash(string path) => Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(path))).ToLowerInvariant();
    static string Bare(string name) => name.EndsWith(".dcx", StringComparison.OrdinalIgnoreCase) ? name[..^4] : name;
    static string Cell(PARAM.Row row, string field) => Text((row[field]
        ?? throw new InvalidDataException($"row {row.ID} missing {field}")).Value);
    static object Table(PARAM table, string[] columns) => new {
        columns,
        rows = table.Rows.OrderBy(row => row.ID).Select(row => columns.Select(column => column switch {
            "ID" => Text(row.ID), "Name" => row.Name ?? "", _ => Cell(row, column)
        }).ToArray()).ToArray(),
    };

    public static int Extract(string mapsPath, string gamePath, string defsPath, string outputPath)
    {
        string maps = Path.GetFullPath(mapsPath), output = Path.GetFullPath(outputPath);
        if (Directory.Exists(output) || File.Exists(output))
            throw new InvalidDataException("player input output must be a new directory");
        if (output.StartsWith(maps.TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar,
                              StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("player input output must be outside the game map directory");
        var game = BND4.Read(gamePath);
        var definitions = BND4.Read(defsPath).Files.Select(file => PARAMDEF.Read(file.Bytes)).ToArray();
        PARAM ReadParam(string name) {
            var file = game.Files.Single(file => file.Name.Replace('\\', '/').Split('/').Last() == name + ".param");
            var param = PARAM.Read(file.Bytes);
            param.ApplyParamdef(definitions.Single(definition => definition.ParamType == param.ParamType));
            if (param.Rows.Select(row => row.ID).Distinct().Count() != param.Rows.Count)
                throw new InvalidDataException($"duplicate {name} row ID");
            return param;
        }
        var npcs = ReadParam("NpcParam");
        var effects = ReadParam("SpEffectParam");
        var mapFiles = Directory.EnumerateFiles(maps, "*", SearchOption.AllDirectories)
            .Where(path => Bare(path).EndsWith(".msb", StringComparison.OrdinalIgnoreCase))
            .Order(StringComparer.OrdinalIgnoreCase).ToArray();
        if (mapFiles.Length == 0) throw new InvalidDataException("no player maps found");
        Directory.CreateDirectory(output);
        string[] header = ["map_path", "map_name", "part_name", "part_entity_id", "model_name", "npc_param_id",
            "think_param_id", "talk_id", "chara_init_id", "collision_name", "x", "y", "z", "dummy"];
        using (var inventory = new StreamWriter(Path.Combine(output, "enemy-inventory.tsv"), false, new UTF8Encoding(false))) {
            void Row(params object?[] values) => inventory.WriteLine(string.Join('\t', values.Select(value =>
                Text(value).Replace('\t', ' ').Replace('\r', ' ').Replace('\n', ' '))));
            Row(header.Cast<object?>().ToArray());
            foreach (var path in mapFiles) {
                var map = MSBB.Read(path);
                // Planner inventory paths name the logical MSB, irrespective
                // of whether this installation stores it in a DCX wrapper.
                string relative = Bare(Path.GetRelativePath(maps, path).Replace('\\', '/'));
                string mapName = Path.GetFileNameWithoutExtension(Bare(path));
                foreach (var enemy in map.Parts.Enemies)
                    Row(relative, mapName, enemy.Name, enemy.EntityID, enemy.ModelName, enemy.NPCParamID,
                        enemy.ThinkParamID, enemy.TalkID, enemy.CharaInitID, enemy.CollisionName,
                        enemy.Position.X, enemy.Position.Y, enemy.Position.Z, false);
                foreach (var enemy in map.Parts.DummyEnemies)
                    Row(relative, mapName, enemy.Name, enemy.EntityID, enemy.ModelName, enemy.NPCParamID,
                        enemy.ThinkParamID, enemy.TalkID, enemy.CharaInitID, enemy.CollisionName,
                        enemy.Position.X, enemy.Position.Y, enemy.Position.Z, true);
            }
        }
        string[] npcColumns = ["ID", "GameClearSpEffectID", .. Enumerable.Range(0, 8).Select(i => $"spEffectID{i}")];
        string[] effectColumns = ["ID", "Name", "spCategory", "effectEndurance", "maxHpRate",
            .. new[] { "AttackPowerRate", "DiffenceRate" }.SelectMany(suffix =>
                new[] { "physics", "magic", "fire", "thunder" }.Select(element => element + suffix))];
        File.WriteAllText(Path.Combine(output, "scaling-params.json"), JsonSerializer.Serialize(new {
            format = "bb-enemizer-scaling-params-v1",
            npc_params = Table(npcs, npcColumns), sp_effect_params = Table(effects, effectColumns),
        }));
        var facts = npcs.Rows.ToDictionary(row => Text(row.ID), row => new {
            name = (row.Name ?? "").Trim(), echoes = int.Parse(Cell(row, "getSoul"), CultureInfo.InvariantCulture),
            hp = int.Parse(Cell(row, "hp"), CultureInfo.InvariantCulture),
        });
        File.WriteAllText(Path.Combine(output, "archetype-facts.json"), JsonSerializer.Serialize(facts));
        File.WriteAllText(Path.Combine(output, "player-inputs.json"), JsonSerializer.Serialize(new {
            format = "bb-player-inputs-v1", gameparam_sha256 = Hash(gamePath), paramdef_sha256 = Hash(defsPath),
            maps = mapFiles.ToDictionary(path => Path.GetRelativePath(maps, path).Replace('\\', '/'), Hash),
            files = Directory.GetFiles(output).ToDictionary(path => Path.GetFileName(path), Hash),
        }));
        return 0;
    }
}
