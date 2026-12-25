# Bloodborne Randomizer (fork)

**This is a fork of [Peliarch's Bloodborne randomizer](https://git.peliarch.ca/alaric/bb-archipelago-public) by 4laric.**
The item, enemy and boss randomizers, the logic that keeps seeds finishable, and the native
file writers are their work. Get the official release from [peliarch.ca](https://peliarch.ca/downloads)
or [Nexus Mods](https://www.nexusmods.com/bloodborne/mods/582).

This fork is unofficial and isn't endorsed by the original author. Please report problems with it
here, not to them, unless the official release has the same problem.

![The desktop app's shop settings](app/docs/shops.png)

## What this fork adds

- **Shops and quest gifts** are shuffled together with ordinary pickups. Hunter badges still unlock stock.
- **Visible projectiles.** The game loads effects per area, so enemies moved elsewhere could fire
  projectiles you couldn't see. Their effects now come with them.
- **No more props as enemies.** Characters without combat AI, such as cutscene Queen Yharnam, are never placed.
- **Adjustable rules** for prices, shops, enemy choices, sizes and effects, which you can save and share.
- **A desktop app** in [`app/`](app), written in Rust with GPUI. It keeps a list of your seeds and
  switches between them, or back to the original game, with one click on BBPort.

It is based on standalone release 1.0.1-rc.7 (source `ef63030`), and the original history is kept.
Compare with commit `5f8b066` to see every change.

## Use it

1. Close Bloodborne and BBPort, then open the app and choose your game and mods folders.
2. Change any rules you like and press **Randomize**. The new seed is switched on for you in BBPort.
   With shadPS4, turn it on in BBLauncher's Mod Manager.
3. Start a new character.

To undo it, open **Your seeds** and press **Play this** next to **Original game**. Your game files and
saves are never changed.

![The seed list, with the original game at the top](app/docs/seeds.png)

## What you need

- Bloodborne 1.09, CUSA03173 or CUSA00900, dumped from your own copy. No game files are included here.
- BBPort, or shadPS4 with BBLauncher.
- Windows 10 or 11, 64-bit.

The shop and effect changes have been tried in game on BBPort with CUSA03173. Other setups are untested.

## Build it

You need Python 3.12 with PyInstaller, and Rust. The native writers come unchanged from the official
release, so download and extract [1.0.1-rc.7](https://peliarch.ca/downloads) first.

```powershell
python packaging/build_patched.py <extracted official release> "dist/randomizer" "1.0.1-rc.7 fork"
cargo build --release --manifest-path app/Cargo.toml
copy app\target\release\bb-randomizer.exe "dist\Bloodborne Randomizer.exe"
```

You can also use the command line without the app:

```powershell
BloodborneRandomizer.exe rules > rules.json
BloodborneRandomizer.exe build --runtime bbport --game-root <game folder> --seed <seed> --output <folder> --randomize-enemies --rules rules.json
```

## License

The original project is MIT licensed, copyright 2026 4laric. This fork's changes use the same
[license](LICENSE). [LICENSING.md](LICENSING.md) covers third-party parts and game material.
Bloodborne belongs to Sony Interactive Entertainment and FromSoftware, who have no part in this project.

---

The original project's README follows.

# bb-archipelago

Bloodborne support for Archipelago: an apworld, a deterministic enemy randomizer, and the
runtime research that has to exist before either can report checks automatically.

Supported target: `CUSA03173` or `CUSA00900`, AppVer `01.09`, running under shadPS4.
Both releases ship the byte-identical 01.09 executable the native client targets;
`CUSA00900` has not been gameplay-tested yet (issue #115), and the "good" boss pool's
Chalice Dungeon donors support both releases using their available original donor maps.

Original project code and documentation are [MIT-licensed](LICENSE).
See [licensing scope](LICENSING.md) for third-party dependencies and game material.

This project does not reuse or adapt the existing Bloodborne randomizer. Its code, binaries,
extracted datasets, address tables, and patches are out of scope. See `docs/RESEARCH-BASELINE.md`
for the evidence boundary and the labelling discipline every address claim is held to.
See `CONTRIBUTING.md` for the repo-only contributor path, claiming protocol, and
the evidence and validation requirements used in review.
Player-visible changes and known release limitations are recorded in `CHANGELOG.md`.

## Layout

| Path | What |
| --- | --- |
| `worlds/bloodborne/` | The apworld. `data.py` is design, `runtime_bindings.py` is runtime IDs, and the two must not mix. |
| `bb_launcher/` | Hash-addressed seed cache, transactional shadPS4 overlay activation/recovery, vanilla bypass, and coordinated launch core. |
| `docs/` | Research baseline, logic model, progression DAG, event-flag lanes, enemizer, vertical slice. |
| `research/` | Mined and joined game data plus the catalogs the enemizer and validation run against. |
| `tools/` | Python miners and planners; `msbb_miner` and `bb_enemizer_writer` are C# over BBFormats (`tools/bb_formats`). |
| `tables/` | Cheat Engine tables, including the validated native item-grant harness. |
| `tests/` | `python -m unittest discover -s tests`. |

## Not in the repo

`Archipelago/` (pin upstream instead of vendoring), `research/mined/` (raw extractions from your
own game files — regenerate with `tools/msbb_miner` and `tools/mine_*.py`), build outputs, and
anything under `work/`, `saves/`, or the game dump itself.

The first product-launcher slice is documented in `docs/LAUNCHER.md`. Its
headless core refuses unowned mods, never mutates base/update trees, and can be
exercised with `python -m bb_launcher --help`.

The desktop surface is available with `python -m bb_launcher ui`. Its
**Randomize Enemies** option runs the deterministic planner and guarded MSBB
writer, includes the verified map outputs in the seed cache, activates the
overlay, and starts the configured shadPS4/client/bridge processes.

## Generate

```bash
python Generate.py --player_files_path Players --outputpath out --spoiler 3
```

Verified against Archipelago **0.6.7** on Python 3.11. The world writes the usual multidata plus
`*.bbenemizer.json`; both carry the same `enemizer_seed`. Feed that file to the planner:

```bash
python -m tools.bb_enemizer.cli --ap-request <request> --output work/enemizer/ap-plan.json
```

then apply it with the guarded writer as documented in `docs/ENEMIZER.md`.

For the reproducible varied-grant playtest, copy
`examples/central-yharnam-variety.yaml` into Archipelago's player directory and
generate with seed `52100005`. See `docs/HANDOFF.md` for the complete two-repo
build and live-test procedure.

## Current boundary

Generation emits the complete base-game scope plus the optional Old Hunters
route through Fishing Hamlet:
Central Yharnam, Cathedral Ward, Old Yharnam, Hemwick, Cainhurst, Forbidden
Woods, Iosefka's Clinic, Byrgenwerth, Yahar'gul, both Lecture Building floors,
Nightmare of Mensis, and Nightmare Frontier. Set `include_dlc: true` in the
player YAML to add all seven DLC regions, their progression items, bosses, and
checks; it defaults off. There are 501 base-game locations and 652 with DLC enabled.
The `goal` YAML option follows Bloodborne's three
endings: `submit_to_gehrman` completes after Mergo's Wet Nurse,
`refuse_gehrman` requires Gehrman, and the default `moon_presence` requires
Gehrman plus any three of the four shuffled Third Umbilical Cords.
Set `alternate_hypogean_gaol_routes: true` to add Darkbeast Paarl and its
alternate progression graph. It defaults off because the late Blood Moon path
can bypass the expected Blood-starved Beast route into Old Yharnam. Early
abduction still requires Blood-starved Beast, and enemy randomization preserves
an authored Cathedral Ward Snatcher so access never depends on a lucky roll.
Set `hemwick_access_gate: true` to close the Cathedral Ward-Hemwick boundary
fog until the shuffled Hemwick Access item is received, putting Hemwick and the
Cainhurst checks beyond it behind an explicit progression item. It defaults off,
and with it off the road to Hemwick opens as it does in the vanilla game and no
access item is placed. The static mapping, the flag, and the evidence boundary
are in `docs/HEMWICK-ACCESS-GATE.md`.
Set `one_time_enemy_checks: true` to add the reviewed non-respawning hunter and
unique-enemy checks. It defaults off; the initial conservative tranche contains
Yurie at Byrgenwerth, whose dedicated persistent death-event flag is independent
of her drop. The evidence census and explicit exclusions are in
`docs/ONE-TIME-ENEMY-CHECKS.md`.
Set `consumable_quantity_bonus: X` (0 by default, maximum 20) to add a flat
`+X` copies to every consumable item the seed delivers: at `2`, a Blood Vial
arrives as three and Quicksilver Bullets x3 arrive as five. Only reviewed
spendable consumables are eligible, item names keep their authored base
quantity, a bonused stack is capped by the good's own held-stack limit, and the
per-check pickup-sustain one-Vial/one-Bullet award is unaffected. The eligibility
classification is `CONSUMABLE_ITEM_KEYS` in `worlds/bloodborne/data.py`.
Set `randomize_shops: true` to shuffle which of the ten hunter badges unlocks
each ordinary Blood Echo Bath Messenger stock group. It defaults off and does
not alter prices, stock contents, Insight shops, or Chalice shops.
The fixed-pickup
manifest is regenerated from the canonical map catalog, and the two boss flags
(`12411700`, `12411800`) come from Central Yharnam EMEVD; the Blood-starved
Beast (`12301800`) and Vicar Amelia (`12401800`) flags come from the committed
`m23_00_00_00` / `m24_00_00_00` EMEVD decompiles and have not been seen fire.

The complete suppression plan rewrites the full base-game slice with zero refusals,
including Saw Spear, Torch, the Hunter Set award group, and the category-8
blood-gem pickup. Its slice-1 predecessor (54 edits) was installed and
playtested on shadPS4 0.18.0: a suppressed pickup awarded the one-Vial
placeholder, retained its acquisition flag, and remained collected after
restart. Slice 3 changed the plan digest, so that binder no longer satisfies a
current seed -- rebuild and reinstall it. Seeds require the matching
installed-binder hash witness before the native client arms.

The apworld's Python client remains a manual-check fallback. The native client
in `from-software-archipelago-clients` consumes every runtime flag binding the seed sends,
debounces true reads three times, delivers the Saw Spear and category-4 goods
through the durable r7 grant bridge, and sends Archipelago goal status for the seed's
`goal_location`. The client resolves fresh shadPS4 character-save writes,
requires three stable gameplay-ready observations, and durably binds the first
verified character slot before checks or delivery can arm. Later character
switches are refused.
