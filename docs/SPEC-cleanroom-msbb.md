# Spec: a clean-room MSBB (Bloodborne map) reader/writer

Status: **draft 3, 2026-10-12.** The framing and currently identified index references and fields our
tools read or set by name are located; the list is not a proof of completeness. Each claim carries
an evidence label (below). Most are
checked by [`tools/cleanroom/msbb/msbb_probe.py`](../tools/cleanroom/msbb/msbb_probe.py) against
every map in the game; the field names were confirmed by the black-box harness
[`msbb_blackbox.py`](../tools/cleanroom/msbb/msbb_blackbox.py).

## Why this exists

The C# miners and writers link SoulsFormatsNEXT, which is GPL-3.0 (see [LICENSING.md](../LICENSING.md)).
That makes every distributed build of them GPL-bound, while the rest of the project is MIT. We want
an MIT replacement for the part of that library we actually use. MSBB is the largest and riskiest
piece of it: 182 call sites in `tools/`, and the enemizer *writes* it, not just reads it.

The other formats we use (PARAM/PARAMDEF, EMEVD, BND4, DCX, FMG, LUAINFO/LUAGNL) get their own specs.

## Clean-room rules (read before contributing)

1. **This spec is the interface.** An implementer works from this document, the two tools, and
   real game files. They do **not** read SoulsFormats or SoulsFormatsNEXT source, any fork of it,
   or a decompilation of a build of it. Someone who has read it can write or review *spec* text,
   but not implementation code.
2. **Facts come from bytes and behaviour.** A field is described by its offset, type and observed
   behaviour. Field names here are ours, or the JSON keys our own MIT inspectors already print.
3. **Evidence labels:**
   * **MEASURED**: the probe asserts it, and it holds on all 2709 vanilla maps.
   * **MINER**: a column of our own `msbb_miner` output (in `research/bb_inputs.db`) matched this
     offset on 100% of joined rows.
   * **BLACK-BOX**: we wrote marker values into a vanilla map, ran our existing SFN-built
     `BBEnemizerWriter --boss-*-pins` inspector, and read back which named field each marker landed
     in. This observes what a program does; it does not read its source.
   * **RENUMBERED**: in enemizer seed output, where SFN inserted entries, this field's value was
     rewritten to the shifted index. That is behavioural evidence that SFN treats it as an index.
   * **OBSERVED**: true on the corpus, but not asserted.
   * **INFERRED**: plausible reading, not proven.
   * **UNKNOWN**: we have bytes, not a meaning. Preserve them verbatim.
4. **Provenance note.** This draft was written by an AI assistant that did not open SoulsFormats
   source while writing it. Its training data almost certainly includes that source, though. That is
   why every claim was re-derived from files or behaviour and most are tool-checked, and why rule 1
   binds the *implementer* and not the spec author. This is the conventional two-sided clean room.
   Black-box runs print a .NET stack trace when the library rejects input; we used only the fact of
   rejection, never the source lines the trace names.
5. Reading our **own** MIT code to learn which fields we need is fine (see the porting inventory at
   the end).

## 1. Corpus

`CUSA03173/dvdroot_ps4/map/MapStudio/`: 24 top-level maps plus 2685 Chalice Dungeon maps in
`m29_*` subfolders, **2709 files, 4.24 GB decompressed**.

```
python -I tools/cleanroom/msbb/msbb_probe.py <CUSA03173 dir> --all     # ~2 min, exit 0 = all MEASURED claims hold
python -I tools/cleanroom/msbb/msbb_probe.py --dir <folder of .msb.dcx> # check an implementation's output
python -I tools/cleanroom/msbb/msbb_blackbox.py <CUSA03173 dir> <BBEnemizerWriter.exe>   # replay the 37 BLACK-BOX claims
python -I tools/cleanroom/msbb/msbb_blackbox.py --connect-collision tools/bb_fixture_forge/bin/Release/net9.0/SoulsFormats.dll
```

The black-box replay needs the current SFN-built writer, so it stops being runnable once SFN is
gone. That is intended: it pins the old library's behaviour while we still have it.
The synthetic connect-collision control uses the pinned DLL's public API and needs no game dump.
The probe CLI fails when it examines zero matching files; acceptance requires a non-empty population.

