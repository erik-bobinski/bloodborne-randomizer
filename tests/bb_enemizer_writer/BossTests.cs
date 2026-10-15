using BBFormats;

internal static class BossTests
{
    internal static void Run()
    {
        int assertions = 0;
        void Need(bool value) { assertions++; if (!value) throw new Exception("boss merge invariant failed"); }
        void Refused(Action action) {
            try { action(); } catch (InvalidDataException) { assertions++; return; }
            throw new Exception("boss merge accepted invalid input");
        }
        var original = new Emevd();
        foreach (long id in BossCanary.ChangedEvents.Concat(new[] {BossCanary.CompletionEvent, 999L})) {
            var e = new EmevdEvent(id);
            e.Instructions.Add(new EmevdInstruction(1000, 4, new byte[] {0,0,0,0}));
            original.Events.Add(e);
        }
        var compiled = Emevd.ReadFile(original.Write());
        foreach (var e in compiled.Events) e.Instructions[0].Args[0] = 1;
        var pins = BossCanary.ChangedEvents.ToDictionary(id => id,
            id => BossCanary.Fingerprint(compiled.Events.Single(e => e.Id == id)));
        var merged = Emevd.ReadFile(BossCanary.Merge(original, compiled, pins));
        // The packaged patch now requires the player's exact original events;
        // these synthetic originals must not produce the game-derived events.
        Refused(() => BossCanary.NativeRecipe(original));
        string? playerOriginal = Environment.GetEnvironmentVariable("BB_BOSS_ORIGINAL");
        if (!string.IsNullOrWhiteSpace(playerOriginal)) {
            var player = Emevd.Read(playerOriginal);
            var beforePlayer = player.Events.ToDictionary(e => e.Id, BossCanary.Fingerprint);
            var native = BossCanary.NativeRecipe(player);
            using var pinStream = typeof(BossCanary).Assembly.GetManifestResourceStream("boss-event-pins.json")!;
            var nativePins = System.Text.Json.JsonSerializer.Deserialize<Dictionary<long, string>>(pinStream)!;
            Need(native.Events.Count == BossCanary.ChangedEvents.Length);
            foreach (var e in native.Events) Need(BossCanary.Fingerprint(e) == nativePins[e.Id]);
            var persisted = Emevd.ReadFile(BossCanary.Merge(player, native, nativePins));
            foreach (var e in player.Events) {
                Need(BossCanary.Fingerprint(e) == beforePlayer[e.Id]);
                Need(BossCanary.Fingerprint(persisted.Events.Single(row => row.Id == e.Id))
                    == (nativePins.TryGetValue(e.Id, out string? expected) ? expected : beforePlayer[e.Id]));
            }
            Console.WriteLine("PASS: player-original legacy delta output matches all nine reviewed fingerprints");
        }
        foreach (var e in original.Events) {
            Need(e.Instructions[0].Args[0] == 0);
            Need(merged.Events.Single(x => x.Id == e.Id).Instructions[0].Args[0]
                == (BossCanary.ChangedEvents.Contains(e.Id) ? 1 : 0));
        }
        var badPins = new Dictionary<long,string>(pins) {[BossCanary.ChangedEvents[0]] = "wrong"};
        Refused(() => BossCanary.Merge(original, compiled, badPins));
        badPins.Remove(BossCanary.ChangedEvents[0]);
        Refused(() => BossCanary.Merge(original, compiled, badPins));
        compiled.Events.Add(compiled.Events[0]);
        Refused(() => BossCanary.Merge(original, compiled, pins));
        compiled.Events.RemoveAt(compiled.Events.Count - 1);
        compiled.Events.RemoveAt(0);
        Refused(() => BossCanary.Merge(original, compiled, pins));
        Console.WriteLine($"PASS: {assertions} boss event merge assertions");
    }
}
