# Standalone item, enemy and boss randomizer

This is a separate local randomizer path. It does not install Archipelago, run
`Generate.py` or `MultiServer`, connect to an Archipelago room, or use the AP
client. The existing launcher’s **Create & host** feature remains a localhost
Archipelago session and does not satisfy this contract.

The implemented path includes a local item planner, native item/enemy builder,
the reviewed boss shuffle, and exporter for the existing BBLauncher.

## Windows package

`packaging/build_standalone.ps1` produces `BloodborneStandaloneRandomizer`
with `BloodborneRandomizer.exe` and self-contained native writers. Players need
no installed Python, .NET, or Archipelago runtime. The package carries derived
planner tables and one slim boss container (both listed below); it reads the
player's original game archives to generate a new seed locally. It does not
contain `research/bb_inputs.db`, any game archive or binary, or any full
parameter dump. The only decompiled event scripts it carries are the 27 boss
shuffle needs, inside `research/enemizer/standalone_boss_inputs.sqlite` (an
owner decision, preferred over a runtime decompiler). `build_standalone.ps1`
fails if any other database, archive, binary, loose script or dump appears,
and its `package-manifest.json` records `includes_decompiled_event_scripts`.

### Desktop app

Players use a small tkinter window (`tools/bb_standalone_app/`). The package
freezes `packaging/standalone_entry.py` twice over one shared onedir runtime:
`BloodborneRandomizer.exe` (console subsystem) and
`BloodborneRandomizerGUI.exe` (windowed). `packaging/merge_windowed_twin.py`
refuses the package unless both builds have an identical `_internal` runtime.
Double-clicking the console executable with no arguments starts the windowed
twin and exits, so no console window lingers; `build`, `export`, `verify` and
`--help` keep their console behaviour and exit codes.

The window takes the game folder (`CUSA03173`, its `dvdroot_ps4`, or a parent)
and BBLauncher's `Mods` folder, a seed, and the player-facing `build` options.
It resolves shadPS4's separate `CUSA03173-UPDATE`/`-patch` folder over the base
game with the same rules as the launcher's `GameInstall` (title ID, AppVer
01.09, at most one update), checks every required original file up front, and
stages the layered MapStudio and AI script files in its own work directory.
With **Randomize bosses** it also checks and stages the map and common event
files (plus the Chalice event files and maps for the good pool), the
`frpg_sfxbnd_*` effect banks and the `c*.anibnd.dcx` animation binders, using
the AP launcher's file-name rules; a missing file is listed by path before
anything is written. Staging these needs a few GB of free space.
It then runs the same builder, exports an inactive package into `Mods` with
the receipt under `%LOCALAPPDATA%\BloodborneRandomizer\receipts`, and verifies
the export against the build. It never writes inside the game folder, never
activates the package, and surfaces exporter refusals as messages. The
displayed version comes from `tools/bb_standalone_app/version.py`, which reads
an optional bundled `standalone-version.json`.

After a successful run the app removes one of its own builds (older than a
day, never the one it just made) only when a newer build has the same
identity and byte-identical build receipt, or when no package of that name is
in `Mods` or `Mods-Active` and the app has set that package's export receipt
aside as superseded. Builds no export receipt refers to are kept.

Ordinary enemy seeds now record their [RNG version](ENEMIZER-RNG.md). Fresh
setups use `slot-v2`; saved setups without a version keep `legacy-v1`. Choose
the algorithm in **Advanced enemy options**, or pass
`--enemy-rng-version legacy-v1` to reproduce an older CLI seed. The selected
version is part of the package identity and does not change boss assignment.

All decisions live in tkinter-free modules covered by
`tests/test_standalone_app.py`; `gui.py` only lays out widgets.

