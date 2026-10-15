#!/usr/bin/env python3
"""Pack and query private extracted-game research inputs.

The research corpus is local-only and is not supplied by a public checkout.
Player releases read their installed game directly; this tool supports private
research and comparison tests, not release packaging.

    python tools/bb_inputs.py --build <dump-root> --bundle <private-path>
    python tools/bb_inputs.py --bundle <private-path> --verify
    python tools/bb_inputs.py --bundle <private-path> --extract work/inputs

See docs/INPUTS-BUNDLE.md for restoring a verified private research workspace.
Never commit or redistribute the database, extracted files, or compiled catalog.
"""

from __future__ import annotations

import argparse
import hashlib
import sqlite3
import sys
import zlib
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEFAULT_BUNDLE = REPO / "research" / "bb_inputs.db"
SCHEMA_VERSION = 1


@dataclass(frozen=True)
class Source:
    """One group of files to pack, and where to find it under the dump root."""

    prefix: str            # path prefix inside the bundle
    relative: str          # directory under the dump root
    pattern: str
    required: bool = True
    note: str = ""


SOURCES: tuple[Source, ...] = (
    Source("params", "install/CUSA03173/dvdroot_ps4/params_dump", "*.csv", True,
           "param tables; the joins and the enemizer catalog read these"),
    Source("event", "bloodborne_artifacts/event", "*.emevd.dcx.js", True,
           "decompiled event scripts; the award and protection analyses read these"),
    Source("talk", "bloodborne_artifacts/talk", "**/*.py", False,
           "ESDLang-decompiled talk scripts; optional until the owner rebuilds the corpus"),
    Source("mined", "../research/mined", "*.tsv", False,
           "msbb_miner output. Derived rather than raw, but the MSBs themselves "
           "are not bundled, so without it the joins cannot be re-run."),
    Source("parambnd", "install/CUSA03173/dvdroot_ps4/param/gameparam", "gameparam.parambnd.dcx", True,
           "patch-layer gameparam; the suppression binder builds from exactly these bytes"),
    Source("parambnd", "install/CUSA03173/dvdroot_ps4/paramdef", "paramdef.paramdefbnd.dcx", True,
           "paramdefs for the binder build"),
)

# Params are large and most are unused. Restrict to what tools reference, and
# let --check-coverage police the list.
PARAM_ALLOWLIST = {
    "ItemLotParam.csv", "NpcParam.csv", "EquipParamGoods.csv", "SpEffectParam.csv",
}


def connect(path: Path, *, create: bool = False) -> sqlite3.Connection:
    path = Path(path)
    if create:
        return sqlite3.connect(path)
    if not path.is_file():
        raise FileNotFoundError(f"no bundle at {path}. Build one with --build <dump-root>, "
                         f"or restore your verified private inputs; see docs/INPUTS-BUNDLE.md.")
    return sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)


def build(dump_root: Path, bundle: Path) -> int:
    bundle.parent.mkdir(parents=True, exist_ok=True)
    if bundle.exists():
        bundle.unlink()
    db = connect(bundle, create=True)
    db.executescript("""
        CREATE TABLE files (path TEXT PRIMARY KEY, sha256 TEXT NOT NULL,
                            size INTEGER NOT NULL, blob BLOB NOT NULL);
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    """)

    packed = 0
    raw_total = 0
    for source in SOURCES:
        directory = (dump_root / source.relative).resolve()
        if not directory.is_dir():
            if source.required:
                raise SystemExit(f"required source missing: {directory}")
            print(f"  skipping absent optional source {source.prefix} ({directory})")
            continue
        for path in sorted(directory.glob(source.pattern)):
            if source.prefix == "params" and path.name not in PARAM_ALLOWLIST:
                continue
            data = path.read_bytes()
            raw_total += len(data)
            db.execute("INSERT INTO files VALUES (?,?,?,?)",
                       (f"{source.prefix}/{path.name}", hashlib.sha256(data).hexdigest(),
                        len(data), zlib.compress(data, 9)))
            packed += 1
        print(f"  {source.prefix}: packed from {directory}")

    for key, value in (("schema_version", str(SCHEMA_VERSION)),
                       ("serial", "CUSA03173"), ("app_version", "01.09"),
                       ("file_count", str(packed)), ("raw_bytes", str(raw_total))):
        db.execute("INSERT INTO meta VALUES (?,?)", (key, value))
    db.commit()
    db.execute("VACUUM")
    db.close()
    print(f"packed {packed} files, {raw_total/1e6:.1f} MB raw -> "
          f"{bundle.stat().st_size/1e6:.1f} MB at {bundle}")
    return 0


