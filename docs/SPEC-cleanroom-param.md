# Spec: a clean-room PARAM / PARAMDEF reader/writer (Bloodborne)

Status: **draft 1, 2026-10-12. Complete for reading. Complete for writing, apart from a trailing
pad that the game evidently does not need.** Every claim carries an evidence label and is checked by
[`tools/cleanroom/param/param_probe.py`](../tools/cleanroom/param/param_probe.py) against every PARAM
and PARAMDEF in the game plus the patch layer.

Companion to [SPEC-cleanroom-msbb.md](SPEC-cleanroom-msbb.md). Its clean-room rules, evidence
labels and provenance note apply here unchanged. In short: the implementer never reads
SoulsFormats/SoulsFormatsNEXT source, facts come from bytes and behaviour, and names here are ours
or the game's own.

## Why

`PARAM` (173 call sites) and `PARAMDEF` (54) are the second-largest use of SoulsFormatsNEXT in
`tools/`. Our code reads 14 param types (ItemLot, EquipParamGoods, NpcParam, EquipParamProtector,
ShopLineup, CharaInit, EquipParamWeapon, SpEffect, Behavior, ObjAct, NpcThink, and others). It
applies paramdefs, reads and writes cells by field name, adds rows (`ScalingTransplant`,
`bb_fixture_forge`), and writes params back. Only `bb_fixture_forge` writes a paramdef, to build
synthetic test fixtures.

## 1. Corpus and tools

| source | files |
| --- | --- |
| `dvdroot_ps4/param/gameparam/gameparam.parambnd.dcx` (base game) | 65 PARAM |
| `research/bb_inputs.db` → `parambnd/gameparam.parambnd.dcx` (patch layer) | 65 PARAM |
| `dvdroot_ps4/param/drawparam/default_drawparam.parambnd.dcx` | 1 PARAM |
| `dvdroot_ps4/paramdef/paramdef.paramdefbnd.dcx`, and the bundle's patch-layer copy | 63 + 63 PARAMDEF |
| `research/bb_inputs.db` → `params/{ItemLotParam,NpcParam,EquipParamGoods,SpEffectParam}.csv` | cell-level ground truth (base game) |

The `*.gparam` files in `drawparam/` are a different format and out of scope.

```
python -I tools/cleanroom/param/param_probe.py <CUSA03173 dir> --patch <patch gameparam.parambnd.dcx> \
    --patch-defs <patch paramdef.paramdefbnd.dcx> --csv-dir <dir holding the four CSVs>
python -I tools/cleanroom/param/param_probe.py --bundle <a written .parambnd.dcx> --defs <paramdef bundle>
```

Last run, 2026-10-12: 0 failures over 131 PARAMs and 126 PARAMDEFs. Every cell of the four CSV'd
params was compared: **3,627,412 cells, 1,032,408 of them bitfields, all equal.** The bundles are BND4 inside DCX; the
probe carries a minimal BND4 reader, and BND4 gets its own spec.

Synthetic fixtures explicitly select PARAM's 64-bit row layout (`Format2D = 0x04`,
`Format2E = 0x07`) and PARAMDEF format 201 (`0xD0` field descriptors). Constructor
defaults are not the Bloodborne profile: the pinned SFN build otherwise emits a
32-bit PARAM and format-104 PARAMDEF with `0xB0` descriptors. This was established
by public API reflection and generated-byte inspection, without reading SFN source.
Their new binders likewise select `Extended = 0` and version `07D7R6`. Fresh fixtures
and suppression/toast output passed the PARAM, BND4 and FMG probes on 2026-10-12;
the forge also asserts the emitted header profiles before reporting success.

## 2. PARAM file

Little-endian. Four regions, in this order: header, row table, row data, names.

### 2.1 Header (0x40 bytes)

| offset | type | meaning | label |
| --- | --- | --- | --- |
| 0x00 | u32 | offset of the names region = end of the row data | MEASURED |
| 0x04 | u16 | 0 | MEASURED |
| 0x06 | u16 | 0, 1 or 2. Meaning unknown; preserve | UNKNOWN |
| 0x08 | u16 | **paramdef data version**; equals the matching paramdef's +0x06 | MEASURED |
| 0x0A | u16 | row count | MEASURED |
| 0x0C | 32 B | param type, ASCII, zero-padded, e.g. `ITEMLOT_PARAM_ST` | MEASURED |
| 0x2C | u8 | 0 (byte order: little-endian) | MEASURED |
| 0x2D | u8 | 0x04 | MEASURED |
| 0x2E | u8 | 0x07 or 0x06. **Bit 0 = names are UTF-16LE**; clear = Shift-JIS | MEASURED |
| 0x2F | u8 | 0 | MEASURED |
| 0x30 | u64 | row data offset = 0x40 + 24 × row count | MEASURED |
| 0x38 | u64 | 0 | MEASURED |

