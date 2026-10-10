# Bloodborne enemizer

The deterministic planner consumes the physical-provenance enemy inventory
mined from Bloodborne's MSBB files and writes a swap manifest. Separate writers
produce map and AI overlays from the player's files. The launcher installs both
through its verified seed cache. The planner itself does not modify game files.

This follows the architecture proven by `4laric/nightreign-enemy-rando`:

1. inventory extraction;
2. roster and compatibility metadata;
3. protected-slot classification;
4. deterministic target planning;
5. rejection and spoiler output;
6. game-specific binary writing.

## Current safety policy

The bootstrap policy excludes dummy/script-spawn Parts, talk-bound characters,
CharaInit-bound NPCs and hunters, non-character models, and incomplete
NPC/Think pairs. Alternate map-state copies are one logical placement: if one
copy is protected, all copies are protected; if randomized, all copies receive
the same target.

`tools/build_enemizer_catalog.py` adds param- and event-derived evidence. Only
hostile team-23/npcType-0 archetypes with valid collider dimensions enter the
roster. Collider radius and height determine asymmetric size classes; HP,
currency, respawn, and collider signals form conservative common/elite/boss
tiers. A slot is protected when its entity ID occurs in its area's EMEVD. Areas
whose fixed-map EMEVD was not extracted fail closed: every slot stays vanilla.

One protection is also a progression contract: Cathedral Ward Snatcher
`m24_00_00_00:c2020_0000` remains vanilla for the opt-in Hypogean Gaol route.
Its alternate-state copy shares the same logical slot. Do not relax that row
without simultaneously removing early abduction from world logic; a merely
possible randomized Snatcher is not logical access.

### EMEVD usage census

The phrase "entity ID referenced by area EMEVD" describes the current lexical
test, not a proven game-semantic category. `tools/build_emevd_entity_usage.py`
reproduces that test for all 2,399 protected physical slots and commits a
policy-neutral derived table at `research/enemizer/emevd_entity_usage.tsv`.
It separates direct operations, event-initializer arguments, resolved callee
parameter uses, comments, and collisions with item-lot and acquisition-flag
namespaces. The companion summary records that no protection policy changed.
It reads `research/bb_inputs.db` by default, so regenerating the census needs no
game dump; `--inventory` plus `--events` remains available for dump comparison.

The census finds actual character-operation use for 2,332 slots. The remaining
67 have only resolved non-character operation families and need review; this
is not evidence that they are safe. Although 308 protected physical slots share
a number with an ItemLotParam row, only two occurrences are `AwardItemLot`
operands, and only 10 of those collisions lack a separate character operation.
This disproves the stronger "all numeric collisions are item-lot uses" premise
without converting the opposite heuristic into policy. Any relaxation remains
blocked on an in-game map-load and playtest pass. `docs/ENEMIZER-COVERAGE.md`
sharpens this decomposition, proposes the character-operation predicate, and
measures the coverage delta it would earn (308 → 327 swaps, +19, all
non-boss). That wider mode is available behind the off-by-default
`build_enemizer_catalog.py --relax-non-character-emevd` flag; the conservative
default swap set is unchanged. The full protection audit, including the
common-event correction that reduced the earlier +28 claim, is in
`docs/ENEMIZER-PROTECTION-AUDIT.md`.

Target selection follows the Nightreign engine's two-stage model. It chooses a
character model family uniformly, preventing enemies with many authored
NpcParam variants from dominating the pool, then chooses that family's variant
whose native Bloodborne scaling SpEffect is closest to the destination's. The
source model family is excluded, so every planned swap is visually meaningful.

Without catalog tags, candidate slots carry `size compatibility unknown`.
The shipped catalog supplies collider-derived size and inferred tiers. These
constraints and the binary verification do not prove live combat or traversal.

## No Winter Lanterns

Archipelago enemy randomization offers an optional **No Winter Lanterns** checkbox
(default off). It excludes the entire Winter Lantern model family from replacements
and replaces all nine normal placements in Nightmare of Mensis, Nightmare Frontier,
and Fishing Hamlet. The normal conservative or expanded policy remains in effect
for other enemies. A separate scripted Mensis actor remains protected.

