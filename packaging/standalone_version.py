#!/usr/bin/env python3
"""Validate a standalone randomizer release version and stamp its metadata.

The standalone randomizer is versioned independently of the Archipelago
product. Its tags are ``standalone-vX.Y.Z`` (a release) and
``standalone-vX.Y.Z-rc.N`` (a release candidate). The Archipelago product's
tags are ``v*`` (``v0.2.0.9``, ``v0.1.0-beta.5``); ``packaging/version_metadata.py``
owns those. The two never overlap:

* this module accepts only ``standalone-vX.Y.Z[-rc.N]`` or the bare
  ``X.Y.Z[-rc.N]`` and refuses anything that starts with ``v`` -- so an
  Archipelago tag can never be stamped into a standalone package;
* ``standalone-v...`` does not match the ``v*`` glob that triggers
  ``.github/workflows/release.yaml`` (and that workflow also refuses a tag not
  starting with ``v``), so a standalone tag never builds an Archipelago release.

``--output DIR`` writes:

``standalone-version.json``
    ``{"product_version": "1.0.0"}`` -- the seam
    ``tools/bb_standalone_app/version.py`` reads at the frozen app's root.
``version-metadata.json``
    everything ``build_standalone.ps1`` stamps into the native writers, the
    package manifest and the archive name.
``console-version.txt`` / ``gui-version.txt``
    PyInstaller ``--version-file`` resources for the two executables.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

PRODUCT_NAME = "Bloodborne Standalone Randomizer"
PUBLISHER = "4laric"
COPYRIGHT = "Copyright (c) 2026 4laric"
TAG_PREFIX = "standalone-v"
ARCHIVE_STEM = "BloodborneStandaloneRandomizer"
PLATFORM = "win-x64"
DEV_VERSION = "dev"
METADATA_FORMAT = "bb-standalone-version-metadata-v1"

_NUMBER = r"(?:0|[1-9]\d*)"
_VERSION = re.compile(
    rf"(?P<major>{_NUMBER})\.(?P<minor>{_NUMBER})\.(?P<patch>{_NUMBER})"
    rf"(?:-rc\.(?P<rc>[1-9]\d*))?"
)

# The executables built from packaging/standalone_entry.py, with the
# Windows FileDescription each carries.
EXECUTABLES = {
    "console-version.txt": ("Bloodborne Standalone Randomizer", "BloodborneRandomizer.exe"),
    "gui-version.txt": ("Bloodborne Standalone Randomizer (desktop app)",
                        "BloodborneRandomizerGUI.exe"),
}
# The self-contained native writers and their FileDescription. The Windows
# OriginalFilename of a .NET single-file publish is the assembly's DLL name.
NATIVE_WRITERS = {
    "BBStandaloneItemWriter.exe": ("Bloodborne Standalone Item Writer", "BBSuppressionWriter.dll"),
    "BBStandaloneEnemyWriter.exe": ("Bloodborne Standalone Enemy Writer", "BBEnemizerWriter.dll"),
}


@dataclass(frozen=True)
class StandaloneVersion:
    product_version: str
    tag: str
    file_version_tuple: tuple[int, int, int, int]
    prerelease: bool

    @property
    def file_version(self) -> str:
        return ".".join(str(part) for part in self.file_version_tuple)

    @property
    def archive_name(self) -> str:
        return archive_name(self.product_version)


def archive_name(product_version: str) -> str:
    return f"{ARCHIVE_STEM}-{product_version}-{PLATFORM}.zip"


def parse(raw: str) -> StandaloneVersion:
    """Parse ``standalone-vX.Y.Z[-rc.N]`` or ``X.Y.Z[-rc.N]``.

    Archipelago-shaped values (``v0.2.0.9``, ``v1.0.0``, ``v0.1.0-beta.5``)
    and every other prerelease form are refused.
    """
    value = raw.strip()
    if value.startswith(TAG_PREFIX):
        bare = value[len(TAG_PREFIX):]
    elif value[:1].lower() == "v":
        raise ValueError(
            f"{raw!r} looks like an Archipelago release tag; standalone releases "
            f"are tagged {TAG_PREFIX}X.Y.Z or {TAG_PREFIX}X.Y.Z-rc.N"
        )
    else:
        bare = value
    match = _VERSION.fullmatch(bare)
    if match is None:
        raise ValueError(
            f"{raw!r} is not a standalone release version; use X.Y.Z or X.Y.Z-rc.N "
            f"(tag {TAG_PREFIX}X.Y.Z or {TAG_PREFIX}X.Y.Z-rc.N)"
        )
    numbers = tuple(int(match.group(name)) for name in ("major", "minor", "patch"))
    candidate = int(match.group("rc") or 0)
    numeric = (*numbers, candidate)
    if any(part > 65535 for part in numeric):
        raise ValueError("Windows file-version components must be between 0 and 65535")
    return StandaloneVersion(
        product_version=bare,
        tag=TAG_PREFIX + bare,
        file_version_tuple=numeric,  # type: ignore[arg-type]
        prerelease=match.group("rc") is not None,
    )


def pyinstaller_version_text(version: StandaloneVersion, *, description: str,
                             original_filename: str) -> str:
    """A PyInstaller ``--version-file`` (VSVersionInfo) for one executable."""
    flags = "0x2" if version.prerelease else "0x0"
    strings = {
        "CompanyName": PUBLISHER,
        "FileDescription": description,
        "FileVersion": version.file_version,
        "InternalName": original_filename,
        "LegalCopyright": COPYRIGHT,
        "OriginalFilename": original_filename,
        "ProductName": PRODUCT_NAME,
        "ProductVersion": version.product_version,
    }
    rows = ",\n".join(
        f"          StringStruct({key!r}, {value!r})" for key, value in strings.items()
    )
    return (
        "# UTF-8\n"
        "VSVersionInfo(\n"
        "  ffi=FixedFileInfo(\n"
        f"    filevers={version.file_version_tuple!r},\n"
        f"    prodvers={version.file_version_tuple!r},\n"
        "    mask=0x3f,\n"
        f"    flags={flags},\n"
        "    OS=0x40004,\n"
        "    fileType=0x1,\n"
        "    subtype=0x0,\n"
        "    date=(0, 0)\n"
        "  ),\n"
        "  kids=[\n"
        "    StringFileInfo([\n"
        "      StringTable('040904B0', [\n"
        f"{rows}\n"
        "      ])\n"
        "    ]),\n"
        "    VarFileInfo([VarStruct('Translation', [1033, 1200])])\n"
        "  ]\n"
        ")\n"
    )


def metadata(version: StandaloneVersion) -> dict[str, object]:
    return {
        "format": METADATA_FORMAT,
        "product_name": PRODUCT_NAME,
        "publisher": PUBLISHER,
        "copyright": COPYRIGHT,
        "product_version": version.product_version,
        "release_tag": version.tag,
        "file_version": version.file_version,
        "file_version_tuple": list(version.file_version_tuple),
        "prerelease": version.prerelease,
        "archive_name": version.archive_name,
        "executables": {
            filename: {"description": description, "original_filename": filename}
            for description, filename in EXECUTABLES.values()
        },
        "native_writers": {
            name: {"description": description, "original_filename": original}
            for name, (description, original) in NATIVE_WRITERS.items()
        },
    }


def write(output: Path, raw: str) -> dict[str, object]:
    version = parse(raw)
    output.mkdir(parents=True, exist_ok=True)
    for name, (description, filename) in EXECUTABLES.items():
        (output / name).write_text(
            pyinstaller_version_text(version, description=description,
                                     original_filename=filename),
            encoding="utf-8", newline="\n",
        )
    (output / "standalone-version.json").write_text(
        json.dumps({"product_version": version.product_version}, indent=2) + "\n",
        encoding="utf-8", newline="\n",
    )
    result = metadata(version)
    (output / "version-metadata.json").write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n",
    )
    return result


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--release-version", required=True,
                        help="standalone-vX.Y.Z[-rc.N] or X.Y.Z[-rc.N]")
    parser.add_argument("--output", type=Path,
                        help="directory for the stamped files (omit to validate only)")
    args = parser.parse_args(argv)
    try:
        result = write(args.output, args.release_version) if args.output else metadata(
            parse(args.release_version))
    except ValueError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
