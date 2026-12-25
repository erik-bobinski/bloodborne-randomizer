"""Freeze this modified randomizer for the desktop app, reusing the release's native writers.

    python packaging/build_patched.py <extracted official release> <new output folder> <version>

The two native writers are copied unchanged from the official signed package, so no .NET build
is needed. The options mirror packaging/build_standalone.ps1 for the console program only.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
EXCLUDED = ("BaseClasses", "Options", "worlds.AutoWorld", "worlds.Files", "worlds.LauncherComponents",
            "worlds.bloodborne.client", "bb_launcher", "CommonClient", "MultiServer", "NetUtils")
TRANCHES = ("contracts", "spawns", "chara", "wakeup", "scripted")


def data_files() -> list[tuple[Path, str]]:
    files = [(REPO / "tools/bb_standalone/award_targets.json", "tools/bb_standalone"),
             (REPO / "research/enemizer/enemy_tags.json", "research/enemizer"),
             (REPO / "research/enemizer/slot_policy.json", "research/enemizer")]
    files += [(REPO / f"research/enemizer/release_{name}.json", "research/enemizer") for name in TRANCHES]
    files += [(path, "tools/bb_enhancements")
              for path in sorted((REPO / "tools/bb_enhancements").glob("*.json"))]
    files += [(path, "worlds/bloodborne") for path in sorted((REPO / "worlds/bloodborne").iterdir())
              if path.suffix in (".tsv", ".json")]
    files += [(path, "tools/bb_enemizer") for path in sorted((REPO / "tools/bb_enemizer").glob("*.json"))
              if path.name != "native_event_catalog.json"]
    return files


def missing_modules(program: Path) -> set[str]:
    """The boss and enemy modules, some of which are only imported by name, that were left out."""
    from PyInstaller.archive.readers import CArchiveReader

    archive = CArchiveReader(str(program))
    names = next(name for name in archive.toc if name.startswith("PYZ"))
    wanted = {f"tools.bb_enemizer.{path.stem}" for path in (REPO / "tools/bb_enemizer").glob("*.py")
              if path.stem != "__init__"}
    return wanted - set(archive.open_embedded_archive(names).toc)


def main() -> int:
    release, output, version = Path(sys.argv[1]), Path(sys.argv[2]).resolve(), sys.argv[3]
    if output.exists():
        raise SystemExit(f"output already exists: {output}")
    with tempfile.TemporaryDirectory(prefix="bb-freeze-") as folder:
        work = Path(folder)
        stamp = work / "standalone-version.json"
        stamp.write_text(json.dumps({"product_version": version}), encoding="utf-8")
        command = [sys.executable, str(REPO / "packaging/run_pyinstaller.py"), "--noconfirm", "--clean",
                   "--console", "--onedir", "--name", "BloodborneRandomizer", "--paths", str(REPO),
                   "--collect-submodules", "tools.bb_enemizer", "--hidden-import", "tools.bbhost_compat",
                   "--distpath", str(work / "dist"), "--workpath", str(work / "build"),
                   "--specpath", str(work), "--log-level", "WARN"]
        for name in EXCLUDED:
            command += ["--exclude-module", name]
        for path, target in [*data_files(), (stamp, ".")]:
            command += ["--add-data", f"{path};{target}"]
        # PyInstaller only finds a package's modules when it can import the package itself.
        path = os.pathsep.join([str(REPO), *filter(None, [os.environ.get("PYTHONPATH")])])
        subprocess.run([*command, str(REPO / "packaging/standalone_entry.py")], check=True,
                       cwd=REPO, env={**os.environ, "PYTHONPATH": path})
        missing = missing_modules(work / "dist/BloodborneRandomizer/BloodborneRandomizer.exe")
        if missing:
            raise SystemExit("the packaged program lacks " + ", ".join(sorted(missing)))
        shutil.copytree(work / "dist/BloodborneRandomizer", output)
    (output / "tools").mkdir()
    for name in ("BBStandaloneEnemyWriter.exe", "BBStandaloneItemWriter.exe"):
        shutil.copy2(release / "tools" / name, output / "tools" / name)
    for name in ("LICENSE.txt", "LICENSING.md"):
        shutil.copy2(release / name, output / name)
    shutil.copytree(release / "licenses", output / "licenses")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