def extract(bundle: Path, target: Path) -> int:
    db = connect(bundle)
    count = 0
    try:
        for path, sha, size, blob in db.execute("SELECT path, sha256, size, blob FROM files"):
            data = zlib.decompress(blob)
            if hashlib.sha256(data).hexdigest() != sha or len(data) != size:
                raise SystemExit(f"{path}: bundle content does not match its recorded digest")
            out = target / path
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data)
            count += 1
    finally:
        db.close()
    print(f"extracted {count} files to {target}")
    return 0


# Legacy private-corpus comparison helper. Player builds never use this redirect.
_DEFAULT_BUNDLE_REDIRECT: Path | None = None


def redirect_default_bundle(container: Path | None) -> None:
    """Serve reads addressed to :data:`DEFAULT_BUNDLE` from ``container``.

    Legacy comparison tests read through module-level ``BUNDLE`` constants.
    This private research helper redirects
    exactly those reads to a slim container in the same schema
    (``tools/build_standalone_enemy_data.py`` writes it). Reads naming any other
    bundle path are never redirected, and a path missing from the container
    fails closed exactly as a path missing from the bundle does.
    """
    global _DEFAULT_BUNDLE_REDIRECT
    if container is None:
        _DEFAULT_BUNDLE_REDIRECT = None
        return
    container = Path(container).resolve()
    if not container.is_file():
        raise SystemExit(f"no slim input container at {container}")
    _DEFAULT_BUNDLE_REDIRECT = container


def _effective_bundle(bundle: Path) -> Path:
    redirect = _DEFAULT_BUNDLE_REDIRECT
    if redirect is not None and Path(bundle).resolve() == DEFAULT_BUNDLE.resolve():
        return redirect
    return bundle


def read_blob(bundle: Path, path: str) -> bytes:
    """Return one bundled input without extracting the whole bundle.

    ``--extract`` costs about 148 MB of disk and most callers want one file, so
    tools and tests that read a single input go through here instead.
    """
    bundle = _effective_bundle(bundle)
    db = connect(bundle)
    row = db.execute("SELECT blob FROM files WHERE path = ?", (path,)).fetchone()
    db.close()
    if row is None:
        raise SystemExit(f"{path} is not in the bundle; --list to see what is")
    return zlib.decompress(row[0])


def read_prefix(bundle: Path, prefix: str) -> dict[str, bytes]:
    """Every bundled input whose path starts with ``prefix``, decompressed."""
    bundle = _effective_bundle(bundle)
    db = connect(bundle)
    rows = db.execute(
        "SELECT path, blob FROM files WHERE path LIKE ? ORDER BY path", (prefix + "%",)
    ).fetchall()
    db.close()
    return {path: zlib.decompress(blob) for path, blob in rows}


def get(bundle: Path, path: str) -> int:
    sys.stdout.buffer.write(read_blob(bundle, path))
    return 0


def listing(bundle: Path) -> int:
    db = connect(bundle)
    for key, value in db.execute("SELECT key, value FROM meta ORDER BY key"):
        print(f"# {key}: {value}")
    for path, sha, size in db.execute("SELECT path, sha256, size FROM files ORDER BY path"):
        print(f"{sha[:12]}  {size:>10}  {path}")
    db.close()
    return 0


