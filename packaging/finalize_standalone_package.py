#!/usr/bin/env python3
"""Refresh the standalone package manifest, then archive and checksum it.

``build_standalone.ps1`` writes ``package-manifest.json`` with the SHA-256 of
every file. A release then Authenticode-signs the first-party executables,
which changes their bytes, so the manifest must be refreshed before the ZIP
that is hashed, attested and published is created. This step:

1. re-inventories the package and refuses any added or removed file, and any
   changed file that is not one of the declared signed executables -- signing
   may change exactly those bytes and nothing else;
2. with ``--signed``, requires every declared executable to have changed
   (a "signed" file whose bytes are unchanged was not signed) and records the
   list as ``signed_executables``;
3. rewrites the manifest's ``files`` with the shipped bytes;
4. writes ``<archive>.zip`` (one top-level ``BloodborneStandaloneRandomizer``
   folder, as ``Compress-Archive`` produced before) and ``<archive>.zip.sha256``
   in ``sha256sum`` format, then re-reads the ZIP and checks every member.

Signature *validity* is checked by the release workflow with
``Get-AuthenticodeSignature`` before this runs; this script only binds bytes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import Path, PurePosixPath
from typing import Iterable, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parent))
from distribution_audit import require_clean

MANIFEST_NAME = "package-manifest.json"
MANIFEST_FORMAT = "bb-standalone-package-v1"
PACKAGE_DIRECTORY = "BloodborneStandaloneRandomizer"
ARCHIVE_STEM = "BloodborneStandaloneRandomizer"
PLATFORM = "win-x64"
DEV_VERSION = "dev"


def archive_name(product_version: str) -> str:
    return f"{ARCHIVE_STEM}-{product_version}-{PLATFORM}.zip"


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inventory(package: Path) -> dict[str, dict[str, object]]:
    records = {}
    for path in sorted(package.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"package contains a symbolic link: {path}")
        if not path.is_file():
            continue
        relative = path.relative_to(package).as_posix()
        if relative == MANIFEST_NAME:
            continue
        records[relative] = {"path": relative, "size": path.stat().st_size,
                             "sha256": _digest(path)}
    return records


def _normalize(paths: Iterable[str]) -> list[str]:
    result = []
    for raw in paths:
        relative = PurePosixPath(raw.replace("\\", "/"))
        if relative.is_absolute() or ".." in relative.parts or not relative.parts:
            raise ValueError(f"signed path must be relative to the package: {raw}")
        result.append(relative.as_posix())
    return sorted(set(result))


def refresh_manifest(package: Path, signed: Sequence[str] = ()) -> dict[str, object]:
    require_clean(package)
    manifest_path = package / MANIFEST_NAME
    manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    if manifest.get("format") != MANIFEST_FORMAT:
        raise ValueError(f"{manifest_path} is not a {MANIFEST_FORMAT} manifest")
    built = {row["path"]: row for row in manifest.get("files", [])}
    current = inventory(package)
    added = sorted(set(current) - set(built))
    removed = sorted(set(built) - set(current))
    if added or removed:
        raise ValueError(
            "package files changed after the build: "
            + ", ".join([f"+{path}" for path in added] + [f"-{path}" for path in removed])
        )
    declared = _normalize(signed)
    missing = [path for path in declared if path not in current]
    if missing:
        raise ValueError("declared signed executables are missing: " + ", ".join(missing))
    changed = sorted(path for path in current if current[path]["sha256"] != built[path]["sha256"])
    unexpected = [path for path in changed if path not in declared]
    if unexpected:
        raise ValueError("files changed after the build that were not signed: "
                         + ", ".join(unexpected))
    unsigned = [path for path in declared if path not in changed]
    if unsigned:
        raise ValueError("declared signed executables are byte-identical to the build: "
                         + ", ".join(unsigned))
    manifest["files"] = [current[path] for path in sorted(current)]
    manifest["signed_executables"] = declared
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8",
                             newline="\n")
    return manifest


def write_archive(package: Path, destination: Path) -> Path:
    if destination.resolve().is_relative_to(package.resolve()):
        raise ValueError("the archive must be written outside the package")
    if destination.exists():
        destination.unlink()
    files = sorted(path for path in package.rglob("*") if path.is_file())
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED,
                         compresslevel=9) as archive:
        for path in files:
            archive.write(path, f"{PACKAGE_DIRECTORY}/{path.relative_to(package).as_posix()}")
    with zipfile.ZipFile(destination) as archive:
        bad = archive.testzip()
        if bad is not None:
            raise ValueError(f"archive member failed its CRC check: {bad}")
        names = sorted(archive.namelist())
        expected = sorted(f"{PACKAGE_DIRECTORY}/{path.relative_to(package).as_posix()}"
                          for path in files)
        if names != expected:
            raise ValueError("archive members differ from the package")
        for path in files:
            member = f"{PACKAGE_DIRECTORY}/{path.relative_to(package).as_posix()}"
            if hashlib.sha256(archive.read(member)).hexdigest() != _digest(path):
                raise ValueError(f"archive member differs from the package: {member}")
    return destination


def write_checksum(archive: Path) -> Path:
    checksum = archive.with_name(archive.name + ".sha256")
    checksum.write_text(f"{_digest(archive)}  {archive.name}\n", encoding="ascii", newline="\n")
    return checksum


def finalize(package: Path, output_dir: Path, signed: Sequence[str] = ()) -> dict[str, object]:
    package = package.resolve()
    if package.name != PACKAGE_DIRECTORY:
        raise ValueError(f"package directory must be named {PACKAGE_DIRECTORY}: {package}")
    manifest = refresh_manifest(package, signed)
    version = manifest.get("product_version") or DEV_VERSION
    if not isinstance(version, str) or not version or any(c in version for c in "/\\ "):
        raise ValueError(f"manifest product_version is not usable in a file name: {version!r}")
    output_dir.mkdir(parents=True, exist_ok=True)
    archive = write_archive(package, output_dir.resolve() / archive_name(version))
    checksum = write_checksum(archive)
    return {
        "archive": str(archive),
        "checksum": str(checksum),
        "sha256": _digest(archive),
        "product_version": version,
        "files": len(manifest["files"]),
        "signed_executables": manifest["signed_executables"],
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--signed", action="append", default=[], metavar="RELATIVE_PATH",
                        help="an executable signed after the build (repeat for each)")
    args = parser.parse_args(argv)
    try:
        result = finalize(args.package, args.output_dir, args.signed)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
