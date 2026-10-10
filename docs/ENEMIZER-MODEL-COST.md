# Model-loading diagnostics and variety audit

Issue [#537](https://github.com/4laric/bb-archipelago/issues/537) adds offline,
nonrestrictive diagnostics. Ordinary seeds and their planner are unchanged.
No archive-size budget, cap, model ban or placement restriction is added.

`tools.bb_enemizer.model_cost` starts with the complete physical Part inventory,
applies each plan destination, and retains every untouched Part's original
model. This includes protected, dummy and scripted Parts present in that
inventory. NPC/Think variants using one model count as one family. Replacement
and retained family sets can overlap. Explicit `boss_actor_additions` are also
counted from each destination map/Part and its source model, with collisions
rejected. The **union** of replacement, retained and added model sets is the
final referenced model set. A family's character and animation archives are each counted once
per map state or canonical area; explicitly shared files count once by resolved
path. Vanilla model sets and archive totals are included for comparison.

Map-state rows stay separate. Canonical area rows union their references; they
do not assert those alternate states or every Part are loaded simultaneously.
The report omits unused MSB Model entries, actors spawned outside the mined Part
inventory, and assets loaded through other mechanisms. If a replacement names
a destination absent from the inventory, the audit reports the mismatch rather
than silently dropping it. Explicit additions do not require vanilla inventory
rows for their newly created destination Parts.

Archive bytes are the **on-disk sizes of local character and animation files**.
They are a comparison proxy, never measured VRAM. They do not include runtime
texture allocations, decompression, effects or other dependencies. `known_bytes`
is the sum of available distinct files; `complete_bytes` is null whenever an
expected archive size is unresolved. `unknown` means no local archive input (or
no character-archive filename); `missing` means supplied roots lack that file.
Neither means zero bytes. No threshold determines whether a seed can run.

## Windows offline measurement on alaric_laptop

Run from the repository root. These commands only read game files and write
reports under `work`; they do not launch, install or activate an overlay.
Use the serial/AppVer and paths of the actual installation being measured.

For an existing launcher build, pass its `seed-manifest.json` directly. The tool
reads the retained plan named in that manifest and verifies its SHA-256:

```powershell
$SeedBuild = 'C:\path\to\launcher\cache\your-seed-build'
$BaseChr = 'C:\path\to\install\CUSA03173\dvdroot_ps4\chr'
$UpdateChr = 'C:\path\to\install\CUSA03173-patch\dvdroot_ps4\chr'
python -m tools.bb_enemizer.model_cost --plan "$SeedBuild\seed-manifest.json" --chr $UpdateChr --chr $BaseChr --output work/model-cost/installed-seed.json
```

Replace those path values with the actual build/install directories. Omit
`--chr $UpdateChr` if there is no update layer; if the active overlay has a `chr`
directory, pass it first. Repeated `--chr` roots resolve the exact filename from
highest to lowest precedence; a nonexistent archive directory is an input error.
The manifest records the retained plan digest;
the report records that digest, the inventory digest and archive source paths.
For a newer mined inventory, pass `--inventory <its-msb_enemies.tsv>` to both
planning and reporting. The default is the committed
`research/enemizer/standalone_enemy_inventory.tsv`, not a list of swapped Parts.

To generate an ordinary baseline and a separate maximum-variety plan:

```powershell
python -m tools.bb_enemizer.cli --inventory research/enemizer/standalone_enemy_inventory.tsv --seed 537-baseline --output work/model-cost/baseline-plan.json
python -m tools.bb_enemizer.model_variety --focus m24_01 --output work/model-cost/variety-plan.json
python -m tools.bb_enemizer.model_cost --plan work/model-cost/baseline-plan.json --chr $UpdateChr --chr $BaseChr --output work/model-cost/baseline-cost.json
python -m tools.bb_enemizer.model_cost --plan work/model-cost/variety-plan.json --chr $UpdateChr --chr $BaseChr --output work/model-cost/variety-cost.json
```

The focused command keeps areas outside Central Yharnam vanilla. Omit `--focus`
to maximize replacement-family variety separately in every area. To test an
expanded policy, pass exactly the same `--tags`, `--slot-policy`, repeatable
`--release-file` and `--preserve-locomotion` inputs to the ordinary and variety
commands. The variety audit emits a standard `bb-enemizer-plan-v2` for existing
offline map/AI writers, including required wakeup/scripted fallback records.
It does not generate scaling clones or the reviewed boss encounter overlay.

Inspect area rows without summing mutually exclusive states or counting shared
families twice:

```powershell
$Report = Get-Content work/model-cost/variety-cost.json -Raw | ConvertFrom-Json
$Report.areas | Select-Object map, distinct_replacement_models, distinct_retained_models, distinct_models, distinct_vanilla_models
$Report.areas | ForEach-Object { [PSCustomObject]@{ area=$_.map; known_archive_bytes=$_.archive_cost.known_bytes; complete_archive_bytes=$_.archive_cost.complete_bytes; unresolved=$_.archive_cost.unresolved.Count } }
```

For known shared archives, `--asset-map` accepts a JSON file mapping model to
archive name, for example `{"c1231":{"animation":"c1230.anibnd.dcx"}}` (schema
example, **not a game-data claim**). Supply aliases only from inspected local
binders or an attributed asset-dependency record. No sibling-filename heuristic
silently supplies aliases. Exact character filenames remain the default.

## Variety objective and evidence boundary

The audit maximizes **distinct compatible replacement model families per
canonical area**, not bytes, final model-union size or simultaneous residency.
This is a fixed deterministic audit with an explicit `legacy-v1` witness RNG
marker, not an ordinary randomly seeded gameplay profile.
It asks the existing planner for each family's `stress:family` witnesses, then
uses maximum bipartite matching between families and logical slots. Each matched
family receives a separate slot; remaining slots receive compatible witnessed
choices. Protected copies, source models, alternate-state coupling, donor
eligibility, bans and existing compatibility remain the planner's responsibility.
The manifest records the maximum and achieved family counts per area. If several
families can use only one slot, the maximum correctly remains one.

This is original repository code using the existing `Slot`, `Swap`, planner and
inventory APIs. Input IDs come exclusively from the committed original mined
inventory or a caller's own game-derived inventory. Archive sizes come from
local filesystem metadata. There is no reused bbhost code, extracted size table
or 250 MB cap. The optional alias schema contains no shipped game IDs or size
data. Offline tests prove counting and assignment behavior; they do not validate
combat, traversal, memory pressure or GPU allocations on either game serial.

Live observation is a separate step under `CONTRIBUTING-LIVE-PROBES.md`, using
the prepared overlay and ordinary control with the same emulator, serial,
AppVer, save/location and graphics settings. Retain these two plans/reports
before that session. Record load outcome and time plus an actual process/GPU
measurement with tool, units and sampling window; do not rename this archive
proxy to VRAM. The offline audit alone supplies no live safety conclusion.
