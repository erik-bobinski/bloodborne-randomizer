"""The seeds a player has made for BBPort: see them, switch between them, or play without one.

BBPort loads every folder in its mods folder. A seed is therefore switched off by moving it to a
folder beside that one, and on by moving it back. Nothing else in the mods folder is touched, and
the game's own files are never involved.

While a seed is on, one small patch file sits in BBPort's patches folder (see ``PATCH``).
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from .install import SetupError, resolve_bbport_mods_folder

OFF_FOLDER = "Randomizer seeds (off)"
# Seeds made before 0.1.8 say Standalone.
PACKAGE = re.compile(r"Bloodborne-(?:Randomizer|Standalone)-(?P<seed>.+)-[0-9a-f]{12}")
BBPORT_PROGRAMS = ("bloodborne.exe", "bb-probe.exe", "bb-probe-seamless.exe")
CREATE_NO_WINDOW = 0x08000000
# 1. The game unpacks an area's files one after the other into 48 MiB, of which 32.5 can be used. A
# larger file goes to a second place that other things use too; without a large enough free piece
# there the loading screen stays for good. The areas' effect files take up to 42 MiB in a seed (19 in
# the original game), so the first place gets 112 MiB: one number in the program's table of heap
# sizes (image offset 0x4736e78).
# 2. The character creation screen dresses a hidden copy of the figure when an origin is picked, but
# only swaps it in when the face data changed. This makes picking an origin (0x1b96910 in the 1.09
# program) also count up a byte of the face data that nothing reads, in place of cleaning up an
# object that has nothing to clean up: inc byte ptr [rbx+0x51b]; jmp past it.
PATCH_FILE = "Bloodborne Randomizer.xml"
PATCH = """<?xml version="1.0" encoding="utf-8"?>
<Patch>
    <TitleID>
        <ID>CUSA03173</ID>
        <ID>CUSA00900</ID>
    </TitleID>
    <Metadata Title="Bloodborne" Name="Bloodborne Randomizer" Note="Needed while a randomizer seed is on: room to load its larger files, and each origin's clothes in character creation. The randomizer adds and removes this file." Author="Bloodborne Randomizer" PatchVer="1.0" AppVer="01.09" AppElf="eboot.bin" isEnabled="true">
        <PatchList>
            <Line Type="bytes" Address="0x04b36e78" Value="0000000700000000"/>
            <Line Type="bytes" Address="0x01f969a2" Value="fe831b050000eb1b90"/>
        </PatchList>
    </Metadata>
</Patch>
"""


def bbport_is_open() -> bool:
    if os.name != "nt":
        return False
    listing = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                             creationflags=CREATE_NO_WINDOW, check=False).stdout.lower()
    return any(f'"{program}"' in listing for program in BBPORT_PROGRAMS)


def require_closed() -> None:
    if bbport_is_open():
        raise SetupError("Close Bloodborne and BBPort first, then try again.")


def _folders(root: Path) -> list[Path]:
    if not root.is_dir() or root.is_symlink():
        return []
    return [path for path in sorted(root.iterdir()) if path.is_dir() and not path.is_symlink()]


def _files(folder: Path) -> set[str]:
    root = folder / "dvdroot_ps4" if (folder / "dvdroot_ps4").is_dir() else folder
    return {path.relative_to(root).as_posix().casefold() for path in root.rglob("*") if path.is_file()}


def _move(folder: Path, target: Path) -> None:
    """Rename a folder. Windows refuses while a virus scanner still reads a file in it, so try again."""
    for wait in (0.1, 0.3, 0.6, 1.0, None):
        try:
            folder.rename(target)
            return
        except PermissionError:
            if wait is None:
                raise
            time.sleep(wait)


class Library:
    def __init__(self, mods: str | Path) -> None:
        self.mods = resolve_bbport_mods_folder(str(mods))
        self.off = self.mods.with_name(OFF_FOLDER)

    def _switched_off_in_bbport(self) -> set[str]:
        try:
            value = json.loads(self.mods.with_name("mods.json").read_text(encoding="utf-8"))
            return {name for name in value.get("disabled", []) if isinstance(name, str)}
        except (OSError, ValueError, AttributeError):
            return set()

    def _seeds(self) -> dict[str, Path]:
        """Package name -> folder. The copy in the mods folder wins over a stored one."""
        return {path.name: path for root in (self.off, self.mods) for path in _folders(root)
                if PACKAGE.fullmatch(path.name) and (path / "dvdroot_ps4").is_dir()}

    def _with_add_ons(self, name: str, root: Path) -> list[Path]:
        """A seed's folder and any add-on named for it, such as ``Extra - MYSEED``."""
        suffix = f" - {PACKAGE.fullmatch(name)['seed']}"
        return [path for path in _folders(root) if path.name == name or path.name.endswith(suffix)]

    def describe(self) -> dict[str, Any]:
        disabled = self._switched_off_in_bbport()
        seeds = [{"name": name, "seed": PACKAGE.fullmatch(name)["seed"],
                  "active": path.parent == self.mods, "off_in_bbport": name in disabled,
                  "made": int(path.stat().st_mtime)}
                 for name, path in self._seeds().items()]
        seeds.sort(key=lambda row: (-row["made"], row["name"]))
        conflicts: list[str] = []
        active = [row["name"] for row in seeds if row["active"]]
        if active:
            own = {path for name in active for path in self._with_add_ons(name, self.mods)}
            files = set().union(*(_files(path) for path in own))
            conflicts = [path.name for path in _folders(self.mods)
                         if path not in own and path.name not in disabled and files & _files(path)]
        return {"seeds": seeds, "conflicts": conflicts}

    def match_patch(self) -> None:
        """Keep this version's patch file while a seed is on, and only then."""
        folder = self.mods.with_name("patches")
        with contextlib.suppress(OSError):
            if not any(path.parent == self.mods for path in self._seeds().values()):
                (folder / PATCH_FILE).unlink(missing_ok=True)
            elif folder.is_dir():
                (folder / PATCH_FILE).write_text(PATCH, encoding="utf-8")

    def use(self, name: str | None) -> list[str]:
        """Switch on one seed and every other off; ``None`` plays the original game."""
        seeds = self._seeds()
        if name is not None and name not in seeds:
            raise SetupError("That seed is no longer there.")
        moves = [(path, self.off) for other, folder in seeds.items()
                 if other != name and folder.parent == self.mods
                 for path in self._with_add_ons(other, self.mods)]
        turned_off = sorted({path.name for path, _to in moves if PACKAGE.fullmatch(path.name)})
        if name is not None:
            moves += [(path, self.mods) for path in self._with_add_ons(name, self.off)
                      if not (self.mods / path.name).exists()]
        if moves:
            require_closed()
        done: list[tuple[Path, Path]] = []
        try:
            for path, destination in moves:
                destination.mkdir(exist_ok=True)
                target = destination / path.name
                if target.exists():
                    # The same package name means the same build, so one copy is enough.
                    shutil.rmtree(target)
                _move(path, target)
                done.append((path, target))
        except OSError as error:
            for path, target in reversed(done):
                _move(target, path)
            raise SetupError("The seed's files are in use, so nothing was changed. "
                             "Close BBPort and try again.") from error
        self.match_patch()
        return turned_off

    def remove(self, name: str) -> None:
        if name not in self._seeds():
            raise SetupError("That seed is no longer there.")
        require_closed()
        for root in (self.mods, self.off):
            for path in self._with_add_ons(name, root):
                shutil.rmtree(path)
        self.match_patch()
        if self.off.is_dir() and not any(self.off.iterdir()):
            self.off.rmdir()