Last full run (2026-10-12, after the connect-collision correction): 2709/2709 files,
0 failures, including 178 connect-collision sublist references. That covers ~10.0 M part entries, 1.63 M
models, 0.77 M regions and 0.65 M events. The 24 maps in `generated/complete-enemy-maps/` and every
enemizer seed on the owner's machine also pass, with one known exception (section 7.1).

## 2. Container: DCX "DFLT"

All little-endian *except* this header, which is **big-endian**. MEASURED, all 2709 files:

| offset | bytes | value |
| --- | --- | --- |
| 0x00 | 0x1C | constant `44 43 58 00 00 01 00 00 00 00 00 18 00 00 00 24 00 00 00 44 00 00 00 4C 44 43 53 00` |
| 0x1C | u32 BE | uncompressed size |
| 0x20 | u32 BE | compressed size |
| 0x24 | 0x28 | constant `44 43 50 00 44 46 4C 54 00 00 00 20 09 00 00 00` + 12 zero bytes + `00 01 01 00 44 43 41 00 00 00 00 08` |
| 0x4C | csize | one zlib stream (`78 DA`), nothing after it |

**Writer acceptance: decompressed identity, not compressed identity.** No stock zlib level/memLevel
reproduces the original compressed bytes; FromSoftware used a different deflate implementation.
Re-wrapping with `zlib.compress(level 9)` and the template above is what the probe does. The
SFN-written maps we already ship have the same property, and the game loads them.

## 3. MSB file header (MEASURED)

16 bytes, identical in every file: `4D 53 42 20 01 00 00 00 10 00 00 00 00 00 01 FF`.

## 4. Tables

Starting at 0x10, there is a singly linked chain of exactly four tables, always in this order, each
**version 3** (MEASURED):

| # | name (UTF-16LE, stored in file) | holds |
| --- | --- | --- |
| 0 | `MODEL_PARAM_ST` | models |
| 1 | `EVENT_PARAM_ST` | events |
| 2 | `POINT_PARAM_ST` | regions |
| 3 | `PARTS_PARAM_ST` | parts |

Table header, at table offset `T`:

| offset | type | meaning |
| --- | --- | --- |
| T+0x00 | u32 | version = 3 |
| T+0x04 | u32 | **entry count + 1** |
| T+0x08 | u64 | absolute offset of the table name |
| T+0x10 | u64 × n | absolute offset of each entry |
| T+0x10+8n | u64 | absolute offset of the next table; **0** for the last |

### 4.1 Physical layout: MEASURED, and proven sufficient

For each table, in order:

1. the header and offset array;
2. the table name, NUL-terminated UTF-16LE, **immediately** after the next-table offset;
3. zero padding to an 8-byte boundary;
4. the entries, back to back, in table order (each entry length is a multiple of 8);
5. the next table's header, immediately after the last entry.

The file ends exactly at the end of the last part entry. A table may be empty (54 of the 10,836
tables are). In that case the next table follows the padded name.

**Proof:** `build(split(file)) == file` for all 2709 maps, where `split` cuts each entry out as an
opaque blob and `build` lays them out using only rules 1-5. Every offset *inside* an entry is
relative to the entry's start (section 5), so entries are position-independent. A writer can carry
any entry it does not understand through unchanged.

### 4.2 Entry order: grouped by type (MEASURED)

In models, events and parts, entries are **grouped by type, in ascending type order, with any
type −1 rows at the very end.** This holds in all 2709 vanilla files, and SFN-written seed output
keeps it. Regions have no types; their order is free.

Consequence: a new enemy part goes at the end of the *enemy group*, which is mid-table. Inserting
it shifts the index of every later part, and every reference in section 7.3 has to be rewritten.
Draft 1's "append to the table end and nothing moves" advice was wrong for that reason: the
enemizer does exactly this kind of insertion today, into models (119 seed maps), parts (57),
regions (29) and events (15). We have not tested whether the game *requires* the grouping, so keep it.

## 5. Entry conventions (MEASURED unless noted)

* Every offset stored inside an entry is a **u64 relative to the start of that entry**. An offset of
  0 means "this sub-block is absent".
* Strings are NUL-terminated **UTF-16LE**. Many names and comments are Japanese, so a writer must
  not assume ASCII.
* Each entry is padded with zeros to a multiple of 8 bytes.
* Strings within an entry are packed back to back, with no gaps.
* Bytes that are constant across the whole corpus are **checked by the existing library**: setting
  one to anything else made the SFN reader throw (BLACK-BOX, e.g. part header +0xAC). Write the
  constant.