`BloodborneRandomizer.exe build` uses the same code: `--game-root` accepts
the same folders, the update folder is layered over the base game, the same
files are staged (beside `--output`, removed afterwards) and the same
`BuildConfig` reaches the builder, so a seed and options give the same
package name from either executable. Neither offers a reduced item pool,
unscaled enemies, partial enemy coverage or preserved locomotion: the full
pool, scaling normalization and the expanded tranches are always on (the
builder below still takes those switches). Items are on by default; use
`--no-randomize-items` to leave awards unchanged. Ordinary enemies and bosses
have separate `--randomize-enemies` and `--randomize-bosses` switches. A
boss-only build leaves item awards and ordinary enemies unchanged. The development overrides
(`--maps`, `--enemy-scripts`, `--boss-events`, `--boss-sfx`,
`--boss-characters`, writers, `--dotnet`) replace the corresponding game
input, which is then not required in the game folder.

```powershell
.\BloodborneRandomizer.exe build `
  --game-root "D:\Games\CUSA03173\dvdroot_ps4" `
  --seed "my-seed" --output "D:\Randomizer\my-seed" `
  --no-randomize-items --randomize-bosses --boss-pool reviewed

.\BloodborneRandomizer.exe export `
  --overlay "D:\Randomizer\my-seed" `
  --zip-root "D:\Randomizer\exports" `
  --receipt-root "D:\Randomizer\receipts"
```

The overlay must be a new directory outside the game installation. Export and
receipt directories must already exist. Extract the exported mod folder into
the existing BBLauncher's `Mods` directory and activate it there with the game
stopped. `build --help`, `export --help`, and `verify --help` describe the options.

To build the Windows distribution from source, use Python 3.12 with
`packaging/requirements-build.txt`, the .NET SDK, and the pinned SoulsFormatsNEXT
checkout:

```powershell
.\packaging\build_standalone.ps1 `
  -SoulsFormatsNextRoot "D:\Source\SoulsFormatsNEXT" `
  -PythonExecutable "D:\Python312\python.exe"
```

Pass `-ReleaseVersion standalone-vX.Y.Z` (or `standalone-vX.Y.Z-rc.N`) to stamp
a release. This bundles `standalone-version.json` and sets the Windows version
resources of all four executables. It also sets the manifest's
`product_version` and names the archive
`BloodborneStandaloneRandomizer-X.Y.Z-win-x64.zip`. Without it the build is
`dev`. Releases are built, signed, smoke-tested and published by
`.github/workflows/standalone-release.yaml`; see
[STANDALONE-RELEASE.md](STANDALONE-RELEASE.md) and the player-facing
[STANDALONE-CHANGELOG.md](STANDALONE-CHANGELOG.md).

[Clean Windows distribution evidence](standalone-windows-package-checkpoint.json)
records the package at commit `938e129`, all 39 focused tests, and a complete
frozen build/export/verify run with PATH limited to Windows system directories.
All 37 decompressed game payloads match the source build exactly. That
checkpoint predates 1.0 packaging. It describes an obsolete build: one
executable, the research bundle still packaged, no windowed twin, no boss
shuffle, and no version stamping or signing. It is kept as historical
evidence. The current package is checked by
`packaging/smoke_standalone_package.py` in CI.

## Planner development interface

To generate an item plan directly from source:

```powershell
python -m tools.bb_standalone `
  --seed my-seed `
  --source-hashes source-hashes.json `
  --output standalone-item-plan.json
```

`source-hashes.json` must pin both original archives under the exact keys
`dvdroot_ps4/param/gameparam/gameparam.parambnd.dcx` and
`dvdroot_ps4/paramdef/paramdef.paramdefbnd.dcx`. The planner reads no game file
and writes no game, mod, or save file. It emits `bb-standalone-item-plan-v1`
for the guarded native writer.

The writer receives the tracked catalog as a separate, hash-bound input:

```powershell
BBSuppressionWriter.exe --standalone-items `
  standalone-item-plan.json `
  tools/bb_standalone/award_targets.json `
  gameparam.parambnd.dcx `
  paramdef.paramdefbnd.dcx `
  randomized-gameparam.parambnd.dcx `
  --apply
