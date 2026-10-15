# Spec: clean-room FMG, LUAINFO and LUAGNL (Bloodborne)

Status: **draft 1, 2026-10-12. Complete.** LUAINFO and LUAGNL rebuild byte for byte, padding
included. FMG rebuilds byte for byte up to a zero tail whose length the game does not care about.
Tool-checked by [`tools/cleanroom/fmg/fmg_probe.py`](../tools/cleanroom/fmg/fmg_probe.py) and
[`tools/cleanroom/luainfo/luainfo_probe.py`](../tools/cleanroom/luainfo/luainfo_probe.py).

Last of the formats our tools take from SoulsFormatsNEXT. See the [MSBB](SPEC-cleanroom-msbb.md),
[PARAM](SPEC-cleanroom-param.md), [BND4/DCX](SPEC-cleanroom-bnd4.md) and
[EMEVD](SPEC-cleanroom-emevd.md) specs for the clean-room rules and evidence labels, which apply
unchanged.

## Why

* **FMG** (message text): `bb_toast_writer` reads `アイテム名.fmg`, adds the 900000-range toast item
  names, writes it back, and verifies it. `bb_fixture_forge` builds one from scratch.
* **LUAINFO / LUAGNL** (AI script metadata in `*.luabnd`): `AiTransplant` reads the goal list and
  the global-name list, appends goals and globals copied from donor scripts, writes both back, and
  verifies them with `SequenceEqual`.

## 1. Corpus

| what | vanilla | written by our pipeline |
| --- | --- | --- |
| `.fmg` inside 49 `*.msgbnd.dcx` | 910 files, 1,060,883 entries (155,350 with null text) | 408 files |
| `.luainfo` inside 18 `*.luabnd.dcx` | 17 files, 852 goals | 145 files, 8,022 goals |
| `.luagnl` | 18 files, 16,107 names | 145 files, 177,843 names |

```
python -I tools/cleanroom/fmg/fmg_probe.py          <CUSA03173 dir>   # or --dir <folder>
python -I tools/cleanroom/luainfo/luainfo_probe.py  <CUSA03173 dir>   # or --dir <folder>
```

Last runs (2026-10-12): 0 failures on vanilla, on pipeline output and on the forged fixtures.
The CLI requires at least one applicable file to be examined. Missing/empty inputs and
matching files with unsupported formats fail instead of silently establishing coverage.

## 2. FMG

Little-endian, version 2. Text is UTF-16LE.

### 2.1 Header (0x28 bytes, MEASURED)

| offset | type | value |
| --- | --- | --- |
| 0x00 | 4 B | `00 00 02 00`: big-endian flag 0, version **2** (what our fixture code calls `FMGVersion.DarkSouls3`) |
| 0x04 | u32 | file size, including the tail |
| 0x08 | 4 B | `01 00 00 00` (UTF-16 text) |
| 0x0C | u32 | group count |
| 0x10 | u32 | entry count |
| 0x14 | u32 | 0xFF |
| 0x18 | u64 | offset of the string-offset table = 0x28 + 16 × group count |
| 0x20 | u64 | 0 |

### 2.2 Groups (16 bytes each, from 0x28)

| +0x0 | i32 | index of this group's first entry in the string-offset table |
| --- | --- | --- |
| +0x4 | i32 | first id |
| +0x8 | i32 | last id (inclusive) |
| +0xC | i32 | 0 |

Groups are the **maximal runs of consecutive ids**, in ascending order. There is always a gap
between one group's last id and the next group's first. The first-entry index is the running total
of the earlier groups' sizes.

### 2.3 Entries and text

* The string-offset table holds one u64 per entry, in id order. **0 means the entry exists but has
  null text.** That is different from an absent id: a null entry still occupies its group slot. Null
  entries are common (155,350).
* Text follows the table: NUL-terminated UTF-16LE, back to back in entry order, never shared between
  entries.