The reviewed encounter builder also disables the invisible frenzy helpers and removes
Lantern-specific AI switches at these placements. The planner option alone is not a
complete playable overlay: this requires the Archipelago encounter-building path,
and is not currently offered in standalone mode. Changing the checkbox invalidates
the prepared layout; Randomize or Launch rebuilds it with the new choice.

Deterministic planning, event composition, and native event compilation are checked;
live combat validation is still needed.

## Generate a manifest

For nonrestrictive per-area model and local archive-byte diagnostics, and a
separate deterministic audit maximizing compatible replacement-family variety,
see [Model-loading diagnostics](ENEMIZER-MODEL-COST.md). Archive bytes are a
file-size proxy, not VRAM or a load cap; ordinary seeds are unchanged.

```powershell
python -m tools.bb_enemizer.cli --seed 12345 --output work/enemizer/12345.json
```

Optional JSON inputs:

- `--tags`: keyed by archetype key (`model:npc:think:chara_init`), with
  `size_class`, `tier`, `locomotion`, `target`, and `notes` fields.
- `--slot-policy`: keyed by physical (`map:part`) or logical slot, with
  `randomize`, `reason`, compatibility fields, and per-slot `bans`.
- `--release-file`: a `bb-enemizer-release-v1` record from
  `build_enemizer_catalog.py --release-contracts` /
  `--release-script-spawns` / `--release-chara-bound` (repeatable; tranches
  compose by union). The launcher adds `release_wakeup.json` automatically
  with expanded options, and in the reviewed boss pool also
  `release_scripted.json`; their source-pinned fallbacks are not separate
  user options. Replaces one blanket exclusion each with reviewed
  compatibility handling; see `docs/ENEMIZER-EXPANSION.md` for the
  implemented-vs-validated ledger. Default: conservative policy.

## MSBB writer

The writer consumes `bb-enemizer-plan-v2` and changes only the destination
Part's archetype tuple:

- `ModelName`
- `NPCParamID`
- `ThinkParamID`
- `CharaInitID`

It must preserve the destination's name, entity ID, transform, collision,
patrol regions, talk ID, event references, draw/display groups, and map-state
identity. It must register missing character models in the MSBB model table,
round-trips every modified file through SoulsFormatsNEXT, validates that no
protected Part field changed in memory, and reopens every output to verify the
new tuple. It refuses an in-place output root, source-data drift, missing Parts,
the wrong manifest format, or a command without an explicit `--apply` token.
The manifest retains a separate expected source tuple for every physical
alternate-state copy, even though those copies share one randomized target.
The writer preflights all maps and source tuples before creating any output.

```powershell
dotnet run --project tools/bb_enemizer_writer -c Release `
  -p:SoulsFormatsNextRoot=C:\path\to\SoulsFormatsNEXT -- `
  work/enemizer/12345.json C:\path\to\map\MapStudio work/enemizer/12345-map --apply
```

The output is still experimental until the roster annotations and in-game
playtest gates are complete.

## AI transplantation

The map writer alone is insufficient. Bloodborne's `NpcThinkParam` rows name
`logicId`, `battleGoalID`, and optional caution/find/interest goals; these are
not necessarily equal to the Think row's own ID. Most enemy-specific Lua lives
in `script/mXX_XX_00_00.luabnd.dcx`, outside `aicommon.luabnd.dcx`.

`BBEnemizerWriter --ai` reads the actual parameters and copies missing compiled
Lua chunks into each destination binder. It imports donor-context helper
scripts and registered subgoals referenced by the chunks, and merges the
associated `LUAINFO` and `LUAGNL` registrations. It inspects Lua 5.0 bytecode
without executing or rewriting it. Logic and battle goals sharing a numeric
ID remain separate. Alternate MSB world states share one canonical AI binder.

The importer preserves existing script bytes and metadata entries, assigns
noncolliding binder IDs, rejects ambiguous donor versions and ambiguous selected
Think rows, and reopens every output to verify bytes and registrations. All
destinations pass dependency preflight before output begins. Dynamic script
dependencies and runtime behavior still require playtesting.