### 5.1 Placement inside an entry (MEASURED 2026-10-13)

Where each sub-block starts, given where the previous one ends. Measured on the 103-map sample, then
proven on all 2,709 maps: `tools/bb_formats` (`Msbb`) writes every entry from these rules alone and
reproduces every map byte for byte.

* **Model:** name at +0x28, SIB path right after it, entry padded to 8.
* **Event:** name at +0x28; common block at `align8(end of name)`; type block right after the common
  block; entry padded to 8.
* **Region:** name at +0x50; block A at `align4(end of name)`; block B right after A; then
  `align8(end of B)` holds the shape data (or, for a point, the 4-byte trailing block); the trailing
  block follows the shape data directly; entry padded to 8.
* **Part:** comment, name and SIB path back to back from +0xD0; entity block at
  **`max(0x10C, align8(end of strings))`** (0x10C is a floor, and it is not 8-aligned); then the
  type block at `align8(entity + 16)`, **except map pieces, whose type block sits at `entity + 16`
  unaligned**; gparam block and collision extra block each 8-aligned after the previous block; entry
  padded to 8. All gaps are zero.

## 6. Entry layouts

### 6.1 Model (`MODEL_PARAM_ST`)

| offset | type | meaning | label |
| --- | --- | --- | --- |
| +0x00 | u64 | name offset, always 0x28 | MEASURED |
| +0x08 | i32 | model type (below) | MEASURED |
| +0x0C | u32 | index among models of the same type, in table order | MEASURED |
| +0x10 | u64 | SIB path offset | MEASURED |
| +0x18 | u32 | **instance count** (section 7.1) | MEASURED |
| +0x1C | u32 | always 0 | MEASURED |
| +0x20 | u64 | always 0 | MEASURED |
| +0x28 | str | name, e.g. `m000010`, `c5400` | MEASURED |
| … | str | SIB path | MEASURED |

Model types, with name prefixes (counts from the 103-map sample): 0 map piece `m` (32,356) · 1 object
`o` (10,586) · 2 enemy `c` (2,373) · 3 `c2610` only (1) · 4 player `c0000` (9) · 5 collision `h`
(17,317) · 6 navmesh `n` (316) · −1 `l005510` (1, anomalous, pass through).

### 6.2 Event (`EVENT_PARAM_ST`)

| offset | type | meaning | label |
| --- | --- | --- | --- |
| +0x00 | u64 | name offset | OBSERVED (0x28) |
| +0x08 | u32 | **event id** (not an index; preserve it) | MINER, BLACK-BOX `event_id` |
| +0x0C | i32 | event type | MEASURED |
| +0x10 | u32 | index among events of the same type | MEASURED |
| +0x14 | u32 | 0 | OBSERVED |
| +0x18 | u64 | common block offset | MEASURED |
| +0x20 | u64 | type block offset; always common + 0x10 | MEASURED |

Common block, 16 bytes:

| +0x0 | i32 | **part index** (−1 = none) | MEASURED, RENUMBERED |
| --- | --- | --- | --- |
| +0x4 | i32 | **region index** (−1 = none) | MEASURED, RENUMBERED |
| +0x8 | i32 | entity id | MINER |
| +0xC | 4 × u8 | four flag bytes, printed as `unk_e0c..unk_e0f` | BLACK-BOX |

Event types. The type-block size is MEASURED; the reading is INFERRED from the Japanese names:

| type | size | reading | our tools |
| --- | --- | --- | --- |
| 1 | 8 | sound / BGM | |
| 2 | 8 | **SFX** | read, clone, add |
| 4 | 80 | **treasure** | read |
| 5 | 256 | **generator** (spawner) | read, clone, add |
| 6 | 8 | tutorial message | |
| 7 | 24 | object action (levers, chests) | |
| 8 | 16 | resurrection / spawn point | |
| 9 | 16 | map offset | |
| 10 | 16 | navmesh node bank | |
| 11 | 32 | environment light | |
| 13 | 16 | wind | |
| 14 | 80 | patrol route | |
| 15 | 16 | darkness lock | |
| 16 | 144 | platoon (enemy group) | |
| 17 | 16 | multiplayer summon point | |
| −1 | 64/72 | 4 entries, no standard common block | pass through untouched |

**SFX (2)** type block:

| +0x0 | i32 | effect id | BLACK-BOX |
| --- | --- | --- | --- |
| +0x4 | u8 bool | start disabled | BLACK-BOX |
| +0x5 | 3 | zero | OBSERVED |

**Treasure (4)** type block (80 bytes):

| +0x08 | i32 | **part index**: the object holding the treasure | MEASURED, RENUMBERED |
| --- | --- | --- | --- |
| +0x10 | i32 | item lot 1 | MINER |
| +0x14 | i32 | item lot 2 | MINER |
| +0x18 | i32 | item lot 3 | MINER |
| +0x40 | u8 bool | in chest | MINER |
| +0x41 | u8 bool | start disabled | MINER |
| rest | | other i32 slots that vary (−1 / ids at +0x1C..+0x3B), +0x42, +0x44.. | UNKNOWN, preserve |

**Generator (5)** type block (256 bytes):

| +0x00..+0x2F | | spawn settings (counts, intervals, initial spawn count). Our code only **copies and compares** these, so treat the block as opaque bytes | UNKNOWN layout |
| --- | --- | --- | --- |
| +0x30 | 8 × i32 | **spawn region indices** (−1 = empty) | BLACK-BOX, MEASURED range |
| +0x50 | 32 × i32 | **spawn part indices**: enemies (−1 = empty) | BLACK-BOX, MEASURED, RENUMBERED |
| +0xD0 | 48 | | UNKNOWN, preserve |

Vanilla never fills more than 4 region slots or 8 part slots. The full counts come from writing a
distinct index into every slot and reading all 8 and 32 back by name.

Other index-bearing types:

* object action (7) +0x04: part index (MEASURED, RENUMBERED);
* resurrection (8) +0x00: region index (MEASURED, RENUMBERED);
* wind (13) +0x04: region index (MEASURED, RENUMBERED);
* patrol route (14) +0x10: 32 × **i16** region indices (MEASURED, RENUMBERED);
* platoon (16) +0x10: 32 × i32 part indices, enemies (MEASURED range, RENUMBERED; vanilla uses at
  most 12 slots).

### 6.3 Region (`POINT_PARAM_ST`)

Bloodborne regions have **no subtypes** (+0x08 is always 0). They differ only by shape.

| offset | type | meaning | label |
| --- | --- | --- | --- |
| +0x00 | u64 | name offset (0x50) | OBSERVED |
| +0x08 | u32 | 0 | MEASURED |
| +0x0C | u32 | **this entry's index in the table** | MEASURED, RENUMBERED |
| +0x10 | u32 | shape: 0 point · 1 circle · 2 sphere · 3 cylinder · 5 box | MEASURED, MINER |
| +0x14 | f32×3 | position | MINER |
| +0x20 | f32×3 | rotation | BLACK-BOX (printed beside position) |
| +0x2C | 4 | | UNKNOWN |
| +0x30 | u64 | block A offset (4 bytes) | MEASURED |
| +0x38 | u64 | block B offset (4 bytes, padded to 4 or 8) | OBSERVED |
| +0x40 | u64 | shape data offset, **0 for a point** | MEASURED |
| +0x48 | u64 | trailing block offset; its first i32 is the entity id | MINER |

Shape data, all f32 (sizes MEASURED; field order BLACK-BOX): sphere: radius · cylinder: radius,
height · box: width, depth, height. Circle: one f32, presumably radius (INFERRED; only 8 circles
exist in the sample and none in the black-box map).

### 6.4 Part (`PARTS_PARAM_ST`)

Header:

| offset | type | meaning | label |
| --- | --- | --- | --- |
| +0x00 | u64 | comment offset, always 0xD0. Printed as `description`; often empty or Japanese | MEASURED |
| +0x08 | u64 | **name** offset, e.g. `c5400_0000` | MEASURED, MINER |
| +0x10 | i32 | instance id. **Not** an index: unchanged when parts and regions move | BLACK-BOX, RENUMBERED-negative |
| +0x14 | i32 | part type (below) | MEASURED |
| +0x18 | i32 | index among parts of the same type | MEASURED |
| +0x1C | i32 | **model index** | MEASURED, RENUMBERED |
| +0x20 | u64 | SIB path offset | MEASURED |
| +0x28 | f32×3 | position | MINER |
| +0x34 | f32×3 | rotation, degrees | BLACK-BOX |
| +0x40 | f32×3 | scale | BLACK-BOX |
| +0x4C | 8 × u32 | draw groups (bitfield) | BLACK-BOX |
| +0x6C | 8 × u32 | display groups | BLACK-BOX |
| +0x8C | 8 × u32 | backread groups | BLACK-BOX |
| +0xAC | u32 | 0, checked by the library | MEASURED, BLACK-BOX |
| +0xB0 | u64 | entity block offset | MEASURED |
| +0xB8 | u64 | type block offset (0 = none) | MEASURED |
| +0xC0 | u64 | gparam block offset, 32 bytes (0 = none) | MEASURED, BLACK-BOX |
| +0xC8 | u64 | collision-only extra block, 80 bytes (0 = none) | OBSERVED |
| +0xD0 | str | comment, then name, then SIB path | MEASURED |

