# CUSA00900 smoke test

CUSA00900 1.09 is accepted by the standalone randomizer and the AP launcher,
but nobody has played it yet. This test covers that gap. Part 1 is automated
and takes about 15 minutes. Parts 2 and 3 are in-game, about 30 minutes each.
Use a fresh character, and back up your shadPS4 save folder first.

## Generation evidence (2026-10-14)

Standalone Chalice generation passed on both regional 1.09 installations
with items, DLC and ordinary enemies enabled. Seed `chalice-cusa00900-1`
produced 69 byte-identical game files across the two regions from source.
Seed `chalice-cusa00900-4` did the same using the packaged CUSA00900 GUI
executable and CUSA03173 console executable with Python and .NET absent
from PATH. The second seed filled all 21 arenas and exercised all nine donor
variants, including both Bloodletting Beasts.

The packaged startup and planning checks and 182 selected standalone tests
passed. The exact development ZIP passed `packaging/release_guard.py` with
SHA-256 `7e63de4b301289350cd91a8030049306c2f3f711514579daa27897e4e25b3708`.
These are generation and binary validation results; in-game fights remain
unverified. The full Part 1 smoke script was updated but not rerun end to end.

AP and BBLauncher generation were subsequently verified through the same
`tools.build_boss_encounters` engine and shared `tools.bb_enemizer.boss_sources`
resolver. With a genuine AP parameter binder and Cathedral Ward event override,
the same seed exercised all nine variants on both regions and produced 69
byte-identical game binaries. The three AP-modified Cathedral Ward events
retained their native fingerprints.

The frozen BBLauncher backend's `prepare_play` path then generated and exported
72 files for a real CUSA00900 AP seed, filling all 21 arenas. Exported files
matched the prepared cache, including the AP common event (event 98000000),
which was byte-identical to the original AP-only build. No game or client was
launched. The development AP launcher passed its frozen startup/GUI check;
its exact ZIP passed the release guard with SHA-256
`31a27c859c2762ea51da5f5003d6c9fa388544dc117b92eeb97157f387a4bec8`.

## 1. Automated checks

You need:

- the `CUSA00900` install (with `CUSA00900-patch` beside it if it is split);
- a standalone package, either the release ZIP or its extracted folder;
- optionally, a `CUSA03173` 1.09 install for the parity check.

From a checkout of `main`, run:

```bash
py -3.12 packaging/smoke_cusa00900.py --package <BloodborneStandaloneRandomizer-...-win-x64.zip> --game-root <folder containing CUSA00900> --reference-root <folder containing CUSA03173> --work <empty folder>
```

Every line should say `PASS`. The script never writes to the game folders or
to BBLauncher. Everything it creates goes under `--work`: one log per command
in `logs/`, `inspect.json` and `smoke-report.json`. A `FAIL` prints the last
lines of the failing command's output. Send `smoke-report.json` plus the
matching log.

## 2. Standalone randomizer in game

Use the package that passed Part 1.

1. Open `BloodborneRandomizer.exe` and choose the `CUSA00900` folder.
   - The app should accept it.
   - Boss pool should offer Vanilla bosses and Choose bosses. The Chalice
     Dungeon preset should pass folder checks when its donor files are present.
2. Settings: seed `cusa00900-smoke`, Include DLC on, Items on, Enemies on,
   Bosses on, Vanilla bosses pool. Press Randomize, then activate the package in
   BBLauncher and start the game.
   - [ ] **Boots:** the title screen loads and a new character reaches
     Iosefka's Clinic.
   - [ ] **Items:** the first pickups are not vanilla. Open
     `BloodborneRandomizer track` for the seed and compare 3 or 4 pickups
     against it.
   - [ ] **Enemies:** Central Yharnam enemies are shuffled. Watch for
     T-posing, falling through the floor, or enemies that never aggro.
   - [ ] **Boss:** the Cleric Beast arena holds the boss the tracker or
     receipt names. The fog gate, health bar, music and kill reward all work.
     After the kill, the lamp lights and reloading the area does not respawn
     the boss.
   - [ ] **DLC (optional):** one DLC item location awards a randomized
     item.
3. Repeat with Choose bosses and the Chalice Dungeon preset. Check at least
   one imported Chalice boss for startup, phases, health bar, effects and kill
   completion. Part 1 checks every selected family and reports actual variants;
   its optional reference run compares both boss pools with CUSA03173.
4. Deactivate the package in BBLauncher afterwards.

## 3. Archipelago in game

The AP launcher and BBLauncher integration use the same boss engine and
regional donor resolver as the standalone randomizer. Include a second run
with Choose bosses and the Chalice Dungeon preset; verify the imported
boss's phases, effects and completion in game. Generation checks do not
establish gameplay compatibility.

1. Generate a solo seed. `examples/playtest-35.yaml` works, or a smaller
   YAML. Host it locally from the launcher's Host page.
2. In the launcher, set the game folder to the folder that contains
   `CUSA00900`. Generate Launch Plan, then run Doctor.
   - [ ] **Doctor:** every line says `PASS`. It names `CUSA00900`, and the
     overlay folder is `CUSA00900-mods`.
3. Press Play.
   - [ ] **Overlay:** `CUSA00900-mods` is created. `CUSA03173-mods` is
     untouched, if you have one.
   - [ ] **Client:** the client attaches and connects, and its native image
     check passes. The 1.09 `eboot.bin` is identical to CUSA03173's, so a
     refusal here is a bug, not a region mismatch.
   - [ ] **Received items:** start inventory arrives in game. The Playtest
     35 YAML grants a Blood Vial and a blood gem.
   - [ ] **Sent items:** picking up a randomized location sends a check that
     shows in the server log.
   - [ ] **Boss kill:** killing one boss (Cleric Beast or Father Gascoigne)
     sends its location check.
   - [ ] **Resume:** quit and relaunch from the launcher. The same overlay
     comes back, and no item is delivered twice.
4. Run the launcher's Vanilla action and confirm `CUSA00900-mods` is
   deactivated.

## What to report

For each section: pass or fail, the seed, the package version, and for any
fail, what you saw plus where (area, boss, item). Attach:

- `smoke-report.json`;
- the launcher's Doctor output;
- the client log.