Imported chunks continue the destination's authored script ID range (at least
1000 and below metadata at 1000000), preserving existing IDs and order. Original
CUSA03173 01.09 common/map AI archives use this range; the earlier importer
incorrectly allocated from zero, the range observed in `eventcommon` rather
than the AI binders. Cache version 3 forces regeneration. The runtime effect
on the reported attack-range freeze remains to be verified in game.

The dependency walk also visits retained goal/helper chunks and repairs missing
registrations without duplicating their bytes. A map subgoal registration alone
does not satisfy its required script. The walk is bounded by original archive
and filename, including cycles. Same-filename helper version conflicts are
refused; differently named chunks sharing a global are not assumed equivalent
or incompatible from that name alone. Dynamic dependencies remain unresolved.

For repeatable offline seed batches, run `python -m tools.audit_enemizer_seeds`
with `--dotnet`, `--writer`, `--inventory`, `--gameparam`, `--paramdef`, `--scripts`
and a new `--output` directory. `--count` defaults to 25. Use original game
inputs; each seed gets a plan, verified AI output, provenance receipt and writer
log. `summary.json` records failures and distinct map/Think pairs. Outputs are
never activated, and successful archive checks do not establish combat behavior.

```powershell
dotnet BBEnemizerWriter.dll --ai plan.json gameparam.parambnd.dcx `
  paramdef.paramdefbnd.dcx effective-script-input output-script --apply
```

`effective-script-input` must contain the original common and map binders with
update files taking precedence over base files. The launcher stages this view
automatically, hashes its inputs into the cache identity, and requires one AI
binder for every randomized map. It never reads previously randomized scripts
as donors. The writer emits a sibling `output-script.json` provenance report.
The launcher retains the placement plan beside the seed manifest and the AI
report in its metadata, including when the cache is reused. The activated
ownership record includes the plan hash and AI report.
For inspection without writing binders, use `--audit-ai` with the same five
paths, using a report filename as the last path and omitting `--apply`.

The discovery evidence, limitations, and live acceptance protocol are in
[ENEMIZER-AI.md](ENEMIZER-AI.md).

## Scaling

Elden Ring Archipelago's useful contribution is the policy shape—normalize the
source's native strength, then apply the destination/progression tier—not its
numeric SpEffect IDs. The catalog now derives Bloodborne's native HP ladder
from persistent category-0 `SpEffectParam` rows in the 7000 block. Planning
uses it to select the closest authored NpcParam variant of the chosen enemy
family. This avoids regulation edits for the conservative first release while
preserving area strength substantially better than a raw NPCParam swap.

The experimental `--normalize-scaling` planner and `BBEnemizerWriter --scaled`
mode can clone NpcParam rows and synthesize source-to-destination SpEffects in
the already-built seed gameparam. They remain separate from the default
placement path so the mechanism can be tested and disabled independently.

## Offline release gate

`python tools/audit_enemizer.py --seeds 25` regenerates plans across many seeds,
repeats each plan with reversed inventory order to prove determinism, rejects
same-model or unapproved targets, reports large-enemy concentration per map,
and verifies every approved model has a character binder and either its own
animation binder or Bloodborne's explicit `cXXX1 -> cXXX0` shared binder.

The MSBB writer also retains a complete pre-edit state for every enemy Part.
After serialization it reopens each map and proves the Part set, every protected
field, every unchanged archetype tuple, every requested target tuple, and every
original model entry survived the persisted round trip.

`tools/build_enemizer_first_boot.ps1` is the fail-closed packaging entrypoint.
It regenerates the catalogs, runs the 25-seed release gate, creates one
manifest, runs the guarded map and AI writers, and emits a package-shaped
`dvdroot_ps4/map/MapStudio` and `dvdroot_ps4/script` tree plus its reports.
Supply `-ScriptRoot`, `-Gameparam`, and `-Paramdef` as well as the map and
SoulsFormats paths. Its input catalogs still require the extraction layout
documented above. Any failed stage prevents a successful package result.
The standalone audit enables the same AI gate with `--ai-writer`,
`--ai-gameparam`, `--ai-paramdef`, and `--ai-scripts`; without those inputs its
report explicitly records `ai_checked: false`.

## Reporting a bad enemy

Every launcher build keeps the exact plan the writer consumed in the seed
cache, beside the seed manifest and outside the overlay file set
(`bb-enemizer-plan.json`, hash-recorded in the manifest's `enemizer.plan`
record and verified with the rest of the build). Each planned swap carries
its destination coordinates and entity id, the size/tier/locomotion tags of
both archetypes, and the NpcParam facts from
`research/enemizer/archetype_facts.json` (designer row name, Blood Echo
reward, HP; regenerated by `tools/build_enemizer_facts.py` from the bundle).
A bad transplant is therefore nameable after the fact without the game dump,
which bb-archipelago#321 showed was the missing piece.

The player-facing surface is **Report a Bad Enemy** in the launcher's
recovery actions, or the same thing from a checkout:

```powershell
python -m bb_launcher enemy-report --settings launcher-settings.json `
  --area m24_01 --echoes 4700 --note "something keeps dying by the lamp"
```