```

The plan records the SHA-256 of the exact catalog file bytes. The catalog maps
each `item_key` to one exact native category, ID, and quantity, and maps each
location to its complete delivery, alternative, and retirement target set.
Rows without a `when` object are active in the base profile; conditional rows
name the option that activates them. The writer derives the active location set
from those conditions and rejects arbitrary subsets, changed rewards, changed
targets, unsupported active rows, or source archive drift. Version 1 fixes the
consumable quantity bonus at zero, so reward quantity has no range policy.

The default catalog covers every seeded location that has a native award path.
It distinguishes mutually exclusive award branches from continuation rewards:
alternative branches receive the same randomized reward, while continuation
rows are retired so one pickup cannot grant several copies. Every target pins
the original ItemLot row, slot, category, item ID, quantity, and acquisition
flag. An unknown active route stops generation with its location key and source
kind. The opt-in Yurie one-time-enemy check is currently such a gap because the
original encounter has no ItemLot award.

The standalone pool contains native inventory awards only. The AP-created
Hemwick gate is disabled. The Forbidden Woods password stays the original
Amelia altar memory event and is represented as fixed logical progression, not
as a category-255 inventory grant. Moon Presence remains a completion-only
milestone because its original terminal event awards no ItemLot. No network
placeholder, sustain award, AP trap, recipient, slot, server, or ledger appears
in the plan.

Placement is deterministic. Progression items are placed only at currently
reachable locations, then the remainder is shuffled over the unfilled target
set. A separate sphere replay collects the completed plan and refuses it unless
every placement and the selected ending are reachable. This is a local
single-player fill policy; it does not reproduce Archipelago’s multiworld fill.

The ordinary enemy planner and guarded writers are composed by the standalone
builder below. It emits its own seed identity and receipts. Existing AP
`SeedIdentity`, `.bb-ap-owner.json`, runtime configuration, client ledger, and
process plans are not used by the standalone build or export.

The intended shipped package is a separate Bloodborne Randomizer artifact with
the local planner and guarded writers. It may reuse the launcher's verified
overlay transaction, restore path, source hashing, enemy toolchain, and
BBLauncher data-mod export. It must omit the apworld, `bb-ap-client.exe`,
Archipelago generator/server discovery, server/password fields, and AP runtime
configuration. Static ItemLot awards make the game itself persist acquisitions;
the randomizer does not write saves.

Static analysis and round-trip tests establish plan and file integrity. They do
not establish gameplay behavior. Runtime acceptance remains separate.


## Native static reward writer

Build the native writer with the pinned SoulsFormatsNEXT dependency, then run:

```powershell
dotnet BBSuppressionWriter.dll --standalone-items `
  standalone-item-plan.json tools/bb_standalone/award_targets.json `
  original-gameparam.parambnd.dcx original-paramdef.paramdefbnd.dcx `
  output-gameparam.parambnd.dcx --apply
```

The writer verifies both original input hashes, the exact catalog file hash,
active location set, item-to-reward mapping, and every source award slot before
staging. It preserves native acquisition flags and all unplanned parameter cells,
binder entries and metadata. Category-8 rewards require original native recipe
witnesses. It refuses existing outputs and emits a receipt after round-trip
verification. This mode does not apply AP placeholders or alter Hunter's Tool
stat requirements.

[Original-input native evidence](standalone-native-items-checkpoint.json) covers
503 default locations / 552 physical award targets and 654 DLC locations / 712
targets. Both plans pass the independent progression replay and native writer.
The generator also passes all 128 combinations of supported boolean options
(excluding the explicitly unsupported opt-in Yurie check). A `python -S`
subprocess verifies generation without installed Archipelago dependencies.


## Combined item and enemy build