The five params with flag 0x06 (`default_AIStandardInfoBank`, `default_EnemyBehaviorBank`,
`MenuColorTableParam`, `QwcChange`, `QwcJudge`) store names as single-byte-terminated Shift-JIS.
Read as UTF-16, they look like garbage between names. They are not.

### 2.2 Row table (24 bytes per row, starting at 0x40)

| +0x00 | i32 | row id |
| --- | --- | --- |
| +0x04 | u32 | 0 |
| +0x08 | u64 | offset of the row's data |
| +0x10 | u64 | offset of the row's name, **or 0 = no name** |

### 2.3 Row data and names (MEASURED)

* Row data is contiguous in row-table order, with one constant stride. The stride equals the
  paramdef's computed row size (section 4).
* Names are contiguous in row order, starting at header 0x00, NUL-terminated in the encoding the
  flag selects. Rows with name offset 0 contribute nothing. No name is shared between rows.
* After the last name come **0 to 12 zero bytes**. They don't follow any alignment we can find
  (4, 8 and 16 were all tested). Treat them as UNKNOWN.

**Proof of sufficiency:** rebuilding each of the 131 files from its parsed pieces, using only the
rules above, reproduces the file byte for byte up to that trailing pad.

## 3. PARAMDEF file

### 3.1 Header (0x38 bytes)