Entity block (16 bytes, then zero padding to 8):

| +0x0 | i32 | entity id | MINER, BLACK-BOX |
| --- | --- | --- | --- |
| +0x4..+0x7 | 4 × u8 | printed as `unk_e04..unk_e07` | BLACK-BOX |
| +0x8..+0xB | | constant in vanilla | OBSERVED |
| +0xC | u8 | printed as `lantern_id`; constant 0 in vanilla, position INFERRED from order | INFERRED |
| +0xD | u8 | LOD param id | BLACK-BOX |
| +0xE | u8 | printed as `unk_e0e` | BLACK-BOX |
| +0xF | u8 | printed as `unk_e0f`; constant in vanilla | INFERRED |

Gparam block (32 bytes): +0x0 light set id · +0x4 fog param id · +0x8 light scattering id (0 in
vanilla, INFERRED) · +0xC env map id · rest 0. BLACK-BOX, except where marked.

Part types, with model type and type-block size:

| type | reading | type block | model type | count (sample) |
| --- | --- | --- | --- | --- |
| 0 | map piece | 8 | 0 | 143,674 |
| 1 | object | 32 | 1 | 137,436 |
| 2 | enemy | 64 | 2 (4 for the player model) | 19,098 |
| 4 | player | 16 | 2/4 | 218 |
| 5 | collision | 24, +80 extra | 5 | 77,972 |
| 8 | navmesh | 8 | 6 | 149 |
| 9 | dummy object | 32 | 0/1/2/5 | 1,297 |
| 10 | dummy enemy | 64 | mostly 2 | 1,584 |
| 11 | connect collision | 16 | 5 | 178 |
| −1 | anomalous: no model, no type block | – | – | 30 |

**Enemy and dummy-enemy type block** (64 bytes). Every field is located:

| offset | type | meaning | label |
| --- | --- | --- | --- |
| +0x00 | 8 | 0 | MEASURED-on-sample |
| +0x08 | i32 | think param id | MINER, BLACK-BOX |
| +0x0C | i32 | NPC param id | MINER, BLACK-BOX |
| +0x10 | i32 | talk id | MINER, BLACK-BOX |
| +0x14 | i32 | chara-init id | MINER, BLACK-BOX |
| +0x18 | i32 | printed as `unk_t18`: −1, 0, or an animation-like id | BLACK-BOX |
| +0x1C | i32 | **collision part index** | MEASURED, RENUMBERED |
| +0x20 | i16 | small enum (−1 in 95%). **Not** a region index | RENUMBERED-negative |
| +0x22 | 6 | 0 | OBSERVED |
| +0x28 | 8 × i16 | **movement region indices** | MEASURED range, RENUMBERED |
| +0x38 | i32 | initial animation id | BLACK-BOX |
| +0x3C | i32 | damage animation id | BLACK-BOX |

**Object and dummy-object type block** (32 bytes):

| offset | type | meaning | label |
| --- | --- | --- | --- |
| +0x08 | i32 | **collision part index** | MEASURED, RENUMBERED |
| +0x0C | u8 | break term | BLACK-BOX |
| +0x0D..+0x0F | 3 × u8 | net sync type, collision filter, "set main obj structure" flag; constant in vanilla, order INFERRED | INFERRED |
| +0x10 | 4 × i16 | animation ids | BLACK-BOX |
| +0x18 | 4 × i16 | model SFX param relative ids | INFERRED (follows by order) |