`tools/build_standalone_randomizer.py` generates one standalone overlay. Supply
original `--gameparam` and `--paramdef` files, `--item-writer`, `--seed`, a new
`--output` directory, and `--apply`. Native DLLs also require `--dotnet`.
Add `--randomize-enemies --maps <complete-original-MapStudio> --enemy-scripts
<original-script-directory> --enemy-writer <writer>`. Destination-based scaling
is on by default; `--no-normalize-enemy-scaling` turns it off. No AP request or installed AP world is
required. `--include-dlc` includes DLC item locations.

The standalone enemy path reads no research bundle. It uses two slim tables
generated from `research/bb_inputs.db` by `tools/build_standalone_enemy_data.py`:

- `research/enemizer/standalone_enemy_inventory.tsv`: the fixed-map rows of the
  mined enemy inventory, with the miner's columns unchanged. These are exactly
  the rows the planner keeps. Chalice-template rows are left out. This is the
  default `--enemy-inventory`.
- `research/enemizer/standalone_scaling_params.json`: the NpcParam and
  SpEffectParam cells that scaling normalization reads. It has the tier and
  free-effect-slot columns of each natively tiered NpcParam row, and the 13
  native ladder SpEffect rows.

`tests/test_standalone_enemy_data.py` regenerates both tables and requires a
byte-identical match. It also requires that the bundle and the slim tables give
byte-identical enemy plans. The native scaling writer still checks every
planned change against the player's own gameparam. The build identity records
each table's SHA-256 as `enemy_inventory` and `enemy_scaling_params`.

When items are selected, the item writer runs first. Enemy and boss scaling
consume that archive; otherwise they start from the original gameparam. Source hashes, exact native
receipts and output inventories are verified before publication. The build emits
`standalone-build-identity.json` and `standalone-build-receipt.json`; it does not
activate the overlay. From source, the `item_planner`, `enemy_planner` and
`boss_builder` tool hashes cover the Python sources; in the frozen package
they cover both `BloodborneRandomizer.exe` and `BloodborneRandomizerGUI.exe`
(each embeds the frozen code) in a fixed order, so the identity does not
depend on which of the two ran the build.

A [real combined build](standalone-composed-native-checkpoint.json) passes with
503 item locations, 308 logical enemy replacements across 545 physical parts in
22 maps, 14 AI bundles with zero unresolved goals, and 226 scaled NPCs. All 45
receipt files were independently hash-checked. This is build validation, not live
acceptance.


## Boss shuffle

`--randomize-bosses` adds the reviewed boss shuffle to a standalone build,
independently of ordinary enemy randomization. The builder also accepts the
older `--shuffle-bosses` spelling. Options are:

- `--boss-pool reviewed` (default) or `--boss-pool good`, labelled "Only the
  good bosses (experimental)" as in the launcher;
- `--no-winter-lanterns`, which needs both ordinary enemy randomization and boss
  shuffle for its event patches;
- scaling follows `--normalize-enemy-scaling`/`--no-normalize-enemy-scaling`;
- the enemy seed (`--enemy-seed`, else the build seed) drives both assignments
  when ordinary enemies are selected; a boss-only build uses the build seed;
- with `--expanded-coverage`, the ordinary planner also releases the
  `scripted` tranche, exactly when the launcher does (expanded tranches plus a
  boss pool).