| offset | type | meaning | label |
| --- | --- | --- | --- |
| 0x00 | u32 | file size | MEASURED |
| 0x04 | u16 | 0xFF | MEASURED |
| 0x06 | u16 | **data version** (the PARAM's 0x08 must equal it) | MEASURED |
| 0x08 | u16 | field count | MEASURED |
| 0x0A | u16 | field descriptor size, 0xD0 | MEASURED |
| 0x0C | 32 B | param type; this is how a PARAM finds its def | MEASURED |
| 0x2C | u8 | 0 | MEASURED |
| 0x2D | u8 | **1 = display names and descriptions are UTF-16LE, 0 = Shift-JIS** (102 / 24 files) | MEASURED |
| 0x2E | u8 | 0xC9 | MEASURED |
| 0x2F | u8 | 0 | MEASURED |
| 0x30 | u64 | field table offset, 0x38 | MEASURED |

### 3.2 Field descriptor (0xD0 bytes)

| offset | type | meaning |
| --- | --- | --- |
| +0x00 | 64 B | display name (encoding per header 0x2D), zero-padded |
| +0x40 | 8 B | **storage type**, ASCII: `s8 u8 s16 u16 s32 u32 f32 dummy8 fixstr fixstrW` |
| +0x48 | 8 B | display format, e.g. `%d` |
| +0x50 | f32 | default |
| +0x54 | f32 | minimum |
| +0x58 | f32 | maximum |
| +0x5C | f32 | step |
| +0x60 | i32 | edit flags |
| +0x64 | i32 | **byte count**: the field's size, or for a bitfield its storage unit's size |
| +0x68 | u64 | description offset, 0 = none |
| +0x70 | 32 B | type name, ASCII. Equals the storage type, or names an enum (`ON_OFF`, `EQUIP_BOOL`, …) |
| +0x90 | 32 B | **internal name**, ASCII: the field name used everywhere else (`lotItemId01`, `disableGuard:1`, `pad[3]`) |
| +0xB0 | i32 | sort id |
| +0xB4 | 28 B | zero |

Layout MEASURED; meanings of +0x48..+0x60 and +0xB0 INFERRED from content. Nothing in reading or
writing a PARAM depends on them.

### 3.3 Descriptions

The description strings are contiguous, in field order, directly after the field table, in the
header's encoding. The file ends with 0–14 zero bytes, and its length is always a multiple of 4
(MEASURED). As with PARAM, there is no rule for the exact pad. A def written for fixtures only has
to be readable by our own tools.

## 4. Row layout from a paramdef (MEASURED)

Walk the fields in order with a byte cursor starting at 0. **There is no implicit alignment**:
padding is always an explicit `dummy8` field.

1. **Bitfield**: the internal name ends in `:<bits>`. Whitespace around the colon is allowed, and
   SpEffect has `hasTarget : 1`; a parser that misses it puts every later SpEffect field one byte
   off. The storage unit is the field's byte count (1, 2 or 4).
   * If the previous field was a bitfield **with the same unit size** and this one still fits in it,
     it takes the next free bits of that unit, **least-significant bit first**.
   * Otherwise it opens a new unit at the cursor, takes bits 0.., and the cursor advances by the
     unit size.
2. **Anything else** (scalars, `name[n]` arrays, `fixstr`, `fixstrW`, plain `dummy8`): it occupies
   byte-count bytes at the cursor, the cursor advances, and any open bit unit is closed.

The row size is the final cursor. Scalars are little-endian. `fixstr` is single-byte (one def,
`LayoutPath[16]`); `fixstrW` is UTF-16 (`AdhocCaption[9]`, 18 bytes, so the count is in characters).

**Proof:** the computed row size equals the actual stride for all 131 PARAMs. All 3,627,412 cells
of the four CSV-exported params decode to the exported value, every bitfield included. The CSV
omits only `dummy8` padding arrays.

## 5. Matching a PARAM to its PARAMDEF

Match the PARAM's type string (0x0C) to a def's type string. Several params share one def
(`AtkParam_Npc` and `AtkParam_Pc` both use `ATK_PARAM_ST`; 65 params, 63 defs). One def, `LOD_BANK`,
has no param. A match must also satisfy PARAM 0x08 == PARAMDEF 0x06 (MEASURED for all 131). Reject
a mismatch; don't guess.

## 6. Row semantics a writer must respect

* **IDs are not sorted** in 34 of 131 vanilla files, and **not unique** in 12. `ItemLotParam` has
  14 duplicated IDs, e.g. 2902000, 2902010, 2902100. **Preserve row order and duplicates exactly.**
  The game ships this way, so it must cope; *how* it resolves a duplicate is UNKNOWN.
* Our code looks rows up with `Rows.Single` / `SingleOrDefault` (16 call sites), which throws on a
  duplicate. Keep that: the port's lookup by ID should **fail loudly on a duplicate**, never pick
  one silently.
* **Inserting rows.** `ScalingTransplant` inserts at the ID-sorted position; `bb_fixture_forge`
  appends. Some pipeline writer also appends: SFN-written `EquipParamGoods` in seed output has
  unsorted IDs. Those seeds were generated and shipped; whether those exact rows were exercised in
  game is not recorded. The port should keep each call site's current policy rather than impose one.
* **Null names.** Offset 0 means no name, which is different from an empty string. SFN rewrites a
  null name as an empty string (`ItemLotParam` 2400490 and 99999999 come out as `""`), and the game
  loads that. The port should keep 0, so an untouched row round-trips. The parity gate allows this
  difference.

## 7. Writing

* **Untouched params: copy the file bytes verbatim.** That is what happens today; 1,142 of 1,235
  params in pipeline output are byte-identical to the input.
* **Rewritten params: canonical layout.** Header, row table, data, names, all contiguous, and **no
  trailing pad**. That is how SFN lays out every param it rewrites (observed in the seeds' bundles),
  and shipped seeds carry it. Recompute 0x00, 0x0A and 0x30, and keep 0x06 and 0x08.
* **Paramdefs** (fixtures only): header, field table, descriptions in field order, zero pad to a
  multiple of 4.

**Observation, cause unknown.** In three seed folders (`8dde7faf…`, `c70f924d…`, `f53c0b95…`),
five params (EquipParamGoods/Weapon, ItemLot, Npc, ShopLineup) have names **out of row order**, and
`NpcParam` has 88,056 stale bytes after the last name. No SFN write path produces that, so some
other writer in our pipeline did. Our readers cope because every name is reached by its offset.
Whether the game minds is untested.

## 8. Acceptance tests for an implementation

1. `read` then `write` of every untouched param is byte-identical (verbatim copy).
2. A canonical rewrite of every vanilla param equals the file minus its trailing pad (the probe
   already proves the rule; the implementation must match it).
3. Decoding the four CSV params reproduces every exported cell.
4. Parity: regenerate a seed with the ported writers. Its param bundle equals the SFN build's,
   except for null-versus-empty names (section 6).
5. `--bundle` mode of the probe is clean on everything the port writes.

## 9. Open

* PARAM header 0x06 (0/1/2): preserve.
* The trailing pad rule, for PARAM and PARAMDEF. Not needed: the game loads files without it.
* How the game resolves duplicate IDs. This matters only if we ever edit a duplicated row; today
  `Single` refuses to.

## Appendix: porting inventory

From `git grep` over `tools/*.cs` on `main` at a6fffb1:

| usage | count |
| --- | --- |
| `PARAM.Row` (rows, `new PARAM.Row(...)`) | 80 |
| `PARAM.Read` | 39 |
| `PARAMDEF.Read` / `.Field` / `DefType` | 8 / 7 / 7 |
| `.ApplyParamdef` (+1 `ApplyParamdefCarefully`) | 36 |
| `.Rows` / `.Cells` / `.Value` | 112 / 20 / 142 |
| `Rows.Single` / `SingleOrDefault` / `Where` / `Select` / `Count` | 12 / 4 / 22 / 24 / 37 |
| `Rows.Add` / `Rows.Insert` | `ScalingTransplant`, `bb_fixture_forge` |

The port needs four things: decode a row into named cells using section 4, write cells back with
the same layout, clone a row (copy its bytes under a new ID and name), and the canonical writer.