* **Tail:** zero bytes. Vanilla files always have at least 4 and a length that is a multiple of 4,
  but the amount follows no rule we can find (some carry hundreds). The size field (0x04) counts the
  tail. **SFN's rewrites end exactly after the last string, with no padding** (A/B-tested 2026-10-13
  on the toast writer's item FMG). The game loads both, and `BBFormats.Fmg.Write` matches SFN.

**Proof:** rebuilding from the (id, text-or-null) list using 2.1–2.3 reproduces all 910 vanilla and
408 pipeline FMGs byte for byte, up to the tail and the size field that counts it.

## 3. LUAINFO

### 3.1 Layout (MEASURED)

| offset | type | value |
| --- | --- | --- |
| 0x00 | 4 B | `LUAI` |
| 0x04 | u32 | 1 |
| 0x08 | u32 | goal count |
| 0x0C | u32 | 0 |
| 0x10 | 24 B × count | goals |
| … | | strings: UTF-16LE, back to back, in goal order (name, then logic-interrupt name if present) |
| end | | zero pad to a multiple of 16 |

### 3.2 Goal (24 bytes)

| +0x00 | i32 | goal id. **Not sorted** (`aiCommon` starts 2000, 2, 2019, …) | MEASURED |
| --- | --- | --- | --- |
| +0x04 | u8 | battle interrupt (0/1) | BLACK-BOX |
| +0x05 | u8 | logic interrupt (0/1) | BLACK-BOX |
| +0x06 | u16 | 0, checked by the library | BLACK-BOX |
| +0x08 | u64 | name offset | MEASURED |
| +0x10 | u64 | logic-interrupt name offset, **0 = none** | BLACK-BOX |

The names come from reading marked files with the library's public `LUAINFO.Read` (via
`dotnet fsi`) and printing each goal's properties. Our `AiTransplant` serialises those same
properties as a goal's "state".

**Observed:** a logic-interrupt name is present exactly when the logic flag is set, and no goal sets
both flags. Over 8,874 goals (vanilla plus pipeline), the combinations are battle only 6,982, logic
plus name 1,469, and neither 423. A writer should not have to enforce this, but must not break it
when copying a goal.

## 4. LUAGNL

| region | content |
| --- | --- |
| table | u64 offsets, one per global name, then a **terminating 0** |
| strings | UTF-16LE, back to back in table order, right after the terminator |
| end | zero pad to a multiple of 16 |

Names look like `GOAL_COMMON_TopGoal`. No header, no count: the terminator ends the table.

**Proof (both formats):** rebuilding from the goal list or the name list using sections 3–4
reproduces **all 35 vanilla and all 290 pipeline-written files byte for byte, padding included.**

## 5. What our code needs from a port

| our usage | maps to |
| --- | --- |
| `FMG.Read`, `.Entries`, `names[id]`, `names[id] = text`, `.Write()`, `new FMG(FMGVersion.DarkSouls3)` | section 2; the version is fixed at 2 |
| `LUAINFO.Read`, `.Goals`, `Goal.ID .Name .BattleInterrupt .LogicInterrupt .LogicInterruptName`, `.Write()` | section 3 |
| `new LUAINFO(false, true)` (tests) | little-endian, 64-bit offsets, UTF-16: the only form in the game |
| `LUAGNL.Read`, `.Globals`, `.Write()`, `new LUAGNL(false, true)` | section 4 |

Goal and global order matters: `AiTransplant` verifies both with `SequenceEqual`. Append; never
re-sort.

## 6. Acceptance tests

1. LUAINFO / LUAGNL: `write(read(f)) == f` for all 35 vanilla files.
2. FMG: `write(read(f))` equals `f` up to the tail and size field, for all 910 vanilla files.
3. Both probes in `--dir` mode are clean on everything the port writes.
4. Parity: the toast writer's message bundle and the AI transplant's luabnd match the SFN build's
   output for the same seed, allowing the FMG tail to differ.