def verify(bundle: Path) -> int:
    db = connect(bundle)
    bad = 0
    for path, sha, size, blob in db.execute("SELECT path, sha256, size, blob FROM files"):
        data = zlib.decompress(blob)
        if hashlib.sha256(data).hexdigest() != sha or len(data) != size:
            print(f"CORRUPT {path}", file=sys.stderr)
            bad += 1
    db.close()
    print("bundle verified" if not bad else f"{bad} corrupt entries")
    return 1 if bad else 0


# CSV filenames the tools WRITE or name for other reasons. They are not param
# tables, so requiring the bundle to carry them would be a false alarm - and a
# gate that cries wolf gets its exclusion list widened until it means nothing.
# Keep this short, and only for names that are demonstrably not dump inputs.
NON_PARAM_CSVS = {
    "intersection.csv",     # written by tools/event_flag_session.ps1
    "candidates.csv",       # written by tools/compare_event_snapshots.ps1
    # "bloodborne-checks.csv", the file tools/build_check_browser.py's page hands
    # the player on Export CSV. The scan below sees it as "checks.csv" because a
    # hyphen ends the match; it is an output of a tool, never a dump input.
    "checks.csv",
}


def referenced_csvs() -> set[str]:
    """Every param `*.csv` named in tools/, which is what the bundle must cover."""
    import re
    names: set[str] = set()
    for path in sorted((REPO / "tools").rglob("*.py")):
        if path.name == Path(__file__).name:
            continue
        names |= set(re.findall(r"([A-Za-z_]+\.csv)(?![A-Za-z0-9_])", path.read_text(encoding="utf-8")))
    return names - NON_PARAM_CSVS


def check_coverage(bundle: Path) -> int:
    db = connect(bundle)
    have = {path.split("/", 1)[1] for (path,) in db.execute("SELECT path FROM files")}
    db.close()
    missing = sorted(referenced_csvs() - have)
    if missing:
        print("GATE FAILED: tools read params the bundle does not carry: "
              + ", ".join(missing), file=sys.stderr)
        print("Add them to PARAM_ALLOWLIST and rebuild the bundle from the dump.",
              file=sys.stderr)
        return 1
    print(f"coverage ok: every referenced csv ({len(referenced_csvs())}) is in the bundle")
    return 0


def check_esd_coverage(bundle: Path) -> int:
    """Require the complete Bloodborne talk corpus when doing ESD award work."""
    db = connect(bundle)
    rows = db.execute(
        "SELECT path, size FROM files WHERE path LIKE 'talk/%' ORDER BY path"
    ).fetchall()
    db.close()
    nonempty = [path for path, size in rows if size > 0]
    if not nonempty:
        print("GATE FAILED: bundle has no talk/*.py corpus; rebuild it from the dump ",
              "before making ESD award or suppression claims", file=sys.stderr)
        return 1
    print(f"ESD coverage ok: {len(nonempty)} non-empty talk scripts")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--bundle", type=Path, default=DEFAULT_BUNDLE)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--build", type=Path, metavar="DUMP_ROOT")
    action.add_argument("--extract", type=Path, metavar="DIR")
    action.add_argument("--get", metavar="PATH")
    action.add_argument("--list", action="store_true")
    action.add_argument("--verify", action="store_true")
    action.add_argument("--check-coverage", action="store_true")
    action.add_argument("--check-esd-coverage", action="store_true")
    args = parser.parse_args(argv)

    if not args.build and not args.bundle.is_file():
        parser.error(f"no bundle at {args.bundle}; restore verified private inputs "
                     "or use --build <dump-root>")

    if args.build:
        return build(args.build, args.bundle)
    if args.extract:
        return extract(args.bundle, args.extract)
    if args.get:
        return get(args.bundle, args.get)
    if args.list:
        return listing(args.bundle)
    if args.verify:
        return verify(args.bundle)
    if args.check_esd_coverage:
        return check_esd_coverage(args.bundle)
    return check_coverage(args.bundle)


if __name__ == "__main__":
    raise SystemExit(main())
