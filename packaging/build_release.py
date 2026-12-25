"""Build the downloadable desktop app: one ZIP and its SHA-256.

    python packaging/build_release.py <extracted official 1.0.1-rc.7 release> <output folder>

Run it with a Python 3.12 that has PyInstaller, and with Rust installed. The result holds the
desktop app, the packaged randomizer, and the notices of everything they include.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
APP = REPO / "app"
TARGET = "x86_64-pc-windows-msvc"
BASE_VERSION = "1.0.1-rc.7"
NOTICE_FILE = re.compile(r"(licen[sc]e|copying|notice|unlicense|copyright)", re.IGNORECASE)


def app_version() -> str:
    return re.search(r'^version = "([^"]+)"', (APP / "Cargo.toml").read_text("utf-8"), re.M)[1]


def shipped_crates() -> list[dict]:
    """The packages compiled into the app, without build tools and tests."""
    data = json.loads(subprocess.run(
        ["cargo", "metadata", "--format-version", "1", "--locked", "--filter-platform", TARGET],
        cwd=APP, check=True, capture_output=True).stdout)
    packages = {package["id"]: package for package in data["packages"]}
    nodes = {node["id"]: node for node in data["resolve"]["nodes"]}
    root = data["resolve"]["root"]
    seen, pending = set(), [root]
    while pending:
        ident = pending.pop()
        if ident not in seen:
            seen.add(ident)
            pending += [dep["pkg"] for dep in nodes[ident]["deps"]
                        if any(kind["kind"] is None for kind in dep["dep_kinds"])]
    return sorted((packages[ident] for ident in seen - {root}), key=lambda p: (p["name"], p["version"]))


def notices(crates: list[dict]) -> str:
    """Each crate's own notice files. Identical texts are printed once."""
    texts: dict[str, list[str]] = {}
    lines = ["Third-party software in Bloodborne Randomizer.exe", "=" * 49, ""]
    for crate in crates:
        label = f"{crate['name']} {crate['version']}"
        lines.append(f"{label}: {crate['license'] or 'see its notice'}"
                     + (f" ({crate['repository']})" if crate["repository"] else ""))
        folder = Path(crate["manifest_path"]).parent
        for path in sorted(folder.iterdir()):
            if path.is_file() and NOTICE_FILE.search(path.name) and path.suffix != ".rs":
                texts.setdefault(path.read_text("utf-8", "replace").strip(), []).append(label)
    for text, labels in texts.items():
        lines += ["", "-" * 78, "For " + ", ".join(dict.fromkeys(labels)) + ":", "", text]
    return "\n".join(lines) + "\n"


def build_app(output: Path) -> None:
    # Keep the builder's folder names out of the program.
    cargo = Path(os.environ.get("CARGO_HOME") or Path.home() / ".cargo")
    rustup = Path(os.environ.get("RUSTUP_HOME") or Path.home() / ".rustup")
    flags = [f"--remap-path-prefix={source}={name}" for source, name in (
        (cargo, "cargo"), (rustup, "rustup"), (REPO, "source"))]
    target = output.parent / "release-target"
    environment = {**os.environ, "CARGO_ENCODED_RUSTFLAGS": "\x1f".join(flags),
                   "CARGO_TARGET_DIR": str(target)}
    subprocess.run(["cargo", "build", "--release", "--locked", *sys.argv[3:]], cwd=APP, check=True,
                   env=environment)
    shutil.copy2(target / "release/bb-randomizer.exe", output / "Bloodborne Randomizer.exe")


def refuse_private_paths(root: Path) -> None:
    home = Path.home().name.encode()
    for path in root.rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            for prefix in (b"Users\\", b"Users/", b"Users\\\\"):
                if prefix + home in data or (prefix + home).decode().encode("utf-16le") in data:
                    raise SystemExit(f"{path.relative_to(root)} contains the builder's home folder")


def main() -> int:
    release, output = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    version = app_version()
    folder = output / "Bloodborne Randomizer"
    archive = output / f"Bloodborne-Randomizer-{version}-windows-x64.zip"
    if folder.exists() or archive.exists():
        raise SystemExit(f"output already exists: {folder}")
    folder.mkdir(parents=True)
    build_app(folder)
    subprocess.run([sys.executable, str(REPO / "packaging/build_patched.py"), str(release),
                    str(folder / "randomizer"), f"{version} (based on {BASE_VERSION})"], check=True)
    shutil.copy2(REPO / "packaging/APP-README.txt", folder / "README.txt")
    (folder / "THIRD-PARTY-NOTICES.txt").write_text(notices(shipped_crates()), encoding="utf-8")
    refuse_private_paths(folder)
    with zipfile.ZipFile(archive, "x", zipfile.ZIP_DEFLATED, compresslevel=9) as bundle:
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                bundle.write(path, path.relative_to(output).as_posix())
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_name(archive.name + ".sha256").write_bytes(f"{digest}  {archive.name}\n".encode())
    print(f"{archive} {archive.stat().st_size / 1e6:.0f} MB {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
