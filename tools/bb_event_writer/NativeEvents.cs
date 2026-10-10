using System.Security.Cryptography;
using System.Text.Json;
using SoulsFormats;

// Structured encounter recipes. Shared by BBEventWriter and the enemy writer;
// no script parser, instruction metadata, or external compiler is loaded here.
internal static class NativeEvents
{
    static readonly JsonSerializerOptions Json = new() {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        PropertyNameCaseInsensitive = true,
    };
    static void Need(bool ok, string why) { if (!ok) throw new InvalidDataException(why); }
    static string Hash(byte[] bytes) => Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();

    // Matches the generalized encounter writer's instruction fingerprint.
    internal static string Fingerprint(EMEVD.Event e) {
        using var data = new MemoryStream();
        using var writer = new BinaryWriter(data);
        writer.Write(e.ID); writer.Write((int)e.RestBehavior);
        foreach (var i in e.Instructions) {
            writer.Write(i.Bank); writer.Write(i.ID); writer.Write(i.ArgData.Length);
            writer.Write(i.ArgData); writer.Write(i.Layer.GetValueOrDefault(uint.MaxValue));
        }
        foreach (var p in e.Parameters) {
            writer.Write(p.InstructionIndex); writer.Write(p.TargetStartByte);
            writer.Write(p.SourceStartByte); writer.Write(p.ByteCount); writer.Write(p.UnkID);
        }
        writer.Flush();
        return Hash(data.ToArray());
    }
    static EMEVD Read(string path) {
        var file = EMEVD.Read(path);
        Need(file.Format == EMEVD.Game.Bloodborne, "native events require Bloodborne EMEVD");
        Need(file.Events.Select(e => e.ID).Distinct().Count() == file.Events.Count, "duplicate original event IDs");
        return file;
    }
    internal static EMEVD ApplyReferenceDeltas(string filename, EMEVD original, JsonElement root) {
        Need(root.GetProperty("format").GetString() == "bb-native-event-deltas-v1", "unsupported event delta format");
        Need(original.Format == EMEVD.Game.Bloodborne, "event deltas require Bloodborne originals");
        Need(original.Events.Select(e => e.ID).Distinct().Count() == original.Events.Count, "duplicate original event IDs");
        var originals = original.Events.ToDictionary(e => e.ID);
        var verified = new HashSet<long>();
        foreach (var file in root.GetProperty("dependencies").EnumerateObject()) {
            Need(file.Name == filename, "event delta references a different original file");
            foreach (var pin in file.Value.EnumerateObject()) {
                long id = long.Parse(pin.Name, System.Globalization.CultureInfo.InvariantCulture);
                Need(originals.TryGetValue(id, out var e) && Fingerprint(e) == pin.Value.GetString(),
                     $"unsupported original event {id}");
                verified.Add(id);
            }
        }
        var result = new EMEVD(EMEVD.Game.Bloodborne);
        foreach (var record in root.GetProperty("events").EnumerateObject()) {
            var delta = record.Value;
            var e = new EMEVD.Event(delta.GetProperty("id").GetInt64(),
                (EMEVD.Event.RestBehaviorType)delta.GetProperty("rest_behavior").GetUInt32());
            Need(Enum.IsDefined(e.RestBehavior), "invalid delta restart behavior");
            foreach (var operation in delta.GetProperty("instructions").EnumerateArray()) {
                Need(operation.EnumerateObject().All(p => p.Name is "copy" or "bytes" or "layer"),
                     "event delta contains unsupported instruction fields");
                var reference = operation.GetProperty("copy");
                Need(reference.GetArrayLength() == 3 && reference[0].GetString() == filename,
                     "invalid event instruction reference");
                long id = reference[1].GetInt64();
                int index = reference[2].GetInt32();
                Need(verified.Contains(id), "event instruction has no verified original");
                var instructions = originals[id].Instructions;
                Need(index >= 0 && index < instructions.Count, "event instruction reference is out of range");
                var source = instructions[index];
                var instruction = new EMEVD.Instruction(source.Bank, source.ID, (byte[])source.ArgData.Clone()) {
                    Layer = source.Layer,
                };
                if (operation.TryGetProperty("bytes", out var changes)) {
                    var offsets = new HashSet<int>();
                    foreach (var change in changes.EnumerateArray()) {
                        Need(change.GetArrayLength() == 2, "invalid event operand edit");
                        int offset = change[0].GetInt32(), value = change[1].GetInt32();
                        Need(offset >= 0 && offset < instruction.ArgData.Length && offsets.Add(offset)
                             && value >= 0 && value <= 255, "invalid or duplicate event operand edit");
                        instruction.ArgData[offset] = (byte)value;
                    }
                }
                if (operation.TryGetProperty("layer", out var layer))
                    instruction.Layer = layer.ValueKind == JsonValueKind.Null ? null : layer.GetUInt32();
                e.Instructions.Add(instruction);
            }
            e.Parameters = delta.GetProperty("parameters").Deserialize<List<EMEVD.Parameter>>(Json)!;
            Need(Fingerprint(e) == delta.GetProperty("fingerprint").GetString(), "event delta output fingerprint differs");
            result.Events.Add(e);
        }
        Need(result.Events.Count > 0 && result.Events.Select(e => e.ID).Distinct().Count() == result.Events.Count,
             "empty or duplicate event delta output");
        return result;
    }
    public static int Dump(string source, string output) {
        Need(!File.Exists(output), "native dump output already exists");
        var paths = Directory.Exists(source)
            ? Directory.GetFiles(source, "*.emevd.dcx").Order().ToArray() : new[] { source };
        var files = paths.ToDictionary(path => Path.GetFileName(path)!, path => {
            var file = Read(path);
            return new {
                sha256 = Hash(File.ReadAllBytes(path)), events = file.Events,
                fingerprints = file.Events.ToDictionary(e => e.ID, Fingerprint),
            };
        });
        Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(output))!);
        File.WriteAllText(output, JsonSerializer.Serialize(files, Json));
        return 0;
    }
    sealed class Recipe {
        public string Format { get; set; } = "";
        public string OriginalSha256 { get; set; } = "";
        public List<EMEVD.Event> Events { get; set; } = [];
        public Dictionary<long, string> Fingerprints { get; set; } = [];
        public List<long> ProtectedEvents { get; set; } = [];
    }
    public static int Write(string source, string request, string output) {
        Need(!File.Exists(output), "native event output already exists");
        var recipe = JsonSerializer.Deserialize<Recipe>(File.ReadAllText(request), Json)!;
        Need(recipe.Format == "bb-native-event-recipe-v1", "unsupported native event recipe");
        Need(Hash(File.ReadAllBytes(source)) == recipe.OriginalSha256, "native event source changed");
        var original = Read(source);
        var before = original.Events.ToDictionary(e => e.ID, Fingerprint);
        var ids = recipe.Events.Select(e => e.ID).ToList();
        Need(ids.Count > 0 && ids.Distinct().Count() == ids.Count, "empty or duplicate native event edits");
        Need(ids.ToHashSet().SetEquals(recipe.Fingerprints.Keys), "native recipe fingerprint coverage differs");
        Need(!ids.Intersect(recipe.ProtectedEvents).Any(), "native recipe changes protected progression");
        Need(recipe.ProtectedEvents.All(before.ContainsKey), "missing protected progression event");
        foreach (var e in recipe.Events) {
            Need(e.ID >= 0 && Enum.IsDefined(e.RestBehavior), "invalid native event identity or restart behavior");
            foreach (var p in e.Parameters) {
                Need(p.InstructionIndex >= 0 && p.InstructionIndex < e.Instructions.Count,
                    "native parameter instruction index outside event");
                Need(p.ByteCount > 0 && p.TargetStartByte >= 0 && p.SourceStartByte >= 0
                    && p.TargetStartByte <= e.Instructions[(int)p.InstructionIndex].ArgData.Length - p.ByteCount,
                    "native parameter target outside instruction arguments");
            }
            Need(Fingerprint(e) == recipe.Fingerprints[e.ID], $"native recipe event {e.ID} differs from fingerprint");
        }
        var merged = EMEVD.Read(original.Write());
        foreach (var e in recipe.Events) {
            int at = merged.Events.FindIndex(old => old.ID == e.ID);
            if (at < 0) merged.Events.Add(e); else merged.Events[at] = e;
        }
        byte[] bytes = merged.Write();
        var persisted = EMEVD.Read(bytes);
        Need(persisted.Events.Select(e => e.ID).SequenceEqual(merged.Events.Select(e => e.ID)), "native event order changed");
        Need(persisted.LinkedFileOffsets.SequenceEqual(original.LinkedFileOffsets)
            && persisted.StringData.SequenceEqual(original.StringData), "native event link or string data changed");
        foreach (var e in persisted.Events)
            Need(Fingerprint(e) == (recipe.Fingerprints.TryGetValue(e.ID, out var fp) ? fp : before[e.ID]),
                $"native event {e.ID} failed persisted verification");
        Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(output))!);
        File.WriteAllBytes(output, bytes);
        return 0;
    }
}
