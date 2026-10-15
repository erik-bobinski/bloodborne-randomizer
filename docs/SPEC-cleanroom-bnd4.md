# Spec: clean-room BND4 and DCX (Bloodborne)

Status: **draft 1, 2026-10-12. Complete for every bundle in the game.** Every bundle rebuilds byte
for byte from the rules below. Tool-checked by
[`tools/cleanroom/bnd4/bnd4_probe.py`](../tools/cleanroom/bnd4/bnd4_probe.py) and
[`tools/cleanroom/dcx/dcx_probe.py`](../tools/cleanroom/dcx/dcx_probe.py).

Companion to [SPEC-cleanroom-msbb.md](SPEC-cleanroom-msbb.md) and
[SPEC-cleanroom-param.md](SPEC-cleanroom-param.md). Their clean-room rules and evidence labels apply
unchanged: the implementer never reads SoulsFormats/SoulsFormatsNEXT source, and facts come from
bytes and behaviour.

## Why

`BND4` is the container every other format arrives in. Our code calls `BND4.Read` 52 times and
`BinderFile` 60 times. It writes bundles for FFX (`FfxBundleTransplant`), AI scripts
(`AiTransplant`), params, and the synthetic test fixtures (`bb_fixture_forge`). DCX wraps every
compressed game file.

The bundle kinds our tools open: `ffxbnd`, `parambnd`, `paramdefbnd`, `luabnd`, `msgbnd`, `anibnd`,
`chrbnd`. The split archives (`BHF4`/`BDF4`, i.e. `*.tpfbhd`/`*.hkxbhd`) are **not** used by our
code and are out of scope.

## 1. Corpus

| what | count |
| --- | --- |
| DCX files in `dvdroot_ps4` | **26,913**, all `DFLT` |
| `*bnd.dcx` bundles, all BND4 | **3,748**, of 17 kinds (objbnd 1,880, partsbnd 1,190, chrbnd 245, anibnd 208, msgbnd 49, remobnd 42, ffxbnd 37, gparambnd 29, talkesdbnd 20, luabnd 18, nvmhktbnd 17, shaderbnd 7, parambnd 2, paramdefbnd/mtdbnd/fgbnd/rumblebnd 1 each) |
| pipeline-written DCX files under `%LOCALAPPDATA%\BloodborneArchipelago` | 691 |
| pipeline-written bundles there | 269 (luabnd 145, ffxbnd 62, parambnd 38, msgbnd 24) |

```
python -I tools/cleanroom/dcx/dcx_probe.py  <CUSA03173 dir>     # headers and complete streams
python -I tools/cleanroom/bnd4/bnd4_probe.py <CUSA03173 dir>    # ~10 min, every bundle
python -I tools/cleanroom/bnd4/bnd4_probe.py --dir <folder>     # check written bundles
```

Historical runs (2026-10-12): 0 failures on all of the above. The DCX probe at
that time checked header constants, payload placement and the `78 DA` prefix;
it did not validate the compressed stream or its decoded length. Those runs
therefore establish header/placement observations only. A fresh run of the strengthened
probe on 2026-10-12 validated all 26,913 CUSA03173 DCX files: complete zlib streams,
checksums, exact decoded lengths, and no trailing bytes (26,854 common / 59 alt).

## 2. DCX

Big-endian header, 0x4C bytes, followed by **one zlib stream** (`78 DA`) and nothing after it
(MEASURED on all 26,913 files).

The measured prefix and file-size relation alone do not prove stream integrity.
The probe now requires a complete, checksum-valid zlib stream, with the decoded
byte count equal to the declared uncompressed size. It rejects truncation,
corrupt checksums, concatenated streams, unused compressed bytes, and bytes after
the declared payload. It reads and decodes in bounded 64 KiB chunks without
retaining the decoded body. Synthetic controls in `tests/test_cleanroom_dcx.py`
exercise these checks, including both templates and output spanning many chunks;
the separate corpus rerun is recorded above. Neither is a game playtest.

| offset | bytes | value |
| --- | --- | --- |
| 0x00 | 0x1C | **one of two templates**, below |
| 0x1C | u32 BE | uncompressed size |
| 0x20 | u32 BE | compressed size |
| 0x24 | 0x28 | constant `44 43 50 00 44 46 4C 54 00 00 00 20 09 00 00 00` + 12 zero bytes + `00 01 01 00 44 43 41 00 00 00 00 08` |
| 0x4C | csize | the zlib stream |

Templates for 0x00..0x1B. Both are `44 43 58 00 00 01 00 00 00 00 00 18 00 00 00 24 …`, then:

| template | bytes 0x10..0x17 | files |
| --- | --- | --- |
| common | `00 00 00 44 00 00 00 4C` | 26,854 |
| alt | `00 00 00 24 00 00 00 2C` | 59: `bhdrinfo` 17, `tpf` 11, `emevd` 9, `emeld` 9, `talkesdbnd` 3, `esd` 2, `gparam` 2, one each of `luabnd`, `nva`, `btl`, `btab`, `btpb`, `breakobj` |

Both are followed by `44 43 53 00`. In both, the stream still starts at 0x4C, so these two fields do
not locate anything a reader needs.

**Writer rules:**

* **Rewriting a file: keep the template it was read with.** Our pipeline has never rewritten an
  alt-template file (all 691 written DCX files use the common one), so we have no evidence of what
  the game accepts there.
* **New file: common template.**
* **Compressed bytes need not match.** No stock zlib setting reproduces FromSoftware's streams.
  Identity is defined on the decompressed body, and SFN output, which the game loads, already
  differs in the compressed bytes.

