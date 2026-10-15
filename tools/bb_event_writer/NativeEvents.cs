using System.Security.Cryptography;
using System.Text.Json;
using BBFormats;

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

    // The JSON contract shared with tools/bb_enemizer/native_events.py and its catalog. Property
    // names (snake_case) and the null "name"/"layer" keys are part of that contract; keep them.
    // Declaration order is serialization order; it matches the dumps the old library produced.
    internal sealed class EventDto {
        public long Id { get; set; }
        public List<InstructionDto> Instructions { get; set; } = [];
        public List<ParameterDto> Parameters { get; set; } = [];
        public int RestBehavior { get; set; }
        public string? Name { get; set; }
    }
    internal sealed class InstructionDto {
        public int Bank { get; set; }
        public int Id { get; set; }
        public byte[] ArgData { get; set; } = [];
        public uint? Layer { get; set; }
    }
    internal sealed class ParameterDto {
        public long InstructionIndex { get; set; }
        public long TargetStartByte { get; set; }
        public long SourceStartByte { get; set; }
        public int ByteCount { get; set; }
        public int UnkId { get; set; }
    }

    internal static EventDto ToDto(EmevdEvent e) => new() {
        Id = e.Id, RestBehavior = (int)e.Rest,
        Instructions = e.Instructions.Select(i => new InstructionDto { Bank = i.Bank, Id = i.Id, ArgData = i.Args }).ToList(),
        Parameters = e.Parameters.Select(p => new ParameterDto {
            InstructionIndex = p.InstructionIndex, TargetStartByte = p.TargetStartByte,
            SourceStartByte = p.SourceStartByte, ByteCount = p.ByteCount, UnkId = p.Reserved }).ToList(),
    };

    internal static EmevdEvent FromDto(EventDto d) {
        Need(d.Instructions.All(i => i.Layer is null), "native event instructions with layers are not Bloodborne");
        var e = new EmevdEvent(d.Id, (EmevdRest)d.RestBehavior);
        e.Instructions.AddRange(d.Instructions.Select(i => new EmevdInstruction(i.Bank, i.Id, i.ArgData)));
        e.Parameters.AddRange(d.Parameters.Select(p => new EmevdParameter(
            p.InstructionIndex, p.TargetStartByte, p.SourceStartByte, p.ByteCount, p.UnkId)));
        return e;
    }

    // Matches the generalized encounter writer's instruction fingerprint, and
    // tools/bb_enemizer/native_events.py fingerprint(): field widths are part of it.
    internal static string Fingerprint(EmevdEvent e) => Fingerprint(ToDto(e));
    internal static string Fingerprint(EventDto e) {
        using var data = new MemoryStream();
        using var writer = new BinaryWriter(data);
        writer.Write(e.Id); writer.Write(e.RestBehavior);
        foreach (var i in e.Instructions) {
            writer.Write(i.Bank); writer.Write(i.Id); writer.Write(i.ArgData.Length);
            writer.Write(i.ArgData); writer.Write(i.Layer.GetValueOrDefault(uint.MaxValue));
        }
        foreach (var p in e.Parameters) {
            writer.Write(p.InstructionIndex); writer.Write(p.TargetStartByte);
            writer.Write(p.SourceStartByte); writer.Write(p.ByteCount); writer.Write(p.UnkId);
        }
        writer.Flush();
        return Hash(data.ToArray());
    }
    static Emevd Read(string path) {
        var file = Emevd.Read(path);
        Need(file.Events.Select(e => e.Id).Distinct().Count() == file.Events.Count, "duplicate original event IDs");
        return file;
    }
    internal static Emevd ApplyReferenceDeltas(string filename, Emevd original, JsonElement root) {
        Need(root.GetProperty("format").GetString() == "bb-native-event-deltas-v1", "unsupported event delta format");
        Need(original.Events.Select(e => e.Id).Distinct().Count() == original.Events.Count, "duplicate original event IDs");
        var originals = original.Events.ToDictionary(e => e.Id);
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
        var result = new Emevd();
        foreach (var record in root.GetProperty("events").EnumerateObject()) {
            var delta = record.Value;
            int rest = (int)delta.GetProperty("rest_behavior").GetUInt32();
            Need(Enum.IsDefined((EmevdRest)rest), "invalid delta restart behavior");
            var dto = new EventDto { Id = delta.GetProperty("id").GetInt64(), RestBehavior = rest };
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
                var instruction = new InstructionDto { Bank = source.Bank, Id = source.Id, ArgData = (byte[])source.Args.Clone() };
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
                // Bloodborne events carry no instruction layers; FromDto refuses any.
                if (operation.TryGetProperty("layer", out var layer) && layer.ValueKind != JsonValueKind.Null)
                    instruction.Layer = layer.GetUInt32();
                dto.Instructions.Add(instruction);
            }
            dto.Parameters = delta.GetProperty("parameters").Deserialize<List<ParameterDto>>(Json)!;
            var e = FromDto(dto);
            Need(Fingerprint(e) == delta.GetProperty("fingerprint").GetString(), "event delta output fingerprint differs");
            result.Events.Add(e);
        }
        Need(result.Events.Count > 0 && result.Events.Select(e => e.Id).Distinct().Count() == result.Events.Count,
             "empty or duplicate event delta output");
        return result;
    }
    public static int Dump(string source, string output) {
        Need(!File.Exists(output), "native dump output already exists");
        var paths = Directory.Exists(source)
            ? Directory.GetFiles(source, "*.emevd.dcx").Order().ToArray() : new[] { source };
        var files = paths.ToDictionary(path => Path.GetFileName(path)!, path => {
            var file = Read(path);
            var events = file.Events.Select(ToDto).ToList();
            return new {
                sha256 = Hash(File.ReadAllBytes(path)), events,
                fingerprints = events.ToDictionary(e => e.Id, Fingerprint),
            };
        });
        Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(output))!);
        File.WriteAllText(output, JsonSerializer.Serialize(files, Json));
        return 0;
    }
    sealed class Recipe {
        public string Format { get; set; } = "";
        public string OriginalSha256 { get; set; } = "";
        public List<EventDto> Events { get; set; } = [];
        public Dictionary<long, string> Fingerprints { get; set; } = [];
        public List<long> ProtectedEvents { get; set; } = [];
    }
    public static int Write(string source, string request, string output) {
        Need(!File.Exists(output), "native event output already exists");
        var recipe = JsonSerializer.Deserialize<Recipe>(File.ReadAllText(request), Json)!;
        Need(recipe.Format == "bb-native-event-recipe-v1", "unsupported native event recipe");
        Need(Hash(File.ReadAllBytes(source)) == recipe.OriginalSha256, "native event source changed");
        var original = Read(source);
        var before = original.Events.ToDictionary(e => e.Id, Fingerprint);
        var ids = recipe.Events.Select(e => e.Id).ToList();
        Need(ids.Count > 0 && ids.Distinct().Count() == ids.Count, "empty or duplicate native event edits");
        Need(ids.ToHashSet().SetEquals(recipe.Fingerprints.Keys), "native recipe fingerprint coverage differs");
        Need(!ids.Intersect(recipe.ProtectedEvents).Any(), "native recipe changes protected progression");
        Need(recipe.ProtectedEvents.All(before.ContainsKey), "missing protected progression event");
        foreach (var e in recipe.Events) {
            Need(e.Id >= 0 && Enum.IsDefined((EmevdRest)e.RestBehavior), "invalid native event identity or restart behavior");
            foreach (var p in e.Parameters) {
                Need(p.InstructionIndex >= 0 && p.InstructionIndex < e.Instructions.Count,
                    "native parameter instruction index outside event");
                Need(p.ByteCount > 0 && p.TargetStartByte >= 0 && p.SourceStartByte >= 0
                    && p.TargetStartByte <= e.Instructions[(int)p.InstructionIndex].ArgData.Length - p.ByteCount,
                    "native parameter target outside instruction arguments");
            }
            Need(Fingerprint(e) == recipe.Fingerprints[e.Id], $"native recipe event {e.Id} differs from fingerprint");
        }
        var merged = Emevd.ReadFile(original.DcxTemplate is null ? original.Write() : original.WriteDcx());
        foreach (var d in recipe.Events) {
            var e = FromDto(d);
            int at = merged.Events.FindIndex(old => old.Id == e.Id);
            if (at < 0) merged.Events.Add(e); else merged.Events[at] = e;
        }
        byte[] bytes = merged.DcxTemplate is null ? merged.Write() : merged.WriteDcx();
        var persisted = Emevd.ReadFile(bytes);
        Need(persisted.Events.Select(e => e.Id).SequenceEqual(merged.Events.Select(e => e.Id)), "native event order changed");
        Need(persisted.LinkedFileOffsets.SequenceEqual(original.LinkedFileOffsets)
            && persisted.Strings.SequenceEqual(original.Strings), "native event link or string data changed");
        foreach (var e in persisted.Events)
            Need(Fingerprint(e) == (recipe.Fingerprints.TryGetValue(e.Id, out var fp) ? fp : before[e.Id]),
                $"native event {e.Id} failed persisted verification");
        Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(output))!);
        File.WriteAllBytes(output, bytes);
        return 0;
    }
}