The builder refuses every other combination before any tool runs, including
`--wakeup-event` in a boss build and `--enemy-inventory` with boss shuffle
(the ordinary plan must use the bundled inventory, which matches the boss
builder's container rows). Besides `--maps` and `--enemy-scripts` it
reads the original `--boss-events` (every reviewed arena's map events,
`common.emevd.dcx`, the Winter Lantern callee maps when selected, and for the
good pool `m29.emevd.dcx` and the Chalice donor event files), `--boss-sfx`
(`frpg_sfxbnd_*.ffxbnd.dcx`) and `--boss-characters` (`c*.anibnd.dcx`). The
good pool also needs the nine Chalice donor maps under their dungeon folders in
`--maps`. `BloodborneRandomizer.exe build` and the desktop app resolve these
from the game folder (update over base) and stage only the named files.

Composition matches the launcher's `build_boss_encounters`, without the AP
Cathedral/Hemwick event overrides:

1. If items are selected, the item writer runs first. Otherwise the original
   gameparam goes directly to the next selected category.
2. If ordinary enemies are selected, their planner runs as a dry run with
   `--normalize-scaling` (required by the boss/ordinary composer) from the
   slim scaling table, even when the player declines scaling.
3. `tools/standalone_boss_builder.py` runs the unchanged
   `tools/build_boss_encounters.py` (the frozen package dispatches it as
   `--internal-boss-builder`) with `--pool`, the selected seed, the composed or
   original gameparam, the player's maps, AI scripts, events, effect banks and
   animations, and `--no-scaling` when scaling is off. It receives
   `--ordinary-plan` only when ordinary enemies are selected.
4. Its native writer (`BBStandaloneEnemyWriter.exe`, the same
   `BBEnemizerWriter` binary) checks the player's original event binaries
   against `tools/bb_enemizer/native_event_catalog.json`, compiles the
   reviewed recipes and owns all map, AI, parameter, event and effect output,
   including the wakeup and scripted-AI fallbacks. The standalone
   `--scaled`, `--ai` and `--wakeup-fallback` stages do not run.

The standalone builder then verifies the boss overlay as one closed file set,
with the launcher's boss-ingress name rules: the parameter archive,
top-level `MapStudio/*.msb.dcx`, `script/mNN_NN_NN_00.luabnd.dcx`,
`event/mNN_NN_NN_NN.emevd.dcx` and `sfx/frpg_sfxbnd_mNN.ffxbnd.dcx`, plus the
retained plans and receipts. The scaling and AI receipts must bind the input
archive and the retained plans. Every rewritten event's recorded original hash
must equal the player's source hash. When an ordinary plan exists, the boss
plan must absorb exactly its wakeup and scripted fallbacks.

The build identity adds `options.bosses`, the source hash of every event,
effect, animation and Chalice map input, and tool hashes for the boss builder,
the slim container and every `tools/bb_enemizer/*.json` resource. It also adds
`boss_plan_sha256` and `boss_report_sha256`; the receipt adds `boss_writer`.
The exporter allows boss event and effect paths only when `options.bosses` is
present. It cross-checks every boss game file against the boss writer's report
and every encounter against the recorded original event hash. A skipped item
build records `options.items.enabled=false` and omits the item plan and writer
receipt. Legacy identities without that field imply items enabled. The
identity and export receipt also record the selected runtime (`shadps4` or
`bbhost`), which changes the package identity.

### Slim boss inputs

Boss planning reads the research bundle through a module-level `BUNDLE` in
about 60 modules. The standalone package instead ships
`research/enemizer/standalone_boss_inputs.sqlite`, which uses the bundle's
schema and is generated by `tools/build_standalone_enemy_data.py`. It contains:

- all 27 `event/*.emevd.dcx.js` decompiled event scripts, verbatim;
- `mined/msb_enemies.tsv` reduced to the header, fixed-map rows and rows of
  the ten Chalice maps the donor manifest names (5,804 rows, kept verbatim
  and in order);
- `params/NpcParam.csv` and `params/SpEffectParam.csv` holding exactly the
  cells already in `standalone_scaling_params.json`;
- `mined/standalone_original_literals.txt`, the integer literals of the
  bundled mined tables, so the boss modules' fail-closed identifier-collision
  scans over `event/` and `mined/` see the same integers.

`tools.bb_inputs.redirect_default_bundle` serves reads addressed to the
default bundle path from that container. Only `tools/standalone_boss_builder.py`
activates it. With no redirect, every bundle read, and so the AP path, is
unchanged. A path missing from the container fails closed. `--check` compares
the container's logical content, because sqlite file bytes vary by library
version.

`tests/test_standalone_boss_inputs.py` checks the container contents and the
redirect, and plans a 12-route sample from both the bundle and the container
in separate interpreters, requiring identical plans. Run the full matrix of
all 258 catalogued routes with:

```powershell
python -m tools.check_standalone_boss_inputs
```

This is Python planning equivalence with native pins stubbed. The player's
own event, map and effect binaries are still checked natively at build time.
Eight boss modules' collision scans read named mined tables instead of every
integer: five read only `msb_enemies.tsv` column 3, and three read whole cells
of `msb_enemies.tsv` and `msb_regions.tsv`. Against the container they see
fewer original IDs (the omitted Chalice rows and the regions table). These
scans only reject fixed project allocations, which the AP path validates
against the full bundle. They never choose an ID, so the plans stay equal.

### Validation status

Boss shuffle uses the same reviewed encounter builder as the Archipelago
launcher, where it is being playtested. The gameplay status recorded in
[ENEMIZER-BOSS-SHUFFLE](ENEMIZER-BOSS-SHUFFLE.md) and
[NATIVE-BOSS-EVENTS](NATIVE-BOSS-EVENTS.md) predates that playtesting and is
out of date; this section does not restate per-boss results. The good pool is
the more experimental of the two. The standalone integration has passed native
builds against local original game inputs: a boss-only reviewed build produced
15 encounters and 22 boss swaps, and a combined item/ordinary/boss build
produced 331 swaps. Both passed overlay receipt validation; the boss-only ZIP
export also passed verification. These are offline build checks, not a gameplay
test or a packaged Windows release test.

## Install through the existing BBLauncher

The exporter uses BBLauncher's existing data-mod layout, with native game paths
under a single named package. It requires no launcher fork or Archipelago
companion. Generate a ZIP with existing output directories:

```powershell
python tools/export_standalone_mod.py export `
  --overlay <standalone-build> --zip-root <zip-directory> `
  --receipt-root <receipt-directory>
```

Or use `--mods-root <BBLauncher/Mods>` in place of `--zip-root` to create an
inactive package directly in its mod library. It refuses active mod directories,
existing packages, altered build files, and paths outside the receipt. Verification
metadata stays outside the package; only native game data is installed.

Extract a ZIP's single package folder into BBLauncher's `Mods` directory, then
activate that package using BBLauncher's Mod Manager with the game stopped.
Starting Bloodborne through BBLauncher requires no AP client or server.

`python tools/export_standalone_mod.py verify --package <folder-or-zip>
--receipt <export-receipt.json> --overlay <standalone-build>` verifies the export
against the original build. The [native export checkpoint](standalone-bblauncher-export-checkpoint.json)
contains 37 game payload files from the combined item/enemy test seed. Export
verification passed; in-game standalone acceptance remains untested.

## Original-input test gate

Set `BB_STANDALONE_WRITER_INPUTS` to a JSON manifest containing `writer`,
`gameparam`, and `paramdef` paths, then run
`python tools/run_tests.py --expect-file tests/expected_counts.tsv
--require test_standalone_item_writer=5`. This requires all five native
round-trip and refusal tests to execute. Hosted CI lacks those original inputs
and permits their exact skips; it still collects the tests.

## Shared pool curation

Standalone builds invoke the same `tools.bb_enemizer.cli` planner and bundle the
same `enemy_tags.json`, `slot_policy.json`, and `archetype_facts.json` as the AP
path. Their enemy inventory and scaling cells come from the slim tables above
rather than from the research bundle. Changes to these shared rules are included when the standalone package is
rebuilt. Existing ZIPs and already-generated seeds do not update themselves.

The standalone entry point always releases the expanded tranches when enemies
are randomized, and always shuffles bosses with the AP launcher's reviewed
boss-shuffle encounter builder (above). Changes to the boss adapters, native event catalogue or
boss data reach the standalone package when it is rebuilt; regenerate the
slim container with `tools/build_standalone_enemy_data.py` whenever the bundle
changes (`--check` and the tests fail until you do).
The local item planner is separate from AP item generation, so AP-only item-pool
changes need an explicit standalone integration.
