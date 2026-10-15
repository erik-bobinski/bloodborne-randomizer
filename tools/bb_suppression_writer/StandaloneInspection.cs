using System.Security.Cryptography;
using System.Text.Json;
using BBFormats;

// Read-only catalog comparison. This never grants a regional support capability.
internal static class StandaloneInspection
{
    static string Hash(byte[] value) => Convert.ToHexString(SHA256.HashData(value)).ToLowerInvariant();

    internal static void Inspect(string catalogPath, string inputPath, string defsPath, string optionsJson)
    {
        var failures = new List<object>();
        var witnesses = new List<object>();
        int locations = 0, targets = 0;
        string? sourceHash = null, defsHash = null, catalogHash = null;
        object? layout = null;
        try {
            var options = JsonSerializer.Deserialize<Dictionary<string, bool>>(optionsJson)
                ?? throw new InvalidDataException();
            byte[] catalogBytes = File.ReadAllBytes(catalogPath);
            catalogHash = Hash(catalogBytes);
            using var catalog = JsonDocument.Parse(catalogBytes);
            if (catalog.RootElement.GetProperty("format").GetString() != "bb-standalone-award-target-catalog-v1")
                throw new InvalidDataException();
            byte[] original = File.ReadAllBytes(inputPath), definitions = File.ReadAllBytes(defsPath);
            sourceHash = Hash(original); defsHash = Hash(definitions);
            var binder = Bnd4.ReadFile(original);
            var lotFiles = binder.Files.Where(f => f.Name.EndsWith("ItemLotParam.param", StringComparison.OrdinalIgnoreCase)).ToList();
            if (lotFiles.Count != 1) throw new InvalidDataException();
            var lots = Param.Read(lotFiles[0].Data);
            var defs = Bnd4.ReadFile(definitions).Files
                .Where(f => f.Name.EndsWith(".paramdef", StringComparison.OrdinalIgnoreCase))
                .Select(f => Paramdef.Read(f.Data))
                .Where(d => d.ParamType == lots.ParamType && d.DataVersion == lots.DataVersion
                    && (lots.Rows.Count == 0 || new ParamLayout(d).RowSize == lots.RowSize)).ToList();
            if (defs.Count != 1) throw new InvalidDataException();
            var bound = lots.Bind(defs[0]);
            layout = new { binder_files = binder.Files.Count, item_lot_rows = lots.Rows.Count,
                param_type = lots.ParamType, data_version = lots.DataVersion,
                row_size = bound.RowSize, definition_count = defs.Count };
            var rows = lots.Rows.GroupBy(r => r.Id).ToDictionary(g => g.Key, g => g.ToList());
            foreach (var entry in catalog.RootElement.GetProperty("entries").EnumerateArray()) {
                bool active = true;
                if (entry.TryGetProperty("when", out var predicates))
                    foreach (var predicate in predicates.EnumerateObject()) {
                        if (predicate.Name is not ("include_dlc" or "alternate_hypogean_gaol_routes" or "one_time_enemy_checks"))
                            throw new InvalidDataException();
                        if (options.GetValueOrDefault(predicate.Name) != predicate.Value.GetBoolean()) active = false;
                    }
                if (!active) continue;
                locations++;
                string? location = entry.GetProperty("location_key").GetString();
                if (!entry.TryGetProperty("targets", out var awardTargets)) continue;
                foreach (var target in awardTargets.EnumerateArray()) {
                    targets++;
                    int id = target.GetProperty("item_lot_id").GetInt32(), slot = target.GetProperty("slot").GetInt32();
                    if (slot < 1 || slot > 8) throw new InvalidDataException();
                    if (!rows.TryGetValue(id, out var matches) || matches.Count != 1) {
                        failures.Add(new { code = "missing_or_ambiguous_lot", location_key = location, item_lot_id = id, slot });
                        continue;
                    }
                    var row = matches[0];
                    var source = target.GetProperty("source");
                    var cells = new Dictionary<string, string> {
                        ["item_category"] = $"lotItemCategory{slot:00}",
                        ["item_id"] = $"lotItemId{slot:00}",
                        ["quantity"] = $"lotItemNum{slot:00}",
                        ["acquisition_flag"] = "getItemFlagId"
                    };
                    bool passed = true;
                    foreach (var cell in cells) {
                        long expected = source.GetProperty(cell.Key).GetInt64();
                        long? actual = row.Has(cell.Value) ? Convert.ToInt64(row[cell.Value]) : null;
                        if (actual != expected) {
                            passed = false;
                            failures.Add(new { code = "award_field_mismatch", location_key = location,
                                item_lot_id = id, slot, field = cell.Key, expected, actual });
                        }
                    }
                    witnesses.Add(new { location_key = location, item_lot_id = id, slot, matches = passed });
                }
            }
        }
        catch (Exception error) when (error is not OutOfMemoryException) {
            // Exception messages from parsers and IO may contain private paths.
            failures.Add(new { code = "unreadable_contract_input", error_type = error.GetType().Name });
        }
        Console.WriteLine(JsonSerializer.Serialize(new {
            format = "bb-standalone-item-inspection-v1", source_sha256 = sourceHash,
            paramdef_sha256 = defsHash, catalog_sha256 = catalogHash, layout,
            checked_locations = locations, checked_targets = targets, witnesses, failures,
            item_contract_matches = failures.Count == 0 && targets > 0,
            award_routes_validated = false, runtime_validated = false,
        }));
    }
}
