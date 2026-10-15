# Spec: a clean-room EMEVD (Bloodborne event script) reader/writer

Status: **draft 1, 2026-10-12. Complete for the container.** Every event file in the game, and every
one our pipeline has written, rebuilds byte for byte from the rules below. Tool-checked by
[`tools/cleanroom/emevd/emevd_probe.py`](../tools/cleanroom/emevd/emevd_probe.py).

Companion to the [MSBB](SPEC-cleanroom-msbb.md), [PARAM](SPEC-cleanroom-param.md) and
[BND4/DCX](SPEC-cleanroom-bnd4.md) specs. Their clean-room rules and evidence labels apply unchanged:
the implementer never reads SoulsFormats/SoulsFormatsNEXT source, and facts come from bytes and
behaviour.

**Scope.** This is the *container*: events, instructions, raw argument bytes, parameters, links and
strings. What an instruction's arguments mean (bank 2003 id 22, and so on) is not part of the file
format. Our writers already build argument bytes themselves, and DarkScript3 is a separate tool.

## Why

`EMEVD` has 153 call sites in `tools/`: `EMEVD.Read` 42, `EMEVD.Instruction` 46, `EMEVD.Event` 41,
`EMEVD.Parameter` 14. `bb_event_writer` adds events and instructions (Restart events, toast bridges
and cleanups, the Cathedral and Hemwick gates). `bb_enemizer_writer` rewrites boss encounters
(`BossCanary`, `BossEncounter`, `WakeupFallback`). Three of those writers assert that link and string
data come through unchanged.

## 1. Corpus

| what | count |
| --- | --- |
| `*.emevd.dcx` in `dvdroot_ps4` (map events, common, Chalice) | 2,668 files; 5,062 events; 1,292,698 instructions; 13,027 parameters |
| written by our pipeline under `%LOCALAPPDATA%\BloodborneArchipelago` | 183 files; 30,321 events; 500,296 instructions; 89,769 parameters |
| forged integration fixtures (`work/integration`, uncompressed EVD under a `.dcx` name) | 4 |

```
python -I tools/cleanroom/emevd/emevd_probe.py <CUSA03173 dir>   # ~3 min
python -I tools/cleanroom/emevd/emevd_probe.py --dir <folder>    # check written files
```

Last runs (2026-10-12): 0 failures on all three.
The CLI requires at least one applicable file to be examined. Missing/empty inputs and
matching files with unsupported formats fail instead of silently establishing coverage.

## 2. Container

Game files are DCX `DFLT` (see the BND4/DCX spec). **Nine** `emevd` files use the *alt* DCX header
template, so keep the template you read. Our synthetic fixtures are uncompressed `EVD` written under
a `.dcx` name; a reader should accept both.

## 3. File layout (MEASURED, all little-endian)

### 3.1 Header (0x90 bytes)

| offset | type | value |
| --- | --- | --- |
| 0x00 | 4 B | `EVD\0` |
| 0x04 | 4 B | `00 FF 00 00` |
| 0x08 | u32 | 0xCC |
| 0x0C | u32 | file size |
| 0x10 | 8 × (u64 count, u64 offset) | sections, in this order: |

| # | section | count means | record |
| --- | --- | --- | --- |
| 0 | events | events | 48 B |
| 1 | instructions | instructions | 32 B |
| 2 | *unused A* | always 0; offset = argument-data offset | – |
| 3 | *unused B* | always 0; offset = argument-data offset | – |
| 4 | parameters | parameters | 32 B |
| 5 | linked files | links | 8 B |
| 6 | argument data | **bytes**, including padding | – |
| 7 | strings | **bytes** | – |

### 3.2 Physical order

header (0x90) → events → instructions → argument data → parameters → links → strings → end of file.
Every section starts exactly where the previous one ends. The argument data is padded with zeros to
a multiple of 16 bytes; nothing else is padded.

### 3.3 Event (48 bytes)

| +0x00 | u64 | event id |
| --- | --- | --- |
| +0x08 | u64 | instruction count |
| +0x10 | u64 | **byte** offset of its first instruction, relative to the instruction section; `FF×8` if the event has none |
| +0x18 | u64 | parameter count |
| +0x20 | u64 | **byte** offset of its first parameter, relative to the parameter section; `FF FF FF FF 00 00 00 00` if none |
| +0x28 | u8 | rest behaviour: **0 Default, 1 Restart, 2 End** (BLACK-BOX names; the library rejects 3) |
| +0x29 | 7 B | zero |

