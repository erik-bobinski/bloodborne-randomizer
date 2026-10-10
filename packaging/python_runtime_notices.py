"""Preserve available notices from the exact Windows Python build environment.

This covers CPython, the PyInstaller bootloader/runtime exception, and Tk.
It is not a complete audit of native libraries collected by PyInstaller.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
from pathlib import Path
import sys


def collect_pinned(package: Path, source: Path, versions: dict[str, str]) -> None:
    raw_manifest = (source / "provenance.json").read_bytes()
    manifest = json.loads(raw_manifest)
    if manifest.get("format") != "bb-pinned-runtime-notices-v1":
        raise ValueError("Unknown pinned runtime notice format")
    contents = {}
    found = set()
    for component in manifest["components"]:
        name = component["component"]
        if name in found or versions.get(name) != component["version"]:
            raise ValueError(f"Runtime notice version needs review: {name}")
        found.add(name)
        if not component["notices"]:
            raise ValueError(f"Runtime dependency has no notice files: {name}")
        for notice in component["notices"]:
            relative = Path(notice["path"])
            if relative.is_absolute() or ".." in relative.parts:
                raise ValueError("Unsafe notice path")
            raw = (source / relative).read_bytes()
            if hashlib.sha256(raw).hexdigest() != notice["sha256"]:
                raise ValueError(f"Upstream notice bytes changed: {name}")
            contents[relative] = raw
    if found != set(versions):
        raise ValueError("A required runtime dependency has no reviewed notice")
    target = package / "licenses/runtime"
    for relative, raw in contents.items():
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(raw)
    (target / "provenance.json").write_bytes(raw_manifest)


def collect(package: Path, prefix: Path, pyinstaller) -> dict:
    sources = {"CPython-LICENSE.txt": prefix / "LICENSE.txt"}
    copying = [pyinstaller.locate_file(path) for path in pyinstaller.files or ()
               if str(path).replace("\\", "/").endswith("/licenses/COPYING.txt")]
    if len(copying) != 1:
        raise ValueError("Expected exactly one PyInstaller COPYING.txt with its exception")
    sources["PyInstaller-COPYING.txt"] = Path(copying[0])
    tk_notices = sorted((prefix / "tcl").glob("tk*/license.terms"))
    if len(tk_notices) != 1:
        raise ValueError("Expected exactly one Tk runtime license.terms")
    sources["Tk-license.terms"] = tk_notices[0]
    # Read every required notice before writing any package files.
    contents = {name: path.read_bytes() for name, path in sources.items()}
    if any(not raw.strip() for raw in contents.values()):
        raise ValueError("A required runtime notice is empty")
    if b"exception" not in contents["PyInstaller-COPYING.txt"].lower():
        raise ValueError("PyInstaller notice is missing its distribution exception")
    target = package / "licenses/python-runtime"
    target.mkdir(parents=True, exist_ok=True)
    records = []
    for name, raw in contents.items():
        (target / name).write_bytes(raw)
        records.append({"path": name, "sha256": hashlib.sha256(raw).hexdigest()})
    manifest = {
        "format": "bb-python-runtime-notices-v1",
        "scope": "CPython, PyInstaller and Tk notices from this build environment only",
        "python_version": sys.version,
        "pyinstaller_version": pyinstaller.version,
        "notices": records,
        "remaining_audit": "Other frozen dependencies and native runtime libraries require separate provenance and notice review.",
    }
    (target / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", type=Path, required=True)
    args = parser.parse_args()
    import ssl
    import tkinter
    import zlib
    collect_pinned(args.package, Path(__file__).resolve().parents[1] / "licenses/runtime", {
        "OpenSSL": ssl.OPENSSL_VERSION.split()[1], "zlib": zlib.ZLIB_RUNTIME_VERSION,
        "Tcl": str(tkinter.Tcl().call("info", "patchlevel")),
    })
    collect(args.package, Path(sys.base_prefix), importlib.metadata.distribution("pyinstaller"))
    print("Preserved Python runtime notices and verified OpenSSL, zlib and Tcl notice versions")


if __name__ == "__main__":
    main()