**`DCX_EDGE`: not needed.** No shipped Bloodborne file uses it. Our test fixtures used to write it
(`bb_fixture_forge`, `tests/bb_enemizer_writer`, `tests/native_events`); on 2026-10-12 the owner
switched them to `DCX_DFLT_10000_44_9`, the format the game uses. So a port implements DFLT only.

## 3. BND4

Little-endian. Header, entry table, names, data.

### 3.1 Header (0x40 bytes)

| offset | type | value | label |
| --- | --- | --- | --- |
| 0x00 | 4 B | `BND4` | MEASURED |
| 0x04 | 8 B | `00 00 00 00 00 00 01 00` | MEASURED |
| 0x0C | u32 | file count | MEASURED |
| 0x10 | u64 | 0x40 (header size) | MEASURED |
| 0x18 | 8 B | version string: `07D7R6\0\0` (3,740) or `10G29R1\0` (8: mtdbnd, shaderbnd) | MEASURED |
| 0x20 | u64 | 36 (entry size) | MEASURED |
| 0x28 | u64 | **end of the names region** (not aligned) | MEASURED |
| 0x30 | u8 | 1 (names are UTF-16LE) | MEASURED |
| 0x31 | u8 | format: `0x74` (3,743) or `0x54` (5: mtdbnd, 4 shaderbnd) | MEASURED |
| 0x32 | u8 | 0 (no hash table) | MEASURED |
| 0x33 | 13 B | zero | MEASURED |

Every kind our tools touch is `07D7R6` / `0x74`. Our FFX code compares the header before and after
a write ("FFX binder header changed"). A writer that **copies header bytes 0x04..0x0B, 0x18..0x1F
and 0x30..0x3F from the input** keeps that check green.

### 3.2 Entry (36 bytes each, starting at 0x40)

| +0x00 | u32 | flags: **0x40** in all 64,148 entries | MEASURED |
| --- | --- | --- | --- |
| +0x04 | i32 | −1 | MEASURED |
| +0x08 | u64 | stored size | MEASURED |
| +0x10 | u64 | uncompressed size; **always equals stored size** (no per-file compression in BB) | MEASURED |
| +0x18 | u32 | data offset | MEASURED |
| +0x1C | i32 | file id | MEASURED |
| +0x20 | u32 | name offset | MEASURED |

### 3.3 Names

Right after the entry table: one NUL-terminated UTF-16LE string per entry, **back to back in entry
order**, with no padding. They are full source paths, e.g.
`N:\SPRJ\data\INTERROOT_ps4\param\GameParam\64bit\ItemLotParam.param`. Header 0x28 is the offset just
past the last name's terminator.

### 3.4 Data placement (MEASURED; one rule, no exceptions)

Start a cursor at header 0x28. For each entry, in order:

* if the file is **non-empty**: round the cursor up to a multiple of 16, then place it there;
* if the file is **empty**: place it at the cursor **without aligning**. 28 anibnd/chrbnd bundles
  start with zero-size entries at an unaligned offset, which is what first looked like irregular
  alignment;
* advance the cursor by the file's size.

Gaps are zero bytes. The bundle ends exactly at the end of the last file, with no trailing pad.

**Proof:** rebuilding each bundle from its header version/format, each entry's flags, id and name,
and each file's bytes, using sections 3.1–3.4 only, reproduces **all 3,748 vanilla bundles and all
269 pipeline-written bundles byte for byte.**

### 3.5 IDs and order

* IDs are **strictly ascending** in every vanilla and pipeline-written bundle. They are not
  `0..n-1` (only 75 of 3,748 are); they carry meaning, e.g. anibnd ids like 1000000110.
* Our code keeps them ascending. `FfxBundleTransplant` appends with `max + 1`. `AiTransplant` takes
  fresh ids from 1000 upward and inserts them before the globals/info files. A port must keep both
  policies and should **assert ascending ids on write**.
* Entry order equals ID order equals data order.

## 4. What our code needs from a port

| our usage | maps to |
| --- | --- |
| `BND4.Read`, `.Files`, `.Name`, `.ID`, `.Bytes`, `.Flags` | sections 3.2–3.3 |
| `new BinderFile(flags, id, name, bytes)`, `Files.Add` / `Insert` | an entry; placement is recomputed on write |
| `.Version .Format .Unk04 .Unk05 .BigEndian .BitBigEndian .Unicode .Extended` | header bytes, copied through |
| `.Compression`, `DCX.Decompress`, `DCX.Type.DCX_EDGE` | section 2 |
| `.CompressionType` (per file) | always "none" in Bloodborne |

## 5. Acceptance tests

1. `write(read(b)) == b` for all 3,748 bundles (decompressed). The probe already proves the rules
   suffice; the implementation must match them.
2. The DCX probe in `--dir` mode is clean on everything the port writes, and decompressed bodies
   are identical to the SFN build's for the same seed.
3. The FFX header check and `WakeupFallback`'s "compression changed" check stay green.

Probe CLI success also requires at least one applicable file to be examined.
Empty or nonexistent input directories fail. Matching `.dcx` inputs with an
unsupported signature fail the DCX probe, and matching bundle inputs with an
unsupported format fail the BND4 probe; skipped unrelated files do not establish
coverage. DCX success includes all stream-integrity checks in section 2.

## 6. Open

* What the alt DCX template means. It doesn't matter as long as rewrites keep it.
* The `0x54` format and `10G29R1` version (mtdbnd, shaderbnd) rebuild with the same rules, but no
  tool of ours opens them.