**Connect-collision (11) type block** (16 bytes): +0x00 is an **i32 index into the
type-5 collision sublist**, with −1 meaning no target. It is not an index into the full parts
table. BLACK-BOX synthetic control (2026-10-12, pinned SFN DLL): two collisions `collision_a`,
`collision_b`, preceded by a non-collision map piece, and one connection to `collision_b`
serialize 1 (full-table position 2); inserting a collision at the
start serializes 2 and readback still names `collision_b`. Restoring the stale value 1 redirects
readback to `collision_a`. Reproduce with the `--connect-collision` command above.
Tested DLL SHA-256: `7ada218b1280abfadd22818706cc18bfd43cb2cc147c411db89e31a6d241e319`.
Type +0x04 is not the collision reference; its meaning remains unknown. Preserve it.

## 7. Things a writer must get right

### 7.1 Derived fields: recompute on write (MEASURED)

* table entry count + 1, every offset in the table headers, and the next-table chain;
* model +0x0C, event +0x10, part +0x18: **per-type running index**, in table order;
* region +0x0C: the region's **table index**;
* model +0x18: **instance count**, the number of parts whose +0x1C points at that model.

⚠ **Known SFN divergence.** SFN counts model instances **by model name**, not by index. When the
enemizer added an enemy model named `c2610` next to the existing type-3 model also named `c2610`
(seeds `0faf09e0…` and `5ea90cd6…`, map `m36_00_00_00`), both got the shared count, and the
unreferenced type-3 one was written with 1 instead of 0. Vanilla never has duplicate model names, so
the two rules agree there. **Count by index.** The parity gate (section 8.3) must allow this one
difference. Separately, adding a second model with an existing name is worth avoiding in the enemizer.

### 7.2 Names are not keys

Part names are **not unique** within a file in 36 of the 103 sampled maps. All on-disk references
are indices. An API that resolves references by name, as our current tools do, must make a
duplicate an explicit error rather than silently taking the first match.

**Labels (MEASURED 2026-10-13, against our committed miner output).** Our data (the miner TSVs
and the plans and research keyed on them) does not use raw names. It uses *labels* that the old
library assigned in memory:

* **parts and regions:** across the whole table, the first entry with a name keeps it; the k-th entry
  with the same name becomes `name {k}`; a blank name becomes ` {k}` starting at k = 1;
* **events and models:** raw names, no labels.

Labels are never written: all 143 maps our pipeline wrote carry raw names. This rule reproduces every
row of the committed `msb_enemies`, `msb_regions` and `msb_treasures` TSVs over all 2,709 maps. The
alternatives each fail: per-type part labels miss 2 enemies, and event labels miss 771 treasure rows.
`Msbb.PartLabels()` / `RegionLabels()` implement it.

### 7.3 Index references: every one must be renumbered when tables change

The currently identified integrity list. "Range" = MEASURED in range on all 2709 maps; "type" = the target
part's type is also checked; "renum" = SFN rewrote it on insertion (RENUMBERED).

| from | field | points to | evidence |
| --- | --- | --- | --- |
| part | header +0x1C (i32) | model | range, renum (390k) |
| every event | common +0x0 (i32) | part | range, renum |
| every event | common +0x4 (i32) | region | range, renum |
| treasure (4) | +0x08 (i32) | part: object / dummy object / dummy enemy | type, renum |
| generator (5) | +0x30, 8 × i32 | region | range, black-box |
| generator (5) | +0x50, 32 × i32 | part: enemy / dummy enemy | type, renum, black-box |
| object action (7) | +0x04 (i32) | part: object / dummy object | type, renum |
| resurrection (8) | +0x00 (i32) | region | range, renum |
| wind (13) | +0x04 (i32) | region | range, renum |
| patrol route (14) | +0x10, 32 × **i16** | region | range, renum |
| platoon (16) | +0x10, 32 × i32 | part: enemy / dummy enemy | type, renum |
| object, dummy object | type +0x08 (i32) | part: collision (or map piece / dummy object) | type, renum |
| enemy, dummy enemy | type +0x1C (i32) | part: collision / dummy object | type, renum |
| enemy, dummy enemy | type +0x28, 8 × **i16** | region | range, renum |
| connect collision (11) | type +0x00 (i32) | type-5 collision **sublist** | range (178), synthetic black-box insertion/readback |

Maintain a separate old-to-new mapping for the collision sublist when collision entries move.
The probe checks −1 or `0 <= value < collision_count`. It cannot detect a valid index naming
the wrong collision: the stale 1 above passes the range check. Edited-output acceptance must
also compare reference target identity against the intended edit and pass writer parity controls.

