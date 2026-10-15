using System.Buffers.Binary;
using BBFormats;

internal static class WakeupFallbackTests
{
    static byte[] Args(params int[] values) {
        var bytes = new byte[values.Length * 4];
        for (int i = 0; i < values.Length; i++) BinaryPrimitives.WriteInt32LittleEndian(bytes.AsSpan(i * 4, 4), values[i]);
        return bytes;
    }
    internal static void Run()
    {
        int assertions = 0;
        void Need(bool value, string message = "wakeup fallback invariant failed") { assertions++; if (!value) throw new Exception(message); }
        void Refused(Action action) { try { action(); } catch (InvalidDataException) { assertions++; return; } throw new Exception("unsupported native wakeup witness accepted"); }

        // Bloodborne instructions carry no layers, so layer preservation is not tested here,
        // and argument blocks are whole 4-byte words.
        Emevd Fixture(int flag = 1, int entity = 2410148) {
            var file = new Emevd();
            var constructor = new EmevdEvent(0);
            constructor.Instructions.Add(new EmevdInstruction(3, 4, [9,8,7,6]));
            constructor.Instructions.Add(new EmevdInstruction(2000, 0, Args(8,12415130,entity,9000,9061,52410270,112499,112400,flag)));
            constructor.Instructions.Add(new EmevdInstruction(2000, 0, Args(9,12415130,2410149,9000,9061,52410270,112499,112400,1)));
            file.Events.Add(constructor);
            var callee = new EmevdEvent(12415130);
            callee.Instructions.Add(new EmevdInstruction(1003, 2, new byte[8]));
            for (int i = 1; i < 9; i++) callee.Instructions.Add(new EmevdInstruction(2003, i, BitConverter.GetBytes(i)));
            callee.Instructions.Add(new EmevdInstruction(1001, 3, Args(0,60)));
            file.Events.Add(callee);
            file.Events.Add(new EmevdEvent(77) { Instructions = { new EmevdInstruction(2,3,[1,2,3,4]) } });
            return Emevd.ReadFile(file.Write());
        }

        var row = new WakeupFallback.Row("m24_01_00_00:c1120_0009", 2410148, "m24_01_00_00", 12415130);
        var parsed = WakeupFallback.ValidatePlan("{\"swaps\":[{\"logical_key\":\"m24_01_00_00:c1120_0009\"}],\"wakeup_fallbacks\":[{\"logical_key\":\"m24_01_00_00:c1120_0009\",\"entity_id\":2410148,\"map\":\"m24_01_00_00\",\"event_id\":12415130}]} ");
        Need(parsed.Count == 1 && parsed[0] == row, "plan schema row not parsed exactly");
        Refused(() => WakeupFallback.ValidatePlan("{\"swaps\":[],\"wakeup_fallbacks\":[{\"logical_key\":\"m24_01_00_00:c1120_0009\",\"entity_id\":2410148,\"map\":\"m24_01_00_00\",\"event_id\":12415130}]}"));
        Refused(() => WakeupFallback.ValidatePlan("{\"swaps\":[{\"logical_key\":\"m24_01_00_00:c1120_0009\"}],\"wakeup_fallbacks\":[{\"logical_key\":\"m24_01_00_00:c1120_0009\",\"entity_id\":2410149,\"map\":\"m24_01_00_00\",\"event_id\":12415130}]}"));
        var original = Fixture();
        string calleeBefore = BossCanary.Fingerprint(original.Events.Single(e => e.Id == 12415130));
        var untouched = original.Events.Single(e => e.Id == 77).Instructions[0].Args.ToArray();
        WakeupFallback.Apply(original, [row], calleeBefore);
        var result = Emevd.ReadFile(original.Write());
        var constructor = result.Events.Single(e => e.Id == 0);
        Need(constructor.Instructions.Count == 3);
        Need(constructor.Instructions[0].Bank == 3 && constructor.Instructions[0].Id == 4 && constructor.Instructions[0].Args.SequenceEqual(new byte[] {9,8,7,6}));
        Need(constructor.Instructions[1].Bank == 1001 && constructor.Instructions[1].Id == 3 && constructor.Instructions[1].Args.SequenceEqual(new byte[8]));
        Need(constructor.Instructions[2].Bank == 2000 && constructor.Instructions[2].Args.SequenceEqual(Args(9,12415130,2410149,9000,9061,52410270,112499,112400,1)), "other initializer changed");
        Need(BossCanary.Fingerprint(result.Events.Single(e => e.Id == 12415130)) == calleeBefore, "callee changed");
        Need(result.Events.Single(e => e.Id == 77).Instructions[0].Args.SequenceEqual(untouched), "unrelated event changed");

        var wrongBody = Fixture();
        Refused(() => WakeupFallback.Apply(wrongBody, [row], "wrong"));
        var wrongInitializer = Fixture(flag: 0);
        string validBody = BossCanary.Fingerprint(wrongInitializer.Events.Single(e => e.Id == 12415130));
        Refused(() => WakeupFallback.Apply(wrongInitializer, [row], validBody));
        var missing = Fixture(entity: 2410149);
        validBody = BossCanary.Fingerprint(missing.Events.Single(e => e.Id == 12415130));
        Refused(() => WakeupFallback.Apply(missing, [row], validBody));
        var duplicate = Fixture();
        duplicate.Events.Single(e => e.Id == 0).Instructions.Add(duplicate.Events.Single(e => e.Id == 0).Instructions[1]);
        validBody = BossCanary.Fingerprint(duplicate.Events.Single(e => e.Id == 12415130));
        Refused(() => WakeupFallback.Apply(duplicate, [row], validBody));
        var parameterized = Fixture();
        parameterized.Events.Single(e => e.Id == 0).Parameters.Add(new EmevdParameter(1, 0, 0, 4));
        validBody = BossCanary.Fingerprint(parameterized.Events.Single(e => e.Id == 12415130));
        Refused(() => WakeupFallback.Apply(parameterized, [row], validBody));

        // Sewer rat ambush 12410340: same suppression, its own pins and body.
        Emevd Ambush(int home = 2412236) {
            var file = Fixture();
            var constructor = file.Events.Single(e => e.Id == 0);
            constructor.Instructions.Add(new EmevdInstruction(2000, 0, Args(6,12410340,2410226,home,10,2412220)));
            constructor.Instructions.Add(new EmevdInstruction(2000, 0, Args(7,12410340,2410227,2412237,10,2412220)));
            var rat = new EmevdEvent(12410340);
            rat.Instructions.Add(new EmevdInstruction(2004, 5, Args(0,10,0)));
            file.Events.Add(rat);
            return Emevd.ReadFile(file.Write());
        }
        var ratRow = new WakeupFallback.Row("m24_01_00_00:c1100_0000", 2410226, "m24_01_00_00", 12410340);
        var ratPlan = WakeupFallback.ValidatePlan("{\"swaps\":[{\"logical_key\":\"m24_01_00_00:c1100_0000\"}],\"wakeup_fallbacks\":[{\"logical_key\":\"m24_01_00_00:c1100_0000\",\"entity_id\":2410226,\"map\":\"m24_01_00_00\",\"event_id\":12410340}]}");
        Need(ratPlan.Count == 1 && ratPlan[0] == ratRow, "ambush plan row not parsed exactly");
        Refused(() => WakeupFallback.ValidatePlan("{\"swaps\":[{\"logical_key\":\"m24_01_00_00:c1100_0000\"}],\"wakeup_fallbacks\":[{\"logical_key\":\"m24_01_00_00:c1100_0000\",\"entity_id\":2410226,\"map\":\"m24_01_00_00\",\"event_id\":12415130}]}"));
        var ambush = Ambush();
        string wakeBody = BossCanary.Fingerprint(ambush.Events.Single(e => e.Id == 12415130));
        string ratBody = BossCanary.Fingerprint(ambush.Events.Single(e => e.Id == 12410340));
        Refused(() => WakeupFallback.Apply(Ambush(), [ratRow], wakeBody, null));
        Refused(() => WakeupFallback.Apply(Ambush(), [ratRow], wakeBody, "wrong"));
        Refused(() => WakeupFallback.Apply(Ambush(home: 2412230), [ratRow], wakeBody, ratBody));
        WakeupFallback.Apply(ambush, [ratRow, row], wakeBody, ratBody);
        var ratResult = Emevd.ReadFile(ambush.Write()).Events.Single(e => e.Id == 0).Instructions;
        Need(ratResult.Count == 5);
        Need(ratResult[1].Bank == 1001 && ratResult[1].Id == 3 && ratResult[1].Args.SequenceEqual(new byte[8]), "wakeup row not suppressed alongside ambush");
        Need(ratResult[3].Bank == 1001 && ratResult[3].Id == 3 && ratResult[3].Args.SequenceEqual(new byte[8]), "ambush initializer not suppressed");
        Need(ratResult[4].Bank == 2000 && ratResult[4].Args.SequenceEqual(Args(7,12410340,2410227,2412237,10,2412220)), "unplanned ambush initializer changed");
        Need(WakeupFallback.AmbushBodyFingerprint is null || WakeupFallback.AmbushBodyFingerprint.Length == 64, "pinned ambush fingerprint is malformed");
        Console.WriteLine($"PASS: {assertions} native wakeup fallback assertions");
    }
}
