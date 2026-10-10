#!/usr/bin/env python3
"""Add a windowed twin executable to a PyInstaller onedir distribution.

``build_standalone.ps1`` freezes ``standalone_entry.py`` twice with identical
analysis inputs: once with the console bootloader and once with the windowed
one.  In onedir mode each executable carries only its bootloader and
entry-point archive; the Python runtime, extension modules and data live in
the shared contents directory.  This script proves the two contents
directories are equivalent, then copies the windowed executable next to the
console one so both share a single runtime.  Any difference is a hard error.

``base_library.zip`` is compared by member names and contents because
PyInstaller writes its members with fixed timestamps but not in a fixed order.
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
import zipfile
from pathlib import Path
from typing import Sequence

CONTENTS_DIRECTORY = "_internal"
ORDER_INSENSITIVE_ZIPS = frozenset({"base_library.zip"})


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _zip_members(path: Path) -> dict[str, str]:
    with zipfile.ZipFile(path) as archive:
        return {
            info.filename: hashlib.sha256(archive.read(info)).hexdigest()
            for info in archive.infolist()
        }


def _tree(root: Path) -> dict[str, Path]:
    return {
        path.relative_to(root).as_posix(): path
        for path in root.rglob("*")
        if path.is_file()
    }


def contents_differences(left: Path, right: Path) -> list[str]:
    """Relative paths whose presence or bytes differ between two contents dirs."""
    left_files, right_files = _tree(left), _tree(right)
    differences = sorted(set(left_files) ^ set(right_files))
    for relative in sorted(set(left_files) & set(right_files)):
        a, b = left_files[relative], right_files[relative]
        if Path(relative).name in ORDER_INSENSITIVE_ZIPS and "/" not in relative:
            same = _zip_members(a) == _zip_members(b)
        else:
            same = a.stat().st_size == b.stat().st_size and _digest(a) == _digest(b)
        if not same:
            differences.append(relative)
    return differences


def merge(console_dist: Path, windowed_dist: Path, executable: str) -> Path:
    console_contents = console_dist / CONTENTS_DIRECTORY
    windowed_contents = windowed_dist / CONTENTS_DIRECTORY
    for directory in (console_contents, windowed_contents):
        if not directory.is_dir():
            raise ValueError(f"missing onedir contents directory: {directory}")
    source = windowed_dist / executable
    target = console_dist / executable
    if not source.is_file():
        raise ValueError(f"windowed build did not produce {source}")
    if target.exists():
        raise ValueError(f"refusing to overwrite {target}")
    differences = contents_differences(console_contents, windowed_contents)
    if differences:
        raise ValueError(
            "console and windowed builds do not share an identical runtime: "
            + ", ".join(differences[:20])
        )
    shutil.copy2(source, target)
    return target


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--console-dist", type=Path, required=True)
    parser.add_argument("--windowed-dist", type=Path, required=True)
    parser.add_argument("--executable", required=True)
    args = parser.parse_args(argv)
    try:
        target = merge(args.console_dist, args.windowed_dist, args.executable)
    except (OSError, ValueError, zipfile.BadZipFile) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    print(f"Added windowed twin {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
