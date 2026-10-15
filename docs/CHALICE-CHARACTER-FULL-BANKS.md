# Chalice character bank coverage

All seven existing character proofs can now construct an exact direct-root
delivery plan for all 22 story arenas: 154 contexts. No TAE requirement,
source root, global-bank limitation or isolation exclusion was removed.
The existing m29a→m24_02 and m29c→m24_00 pinned literal isolation policies
still refuse to omit any character's required root. The writer whitelist now
also permits c3130 and c5090 under those exact existing bank/hash proofs.

c5040 is Abhorrent Beast; Watchdog is c5010. Abhorrent Beast's required
m29c roots overlap the m24_00 isolation exclusion list. Its Amelia plan now
delivers the whole unchanged m29c bank into the pinned m24 **area** bank,
while its m29a roots continue into the m24_00 subarea bank. The native writer
found no conflicting entries for m29c→m24. Required IDs including 650410,
650412 and 650497 remain declared and delivered through the area bank.

This is a static delivery construction with a runtime risk: m24_00 contains
different variants of some of these IDs and may take precedence over m24.
No claim is made that the original Abhorrent visuals are selected in gameplay.
The plan carries `area_bank_delivery: true` and an explicit subarea-shadowing
limit. Test the effects in Amelia before treating this route as a visual pass.
Recursive FXR dependencies and runtime precedence remain unvalidated for
every route; the proof retains its existing typed direct-root scope.

Reproduce the full-bank checks against owner originals:

```powershell
python tools/validate_chalice_character_ffx.py --writer work/ffx-writer/BBEnemizerWriter.exe --sfx C:/Users/alari/bb-archipelago/work/boss-smoke-inputs/original-2026-10-01/sfx --output work/chalice-ffx/full
```

Each context invokes the native writer's `--boss-ffx-preflight`, which checks
all entries in the declared complete bank closures, source and destination
SHA256 pins, required-root presence and literal-isolation closure. All 154
contexts returned zero conflicts. The committed validation summary pins the
writer and proof hashes. Context actor IDs in these preflight-only plans are
synthetic policy context; these checks do not validate actor transplantation,
AI, collision, damage, health, phase handoff or runtime effects. Native build
checks must use the real typed actor bindings and donor constructors.