**Settled as NOT indices** (the value stayed put while the entry it would have named moved): part
header +0x10, enemy type +0x20.

**Still open.** These have no evidence either way, because no index they could name ever moved in
our seeds:

* sound (1) +0x00, navmesh node bank (10) +0x00, patrol route (14) +0x00: always in region range,
  but small values dominate.

To close one, run a seed that inserts a region or part *below* the values these fields hold, then
check whether SFN rewrote them. Until then, treat them as indices **only** if the port's output must
match SFN, and say so in the code.

### 7.4 Anomalous entries

There are 30 parts of type −1, 4 events of type −1 and 1 model of type −1 in the sample. They don't
follow the per-type rules and sit last in their tables. Keep them in place, and never renumber them.

## 8. Acceptance tests for an implementation

1. **Round trip:** for all 2709 maps, `write(read(f))` decompresses to bytes identical to `f`'s
   decompressed body, with a DCX header matching section 2.
2. **Probe clean:** the probe in `--dir` mode reports zero failures on everything the implementation
   writes, including after edits, and examines at least one matching file. Range/type checks
   alone do not establish reference identity; explicitly assert the intended target after insertion,
   including connect-collision sublist insertion and a stale-but-in-range negative control.
3. **Parity with today:** regenerate the enemizer seeds with the ported writer, with the same inputs.
   The output must be byte-identical (decompressed) to the SFN build's output, except for the model
   instance count described in 7.1. That is the regression gate that lets the SFN dependency go.
4. **Runtime:** one owner boot of a ported-enemizer seed. Static checks cannot prove the game accepts
   the file; this has been true of every format change in this repo.

## 9. What is left

None of it blocks a port that copies through what it does not understand:

* the generator settings block +0x00..+0x2F (our code compares it whole);
* the treasure slots beyond item lots 1-3;
* the collision extra block (80 bytes) and region blocks A/B;
* the open index questions in 7.3.

## Appendix A: how each method works

* **MINER join.** `research/bb_inputs.db` holds our miner's TSVs (enemies 667,909 rows, regions
  180,564, treasures 146,152). Join each row to its raw entry by name plus entity id (event id for
  treasures), then test every aligned offset of every sub-block for equality. Columns resolved at
  100% on 8,723 enemy, 2,035 treasure and 4,281 region rows across 42 maps.
* **BLACK-BOX.** Write unique marker values into the bytes that vary across the corpus. Constant
  bytes are left alone, because the library checks them. Run `BBEnemizerWriter --boss-object-pins`,
  `--boss-actor-pins`, `--boss-sfx-pins` or `--boss-region-pins` on the marked map, and decode which
  JSON field each marker comes back in. `msbb_blackbox.py` replays every result in this spec.
* **RENUMBERED.** Match each vanilla entry to its seed-output entry by name, type, entity id and
  position. Wherever SFN inserted entries, compare every i32/i16 slot: a slot whose value moved
  exactly as the inserted index shifted is an index. Run over every seed in
  `%LOCALAPPDATA%\BloodborneArchipelago\seeds`.

## Appendix B: porting inventory

From `git grep` over `tools/*.cs` on `main` at a6fffb1. These counts size the port; they say
nothing about the format.

| collection | call sites |
| --- | --- |
| map read entry point | 39 |
| enemy / dummy enemy parts | 23 + 7 + 3 (+6 `.Parts.Enemies`, +5 `.Parts.DummyEnemies`) |
| object parts | 4 (+13 `.Parts.Objects`) |
| generic part access | 15 + 15 `.Parts.GetEntries` |
| regions | 4 (+26 `.Regions.Regions`) |
| generator events | 6 (+11 `.Events.Generators`), spawn region/part lists 1+1 |
| SFX events | 4 (+15 `.Events.SFX`) |
| treasure events | 1 (+1 `.Events.Treasures`) |
| enemy / object models | 3 + 2 (+8 `.Models.Enemies`, +15 `.Models.Objects`) |
| events added | 14 `.Events.Add` |

Most of `bb_enemizer_writer` **clones** a donor entry and then sets a handful of fields (name,
entity id, position/rotation, groups copied from an anchor, NPC/think/talk/chara-init, the
animation ids). A port can be "clone the blob, patch these offsets, then renumber", with the field
table above as the patch list.
