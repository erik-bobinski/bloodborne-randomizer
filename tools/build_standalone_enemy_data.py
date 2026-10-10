#!/usr/bin/env python3
"""Derive the two slim enemy tables the standalone randomizer ships.

The standalone package is published on its own, so it must not carry
``research/bb_inputs.db`` (raw parameter archives, decompiled event scripts and
full parameter dumps). Its enemy path needs exactly two things from that
bundle, and this tool cuts each down to what the planner actually consumes:

``standalone_enemy_inventory.tsv``
    The fixed-map rows of ``mined/msb_enemies.tsv``, with its header and all
    columns unchanged. ``load_slots`` discards every Chalice-template row (a
    ``map_path`` containing ``/``), so the planner sees identical slots. The
    file stays a valid ``--inventory`` for the planner and for msbb_miner
    output comparisons.

``standalone_scaling_params.json``
    The NpcParam and SpEffectParam cells ``plan_scaling`` reads. NpcParam keeps
    ``GameClearSpEffectID`` and the eight ``spEffectID`` slots for rows that
    have a native tier; ``plan_scaling`` skips an untiered row exactly as it
    skips an absent one. SpEffectParam keeps the 13 native ladder rows. Rows
    inside either claimed clone range are always kept so the collision checks
    see what they saw before. Cell text is copied verbatim from the bundled
    CSVs.

``standalone_boss_inputs.sqlite``
    The slim container the standalone boss builder reads in place of the
    bundle, in the bundle's own schema so the boss modules' existing
    ``read_blob``/``read_prefix`` calls work through
    ``tools.bb_inputs.redirect_default_bundle``. It holds:

    - every ``event/*.emevd.dcx.js`` decompiled event script, verbatim;
    - ``mined/msb_enemies.tsv`` reduced to its header, the fixed-map rows and
      the rows of the Chalice maps the pinned donor manifest names (each donor
      source map and its dungeon-layout map), each kept row byte-for-byte and
      in bundle order;
    - ``params/NpcParam.csv`` and ``params/SpEffectParam.csv`` holding exactly
      the cells of ``standalone_scaling_params.json`` (nothing more);
    - ``mined/standalone_original_literals.txt``: every integer literal of the
      bundled ``mined/*`` tables, one per line, so the boss modules'
      fail-closed identifier-collision scans over ``event/`` and ``mined/``
      see the same integers they see in the bundle.

    Its sqlite bytes depend on the sqlite library version, so ``--check``
    compares the container's logical content (paths, digests, sizes, meta),
    never its file bytes.

    python tools/build_standalone_enemy_data.py           # rewrite all three files
    python tools/build_standalone_enemy_data.py --check   # fail on drift

The native scaling writer re-checks every planned change against the player's
own gameparam, so a game version these tables do not describe fails closed.
The native boss writer likewise pins the player's own event binaries.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import sqlite3
import sys
import tempfile
import zlib
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from tools.bb_enemizer.scaling import (  # noqa: E402
    NPC_CLONE_END, NPC_CLONE_START, SCALING_PARAMS_FORMAT, SPEFFECT_END,
    SPEFFECT_START, npc_native_level,
)
from tools.bb_inputs import DEFAULT_BUNDLE, read_blob, read_prefix  # noqa: E402

INVENTORY_SOURCE = "mined/msb_enemies.tsv"
NPC_SOURCE = "params/NpcParam.csv"
EFFECT_SOURCE = "params/SpEffectParam.csv"
OUTPUT_ROOT = REPO / "research" / "enemizer"
INVENTORY_OUTPUT = OUTPUT_ROOT / "standalone_enemy_inventory.tsv"
SCALING_OUTPUT = OUTPUT_ROOT / "standalone_scaling_params.json"
BOSS_INPUTS_OUTPUT = OUTPUT_ROOT / "standalone_boss_inputs.sqlite"
BOSS_INPUTS_FORMAT = "bb-standalone-boss-inputs-v1"
LITERALS_PATH = "mined/standalone_original_literals.txt"
_LITERAL = re.compile(rb"(?<![\w])-?\d+(?![\w])")

NPC_COLUMNS = ("ID", "GameClearSpEffectID", *(f"spEffectID{index}" for index in range(8)))
EFFECT_COLUMNS = ("ID", "Name", "spCategory", "effectEndurance", "maxHpRate", *(
    f"{element}{suffix}"
    for suffix in ("AttackPowerRate", "DiffenceRate")
    for element in ("physics", "magic", "fire", "thunder")
))
LADDER_IDS = range(7401, 7414)


def build_inventory(bundle: Path) -> bytes:
    """Fixed-map rows of the mined enemy inventory, LF line endings."""
    lines = read_blob(bundle, INVENTORY_SOURCE).decode("utf-8").splitlines()
    header, rows = lines[0], lines[1:]
    columns = header.split("\t")
    path_index = columns.index("map_path")
    kept = [row for row in rows
            if "/" not in row.split("\t")[path_index].replace("\\", "/")]
    if not kept:
        raise ValueError("bundled enemy inventory has no fixed-map rows")
    return ("\n".join([header, *kept]) + "\n").encode("utf-8")


def _table(raw: bytes, columns: tuple[str, ...], keep) -> list[list[str]]:
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    missing = set(columns) - set(reader.fieldnames or ())
    if missing:
        raise ValueError(f"bundled parameter table lacks columns: {sorted(missing)}")
    rows = [[row[column] for column in columns] for row in reader if keep(row)]
    ids = [int(row[0]) for row in rows]
    if len(ids) != len(set(ids)):
        raise ValueError("bundled parameter table has duplicate IDs")
    return sorted(rows, key=lambda row: int(row[0]))


def _scaling_tables(
    bundle: Path,
) -> tuple[list[list[str]], list[list[str]], dict[str, str]]:
    npc_raw = read_blob(bundle, NPC_SOURCE)
    effect_raw = read_blob(bundle, EFFECT_SOURCE)
    npcs = _table(npc_raw, NPC_COLUMNS,
                  lambda row: npc_native_level(row) is not None
                  or NPC_CLONE_START <= int(row["ID"]) <= NPC_CLONE_END)
    effects = _table(effect_raw, EFFECT_COLUMNS,
                     lambda row: int(row["ID"]) in LADDER_IDS
                     or SPEFFECT_START <= int(row["ID"]) <= SPEFFECT_END)
    if [int(row[0]) for row in effects if int(row[0]) in LADDER_IDS] != list(LADDER_IDS):
        raise ValueError("bundled SpEffectParam lacks the native scaling ladder")
    sources = {
        NPC_SOURCE: hashlib.sha256(npc_raw).hexdigest(),
        EFFECT_SOURCE: hashlib.sha256(effect_raw).hexdigest(),
    }
    return npcs, effects, sources


def build_scaling_params(bundle: Path) -> bytes:
    npcs, effects, sources = _scaling_tables(bundle)

    def row_lines(rows: list[list[str]]) -> str:
        return ",\n".join(
            "      " + json.dumps(row, ensure_ascii=False, separators=(",", ":"))
            for row in rows
        )

    # One row per line keeps regeneration diffs reviewable.
    text = (
        "{\n"
        f'  "format": {json.dumps(SCALING_PARAMS_FORMAT)},\n'
        f'  "derived_from": {json.dumps(sources, sort_keys=True)},\n'
        '  "npc_params": {\n'
        f'    "columns": {json.dumps(list(NPC_COLUMNS))},\n'
        '    "rows": [\n' + row_lines(npcs) + "\n    ]\n"
        "  },\n"
        '  "sp_effect_params": {\n'
        f'    "columns": {json.dumps(list(EFFECT_COLUMNS))},\n'
        '    "rows": [\n' + row_lines(effects) + "\n    ]\n"
        "  }\n"
        "}\n"
    )
    json.loads(text)
    return text.encode("utf-8")


def outputs(bundle: Path) -> dict[Path, bytes]:
    return {
        INVENTORY_OUTPUT: build_inventory(bundle),
        SCALING_OUTPUT: build_scaling_params(bundle),
    }


def chalice_inventory_maps() -> frozenset[str]:
    """Chalice maps whose enemy rows the boss donors read.

    Each pinned donor's source map, plus the dungeon-layout map that holds it
    (``m29_01_13_08`` lives under ``m29_01_13_00``).
    """
    from tools.bb_enemizer.chalice_recipes import chalice_recipes, source_manifest

    maps = {source_manifest(donor)["source_map"] for _arena, donor in chalice_recipes()}
    return frozenset(maps | {name[:-2] + "00" for name in maps})


def build_boss_inventory(bundle: Path) -> bytes:
    """Header, fixed-map rows and donor Chalice rows; kept rows are verbatim."""
    lines = read_blob(bundle, INVENTORY_SOURCE).decode("utf-8").splitlines(keepends=True)
    columns = lines[0].rstrip("\r\n").split("\t")
    path_index, name_index = columns.index("map_path"), columns.index("map_name")
    chalice = chalice_inventory_maps()
    kept = []
    for row in lines[1:]:
        fields = row.rstrip("\r\n").split("\t")
        fixed = "/" not in fields[path_index].replace("\\", "/")
        if fixed or fields[name_index] in chalice:
            kept.append(row)
    if not any(row.split("\t")[name_index] in chalice for row in kept):
        raise ValueError("bundled enemy inventory has no donor Chalice rows")
    return "".join([lines[0], *kept]).encode("utf-8")


def _csv_bytes(columns: tuple[str, ...], rows: list[list[str]]) -> bytes:
    stream = io.StringIO()
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(columns)
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8")


def original_literals(bundle: Path) -> bytes:
    """Every integer literal of the bundled ``mined/*`` tables, sorted."""
    values: set[int] = set()
    for blob in read_prefix(bundle, "mined/").values():
        values.update(int(value) for value in _LITERAL.findall(blob))
    return ("literal\n" + "".join(f"{value}\n" for value in sorted(values))).encode("ascii")


def boss_input_files(bundle: Path) -> dict[str, bytes]:
    """The exact logical files of the slim boss container."""
    events = read_prefix(bundle, "event/")
    if not events:
        raise ValueError("bundle has no decompiled event scripts")
    npcs, effects, _sources = _scaling_tables(bundle)
    files = dict(events)
    files.update({
        INVENTORY_SOURCE: build_boss_inventory(bundle),
        NPC_SOURCE: _csv_bytes(NPC_COLUMNS, npcs),
        EFFECT_SOURCE: _csv_bytes(EFFECT_COLUMNS, effects),
        LITERALS_PATH: original_literals(bundle),
    })
    return dict(sorted(files.items()))


def _boss_meta(bundle: Path, files: dict[str, bytes]) -> dict[str, str]:
    sources = {path: hashlib.sha256(read_blob(bundle, path)).hexdigest()
               for path in sorted({*read_prefix(bundle, "event/"), *read_prefix(bundle, "mined/"),
                                   NPC_SOURCE, EFFECT_SOURCE})}
    return {
        "format": BOSS_INPUTS_FORMAT,
        "schema_version": "1",
        "serial": "CUSA03173",
        "app_version": "01.09",
        "file_count": str(len(files)),
        "raw_bytes": str(sum(len(data) for data in files.values())),
        "derived_from": json.dumps(sources, sort_keys=True, separators=(",", ":")),
    }


def write_boss_container(path: Path, files: dict[str, bytes], meta: dict[str, str]) -> None:
    """Write the container atomically, in the bundle's schema."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, raw = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    os.close(handle)
    temporary = Path(raw)
    try:
        temporary.unlink()
        db = sqlite3.connect(temporary)
        try:
            db.executescript("""
                CREATE TABLE files (path TEXT PRIMARY KEY, sha256 TEXT NOT NULL,
                                    size INTEGER NOT NULL, blob BLOB NOT NULL);
                CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            """)
            for name, data in sorted(files.items()):
                db.execute("INSERT INTO files VALUES (?,?,?,?)",
                           (name, hashlib.sha256(data).hexdigest(), len(data),
                            zlib.compress(data, 9)))
            for key, value in sorted(meta.items()):
                db.execute("INSERT INTO meta VALUES (?,?)", (key, value))
            db.commit()
            db.execute("VACUUM")
        finally:
            db.close()
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def read_boss_container(path: Path) -> tuple[dict[str, bytes], dict[str, str]]:
    """Every file (digest-checked) and meta value of a slim boss container."""
    db = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        files = {}
        for name, digest, size, blob in db.execute(
                "SELECT path, sha256, size, blob FROM files ORDER BY path"):
            data = zlib.decompress(blob)
            if hashlib.sha256(data).hexdigest() != digest or len(data) != size:
                raise ValueError(f"{name}: slim container content does not match its digest")
            files[name] = data
        meta = dict(db.execute("SELECT key, value FROM meta ORDER BY key"))
    finally:
        db.close()
    return files, meta


def boss_container_is_current(bundle: Path, path: Path = BOSS_INPUTS_OUTPUT) -> bool:
    if not path.is_file():
        return False
    files = boss_input_files(bundle)
    try:
        actual = read_boss_container(path)
    except (sqlite3.Error, zlib.error, ValueError):
        return False
    return actual == (files, _boss_meta(bundle, files))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--bundle", type=Path, default=DEFAULT_BUNDLE)
    parser.add_argument("--check", action="store_true",
                        help="fail if a committed table differs from regeneration")
    args = parser.parse_args(argv)
    stale = []
    for path, data in outputs(args.bundle).items():
        if args.check:
            if not path.is_file() or path.read_bytes() != data:
                stale.append(path.relative_to(REPO).as_posix())
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        print(f"wrote {path.relative_to(REPO).as_posix()} ({len(data)} bytes)")
    if args.check:
        if not boss_container_is_current(args.bundle):
            stale.append(BOSS_INPUTS_OUTPUT.relative_to(REPO).as_posix())
    else:
        files = boss_input_files(args.bundle)
        write_boss_container(BOSS_INPUTS_OUTPUT, files, _boss_meta(args.bundle, files))
        print(f"wrote {BOSS_INPUTS_OUTPUT.relative_to(REPO).as_posix()} "
              f"({len(files)} files, {BOSS_INPUTS_OUTPUT.stat().st_size} bytes)")
    if stale:
        print("stale standalone enemy data: " + ", ".join(stale), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