Instructions and parameters are stored **contiguously in event order**, so both offsets are running
totals × 32.

Two edge cases, both rare:

* **A parameterless event that stores 0 instead of `FF FF FF FF 00 00 00 00`.** There is exactly one,
  in `m29_01_00_63` (Chalice). A writer that must round-trip vanilla keeps the value it read.
* **An event with no instructions.** Vanilla has none. SFN writes its instruction offset as
  `FF FF FF FF FF FF FF FF`, a full 64-bit −1 (seen in our `common.emevd` fixture). Use that.

### 3.4 Instruction (32 bytes)

| +0x00 | u32 | bank |
| --- | --- | --- |
| +0x04 | u32 | id (within the bank) |
| +0x08 | u64 | argument length in bytes, **always a multiple of 4** |
| +0x10 | u64 | argument offset, relative to the argument section; **`FF FF FF FF 00 00 00 00` when the length is 0** (1,496 vanilla cases) |
| +0x18 | i32 | layer: **always −1** in Bloodborne (the layer table, section 2 or 3, is always empty) |
| +0x1C | u32 | 0 |

Argument bytes are stored back to back in instruction order (event order, then instruction order
within the event), with no padding between them.

### 3.5 Parameter (32 bytes)

A parameter copies bytes from the event's *call* arguments into one of its instructions' arguments
at run time.

| +0x00 | i64 | instruction index, **within its own event** | MEASURED: always < the event's instruction count |
| --- | --- | --- | --- |
| +0x08 | i64 | target start byte in that instruction's arguments | MEASURED: target + count ≤ argument length |
| +0x10 | i64 | source start byte in the event's call arguments | OBSERVED: a multiple of 4 in 12,984 of 13,027 |
| +0x18 | i32 | byte count: 4 (12,627), 2 (319) or 1 (81) | MEASURED |
| +0x1C | i32 | 0 | MEASURED |

The names `InstructionIndex`, `TargetStartByte`, `SourceStartByte`, `ByteCount` and `UnkID` are how
our own `BossCanary` prints these five fields, in this order.

### 3.6 Linked files and strings

* **Links** are u64 byte offsets into the string section. 2,654 files have one, 14 have none.
* **Strings** are UTF-16LE, NUL-terminated. They hold Japanese labels (e.g. `ボス_撃破`) and the
  linked file's path, e.g. `N:\SPRJ\data\Param\event\common.emevd`. **Treat the section as an
  opaque blob and copy it through.** Our writers already assert it is unchanged, and nothing in the
  file references the labels.

**Proof:** decomposing each file into (header flags, version, events → instructions with argument
bytes, parameters, links, string blob) and laying it out again by sections 3.1–3.6 reproduces **all
2,668 vanilla files, all 183 pipeline-written files and all 4 fixtures byte for byte.**

## 4. What our code needs from a port

| our usage | maps to |
| --- | --- |
| `EMEVD.Read`, `.Events`, `.ID`, `.RestBehavior` | 3.3 |
| `new EMEVD.Event(id, RestBehaviorType.Restart/End)` | 3.3 (1, 2) |
| `.Instructions`, `new EMEVD.Instruction(bank, id, args)`, `.Bank .ID .ArgData` | 3.4 |
| `.Layer` | always −1 when written |
| `.Parameters`, `new EMEVD.Parameter(...)`, `.InstructionIndex .TargetStartByte .SourceStartByte .ByteCount .UnkID` | 3.5 |
| `.LinkedFileOffsets`, `.StringData` | 3.6: copy through |
| `.Format = Game.Bloodborne`, `.Compression` | 3.1 constants; DCX template kept |

The writer recomputes every offset and count from the event list. A port never has to preserve
an offset it read, except the one-file quirk in 3.3.

## 5. Acceptance tests

1. `write(read(f))` equals the decompressed `f` for all 2,668 vanilla files (keeping the
   `m29_01_00_63` quirk) and for the 183 pipeline-written files.
2. The probe in `--dir` mode is clean on everything the port writes.
3. Parity: `bb_event_writer` (common, cathedral, hemwick) and the boss writers produce
   byte-identical decompressed output under the port and under SFN, for the same inputs. The
   integration leg's `laurence`/`workshop` dump comparisons stay green.

## 6. Open

* What unused sections A and B (`0x30`, `0x40`) would hold if non-empty. Nothing in Bloodborne
  uses them.
* Why `m29_01_00_63` stores 0 for one parameterless event. It's harmless if preserved.