Both write one Markdown file under the launcher state root
(`enemy-reports/`), copy it to the clipboard, and open it. The report names
the seed, slot, cache key, plan hash, enemy seed, options, and any stress
profile, then lists every swap in the chosen area in plain words. When the
player saw an echo reward, the enemies whose reward is nearest come first,
which is the fastest way to catch an enemy dying on spawn. An area with no
swaps says so, so a vanilla misbehaviour is not blamed on the enemizer.

Reports also include the retained AI receipt: required goal IDs for each
replacement ThinkParam, imported script donors/hashes, and output archive
hashes compared with the cache manifest. Older receipts explicitly say when
per-ThinkParam data was not recorded. Normalization details distinguish a
planner-only request from written scaling files and retain the runtime
validation boundary. The active ownership record supplies the AP seed/slot,
so choosing another request in settings cannot misidentify a running build.

## Stress profiles

Ordinary seeds sample the compatibility rules; a stress profile drives them
to a chosen limit in one map so a single playtest session can falsify an
assumption instead of waiting for it to surface. A profile is an enemy seed
of the form `stress:<kind>[=<argument>][:<map prefix>]`, typed into the
launcher's Enemy seed field (on Play, under Enemies) or passed to the
planner's `--seed`:

| Seed | What every swap in the focus does |
| --- | --- |
| `stress:size-up:m24_01` | takes the largest size step up the rule allows (`+1` today) |
| `stress:size-down:m24_01` | takes the largest size step down the rule allows |
| `stress:locomotion:m24_01` | changes locomotion class wherever a candidate exists |
| `stress:tier-up:m24_01` | takes the highest-tier candidate; implies tier mixing |
| `stress:echoes:m24_01` | takes the candidate with the largest Blood Echo reward (#321's shape) |
| `stress:family=c4060:m24_01` | takes the named model family wherever it is compatible |

The map prefix keeps every other map vanilla so the tester knows where to
look; omit it to stress the whole game. The profile only reorders which
compatible candidate wins: the protection policy, the size and tier gates,
and the writer's invariants are untouched, and a family that is never
compatible in the focus simply matches nothing (the plan's `stress.matched`
count says so). Profiles are deterministic like any seed, so a report made
from one names the same swap on every machine. Seeds without the `stress:`
prefix are planned exactly as before; the 308-swap pin is unchanged.

## Scaling

Enemy scaling — transplant normalization and later depth scaling — is designed
in `docs/ENEMIZER-SCALING.md` (static overlay scaling built on the NG+
`GameClearSpEffectID` area ladder). The optional planner emits clone descriptions;
`BBEnemizerWriter --scaled` builds the combined parameter, map, and AI overlay.
It remains outside the default launcher path pending the construction canary.
The map-only writer rejects enabled scaling rather than silently ignoring it.
