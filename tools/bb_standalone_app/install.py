"""Locate the player's Bloodborne installation and BBLauncher Mods folder.

shadPS4 keeps an installed update in a sibling of the base game folder named
``<game folder>-UPDATE`` (older builds: ``<game folder>-patch``) and reads each
file from the update first, falling back to the base game.  A merged dump that
already contains 1.09 has no such sibling.  This module mirrors that
patch-over-base lookup with the same rules as the Archipelago launcher's
``GameInstall`` (serial, AppVer and at most one update directory), but is a
small reimplementation: the standalone package deliberately excludes
``bb_launcher`` so no Archipelago or network code can ship with it.

Nothing here writes anywhere.
"""
from __future__ import annotations

import os
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Collection, Iterable
from tools.bb_enemizer.boss_sources import CHALICE_DONOR_SERIALS, resolve_chalice_maps

SERIAL = "CUSA03173"
# CUSA00900 1.09 reads byte-identical item, DLC, map, event, AI-script and
# reviewed boss-shuffle inputs to CUSA03173 1.09. Chalice donors use the
# installed region's available donor maps. CUSA00900 is not gameplay tested.
SUPPORTED_SERIALS = (SERIAL, "CUSA00900")
APP_VERSION = "01.09"
DVDROOT = "dvdroot_ps4"
PATCH_SUFFIXES = ("-UPDATE", "-patch")
ACTIVE_MODS_DIR_NAME = "Mods-Active (DO NOT DELETE)"

GAMEPARAM = "param/gameparam/gameparam.parambnd.dcx"
PARAMDEF = "paramdef/paramdef.paramdefbnd.dcx"
MAP_DIR = "map/MapStudio"
SCRIPT_DIR = "script"
WAKEUP_EVENT = "event/m24_01_00_00.emevd.dcx"
COMMON_EVENT = "common.emevd.dcx"
DREAM_EVENT = "m21_00_00_00.emevd.dcx"      # the first weapons' menus
EVENT_DIR = "event"
SFX_DIR = "sfx"
CHARACTER_DIR = "chr"
MAP_SUFFIXES = (".msb", ".msb.dcx")
SCRIPT_SUFFIXES = (".luabnd", ".luabnd.dcx")
# The original files boss shuffle reads, with the AP launcher's name rules.
EVENT_NAME = re.compile(r"(?:common|m\d{2}_\d{2}_\d{2}_\d{2})\.emevd\.dcx", re.IGNORECASE)
SFX_NAME = re.compile(r"frpg_sfxbnd_(?:m\d{2}(?:_\d{2})?|m29[a-d])\.ffxbnd\.dcx", re.IGNORECASE)
EFFECT_BANK_NAME = re.compile(r"frpg_sfxbnd_\w+\.ffxbnd\.dcx", re.IGNORECASE)
ITEM_TEXT = "msg/engus/item.msgbnd.dcx"
CHARACTER_NAME = re.compile(r"c\d{4}\.anibnd\.dcx", re.IGNORECASE)
# Inputs a caller may supply itself (the command line's development overrides);
# they are then neither resolved from the game folder nor required there.
SUPPLIED_INPUTS = frozenset({"maps", "scripts", "wakeup_event", "events", "sfx", "characters"})


class SetupError(ValueError):
    """A plain-language problem with the player's selected folders."""


class MissingGameFiles(SetupError):
    """The game folder lacks original files the chosen options read."""

    def __init__(self, message: str, missing: list[str]) -> None:
        super().__init__(message)
        self.missing = list(missing)


@dataclass(frozen=True)
class GameFolders:
    """The base game folder and, when installed separately, its update."""

    base: Path
    patch: Path | None
    version_source: str
    serial: str = SERIAL

    def layers(self) -> tuple[Path, ...]:
        """``dvdroot_ps4`` roots in lookup order: update first, then base."""
        roots = [] if self.patch is None else [self.patch / DVDROOT]
        roots.append(self.base / DVDROOT)
        return tuple(root for root in roots if root.is_dir())

    def protected_roots(self) -> tuple[Path, ...]:
        return (self.base,) if self.patch is None else (self.patch, self.base)

    def find_file(self, relative: str) -> Path | None:
        for root in self.layers():
            candidate = root / relative
            if candidate.is_file() and not candidate.is_symlink():
                return candidate
        return None

    def directory_files(self, relative: str, suffixes: tuple[str, ...]) -> dict[str, Path]:
        """Top-level files of one game directory with update files winning."""
        selected: dict[str, Path] = {}
        for root in self.layers():
            directory = root / relative
            if not directory.is_dir() or directory.is_symlink():
                continue
            for path in sorted(directory.iterdir()):
                if (path.is_file() and not path.is_symlink()
                        and path.name.lower().endswith(suffixes)):
                    selected.setdefault(path.name.casefold(), path)
        return selected


def read_param_sfo(path: Path) -> dict[str, str]:
    """Read the text fields of a PS4 ``param.sfo``."""
    try:
        data = path.read_bytes()
        magic, _version, keys_offset, values_offset, count = struct.unpack_from("<4s4I", data, 0)
    except (OSError, struct.error) as error:
        raise SetupError(f"Could not read {path}: {error}") from error
    if magic != b"\x00PSF":
        raise SetupError(f"{path} is not a valid param.sfo file.")
    result: dict[str, str] = {}
    try:
        for index in range(count):
            key_offset, data_format, length, _maximum, value_offset = struct.unpack_from(
                "<HHIII", data, 20 + index * 16)
            key_start = keys_offset + key_offset
            key = data[key_start:data.index(b"\0", key_start)].decode("utf-8")
            value = data[values_offset + value_offset:values_offset + value_offset + length]
            if data_format in (0x0204, 0x0004):
                result[key] = value.rstrip(b"\0").decode("utf-8")
    except (IndexError, UnicodeError, ValueError, struct.error) as error:
        raise SetupError(f"{path} is damaged: {error}") from error
    return result


def _absolute(path: Path | str) -> Path:
    return Path(os.path.abspath(os.path.expanduser(os.fspath(path))))


def _child(parent: Path, name: str) -> Path | None:
    """Find a child directory by case-insensitive name."""
    direct = parent / name
    if direct.is_dir():
        return direct
    try:
        for entry in parent.iterdir():
            if entry.name.casefold() == name.casefold() and entry.is_dir():
                return entry
    except OSError:
        return None
    return None


def _strip_patch_suffix(name: str) -> str | None:
    for suffix in PATCH_SUFFIXES:
        if name.casefold().endswith(suffix.casefold()) and len(name) > len(suffix):
            return name[:-len(suffix)]
    return None


def _game_directory(selected: Path) -> Path:
    if selected.name.casefold() == DVDROOT.casefold():
        return selected.parent
    if _child(selected, DVDROOT) is not None:
        return selected
    games = [found for found in (_child(selected, serial) for serial in SUPPORTED_SERIALS)
             if found is not None and _child(found, DVDROOT) is not None]
    if len(games) == 1:
        return games[0]
    if len(games) > 1:
        raise SetupError(
            f"{selected} contains more than one Bloodborne installation "
            f"({', '.join(game.name for game in games)}). Choose one game folder."
        )
    raise SetupError(
        f"{selected} does not look like a Bloodborne installation. Choose the game "
        f"folder that contains {DVDROOT} and sce_sys (usually named {SERIAL} or "
        f"{SUPPORTED_SERIALS[1]}), or the {DVDROOT} folder itself."
    )


def resolve_game_folder(selected: Path | str, *, include_updates: bool = True) -> GameFolders:
    """Resolve whatever folder the player picked into base + optional update."""
    if not str(selected).strip():
        raise SetupError("Choose your Bloodborne game folder.")
    raw = _absolute(selected)
    if not raw.is_dir():
        raise SetupError(f"The game folder does not exist: {raw}")
    game = _game_directory(raw.resolve())
    base, patch = game, None
    stem = _strip_patch_suffix(game.name)
    if include_updates and stem is not None:
        sibling = _child(game.parent, stem)
        if sibling is not None and _child(sibling, DVDROOT) is not None:
            base, patch = sibling, game
    if include_updates and patch is None:
        patches = [
            found for found in (_child(base.parent, base.name + suffix)
                                for suffix in PATCH_SUFFIXES)
            if found is not None
        ]
        unique = {os.path.normcase(str(path)): path for path in patches}
        if len(unique) > 1:
            raise SetupError(
                f"Found more than one update folder next to {base}: "
                + ", ".join(path.name for path in unique.values())
                + ". Keep only the 1.09 update."
            )
        patch = next(iter(unique.values()), None)
    for folder in (base, patch):
        if folder is not None and folder.is_symlink():
            raise SetupError(f"Game folders cannot be symbolic links: {folder}")

    base_sfo = read_param_sfo(base / "sce_sys" / "param.sfo")
    if patch is not None:
        patch_sfo = read_param_sfo(patch / "sce_sys" / "param.sfo")
        serial = patch_sfo.get("TITLE_ID", base_sfo.get("TITLE_ID"))
        version = patch_sfo.get("APP_VER")
        source = f"update folder {patch.name}"
    else:
        serial = base_sfo.get("TITLE_ID")
        version = base_sfo.get("APP_VER")
        source = f"game folder {base.name}"
    if serial not in SUPPORTED_SERIALS:
        raise SetupError(
            "This is not a supported Bloodborne release: expected "
            f"{' or '.join(SUPPORTED_SERIALS)}, the {source} reports {serial or 'no title ID'}."
        )
    if version != APP_VERSION:
        if not include_updates:
            raise SetupError("BBPort requires a merged Bloodborne 1.09 game folder, "
                             "with the update already applied. The selected folder reports "
                             f"{version or 'no version'}; separate shadPS4 update folders "
                             "are not loaded by BBPort.")
        raise SetupError(
            f"Bloodborne must be updated to version {APP_VERSION.lstrip('0')}; the "
            f"{source} reports {version or 'no version'}. Install the 1.09 update "
            f"(shadPS4 keeps it in a folder named {base.name}-UPDATE next to the game)."
        )
    return GameFolders(base=base, patch=patch, version_source=source, serial=serial)


@dataclass(frozen=True)
class GameInputs:
    """Original files the standalone build reads, resolved across layers."""

    gameparam: Path
    paramdef: Path
    maps: dict[str, Path]
    scripts: dict[str, Path]
    wakeup_event: Path | None
    # Boss shuffle only; keys are paths relative to the named game directory.
    events: dict[str, Path] = field(default_factory=dict)
    sfx: dict[str, Path] = field(default_factory=dict)
    characters: dict[str, Path] = field(default_factory=dict)
    chalice_maps: dict[str, Path] = field(default_factory=dict)
    # Shop shuffle and enemy effects; read in place, never copied or changed.
    item_text: Path | None = None
    effect_banks: dict[str, Path] = field(default_factory=dict)
    effect_characters: dict[str, Path] = field(default_factory=dict)
    spot_events: dict[str, Path] = field(default_factory=dict)


def _named_files(folders: GameFolders, relative: str, suffix: str,
                 pattern: re.Pattern[str]) -> dict[str, Path]:
    return {path.name: path for path in folders.directory_files(relative, (suffix,)).values()
            if pattern.fullmatch(path.name)}


def check_boss_inputs(
    folders: GameFolders, *, boss_pool: str, no_winter_lanterns: bool,
    supplied: Collection[str] = (), boss_selection: Collection[str] = (),
) -> tuple[dict[str, dict[str, Path]], list[str]]:
    """Resolve the event, effect, animation and Chalice files boss shuffle reads.

    Kinds named in ``supplied`` are left empty; supplied ``maps`` must then
    hold the Chalice maps themselves, which the builder checks.
    """
    from tools.build_standalone_randomizer import (
        boss_event_requirements, uses_chalice,
    )

    missing: list[str] = []
    events: dict[str, Path] = {}
    if "events" not in supplied:
        events = _named_files(folders, EVENT_DIR, ".emevd.dcx", EVENT_NAME)
        for relative in boss_event_requirements(boss_pool, no_winter_lanterns, tuple(boss_selection)):
            if relative in events:
                continue
            found = folders.find_file(f"{EVENT_DIR}/{relative}")
            if found is None:
                missing.append(f"{DVDROOT}/{EVENT_DIR}/{relative}")
            else:
                events[relative] = found
    sfx: dict[str, Path] = {}
    if "sfx" not in supplied:
        sfx = _named_files(folders, SFX_DIR, ".ffxbnd.dcx", SFX_NAME)
        if not sfx:
            missing.append(f"{DVDROOT}/{SFX_DIR}/frpg_sfxbnd_*.ffxbnd.dcx")
    characters: dict[str, Path] = {}
    if "characters" not in supplied:
        characters = _named_files(folders, CHARACTER_DIR, ".anibnd.dcx", CHARACTER_NAME)
        if not characters:
            missing.append(f"{DVDROOT}/{CHARACTER_DIR}/c*.anibnd.dcx")
    chalice: dict[str, Path] = {}
    if uses_chalice(boss_pool, tuple(boss_selection)) and "maps" not in supplied:
        chalice, chalice_missing = resolve_chalice_maps(
            lambda relative: folders.find_file(f"{MAP_DIR}/{relative}"))
        missing.extend(f"{DVDROOT}/{MAP_DIR}/{relative}" for relative in chalice_missing)
    files = {"events": events, "sfx": sfx, "characters": characters, "chalice_maps": chalice}
    return files, missing


def check_game_inputs(
    folders: GameFolders, *, randomize_enemies: bool, expanded_coverage: bool,
    shuffle_bosses: bool = False, boss_pool: str = "reviewed",
    no_winter_lanterns: bool = False, supplied: Collection[str] = (),
    boss_selection: Collection[str] = (),
    shuffle_shops: bool = False, enemy_effects: bool = False, dream_script: bool = False,
) -> GameInputs:
    """Confirm every original file the selected options need is present.

    ``supplied`` names inputs (see ``SUPPLIED_INPUTS``) the caller provides
    itself; they are not looked up in, or required from, the game folder.
    """
    unknown = set(supplied) - SUPPLIED_INPUTS
    if unknown:
        raise ValueError(f"unknown supplied game inputs: {sorted(unknown)}")
    missing: list[str] = []
    gameparam = folders.find_file(GAMEPARAM)
    paramdef = folders.find_file(PARAMDEF)
    for path, relative in ((gameparam, GAMEPARAM), (paramdef, PARAMDEF)):
        if path is None:
            missing.append(f"{DVDROOT}/{relative}")
    maps: dict[str, Path] = {}
    scripts: dict[str, Path] = {}
    wakeup = None
    if randomize_enemies or shuffle_bosses:
        if "maps" not in supplied:
            maps = folders.directory_files(MAP_DIR, MAP_SUFFIXES)
            if not maps:
                missing.append(f"{DVDROOT}/{MAP_DIR}/*.msb.dcx")
        if "scripts" not in supplied:
            scripts = folders.directory_files(SCRIPT_DIR, SCRIPT_SUFFIXES)
            if not scripts:
                missing.append(f"{DVDROOT}/{SCRIPT_DIR}/*.luabnd.dcx")
        # A boss build applies the wakeup fallbacks from its event files.
        if randomize_enemies and expanded_coverage and not shuffle_bosses and "wakeup_event" not in supplied:
            wakeup = folders.find_file(WAKEUP_EVENT)
            if wakeup is None:
                missing.append(f"{DVDROOT}/{WAKEUP_EVENT}")
    boss_files: dict[str, dict[str, Path]] = {}
    if shuffle_bosses:
        boss_files, boss_missing = check_boss_inputs(
            folders, boss_pool=boss_pool, no_winter_lanterns=no_winter_lanterns,
            supplied=supplied, boss_selection=boss_selection)
        missing.extend(item for item in boss_missing if item not in missing)
    extras: dict[str, object] = {}
    if shuffle_shops:
        extras["item_text"] = folders.find_file(ITEM_TEXT)
        if extras["item_text"] is None:
            missing.append(f"{DVDROOT}/{ITEM_TEXT}")
    if randomize_enemies and enemy_effects:
        for name, override, directory, suffix, pattern in (
                ("effect_banks", "sfx", SFX_DIR, ".ffxbnd.dcx", EFFECT_BANK_NAME),
                ("effect_characters", "characters", CHARACTER_DIR, ".anibnd.dcx", CHARACTER_NAME)):
            if override in supplied:
                continue
            extras[name] = _named_files(folders, directory, suffix, pattern)
            if not extras[name]:
                missing.append(f"{DVDROOT}/{directory}/*{suffix}")
        if "events" not in supplied:
            extras["spot_events"] = _named_files(folders, EVENT_DIR, ".emevd.dcx", EVENT_NAME)
            if COMMON_EVENT not in extras["spot_events"]:
                missing.append(f"{DVDROOT}/{EVENT_DIR}/*.emevd.dcx")
    elif dream_script and "events" not in supplied:
        dream = folders.find_file(f"{EVENT_DIR}/{DREAM_EVENT}")
        if dream is None:
            missing.append(f"{DVDROOT}/{EVENT_DIR}/{DREAM_EVENT}")
        else:
            extras["spot_events"] = {DREAM_EVENT: dream}
    if missing:
        raise MissingGameFiles(
            "The game folder is missing files the randomizer needs:\n  "
            + "\n  ".join(missing)
            + "\nMake sure the game is fully installed and extracted (not a .pkg)."
            + ("\nBoss shuffle also reads the game's event, sfx and chr folders."
               if shuffle_bosses else ""),
            missing,
        )
    assert gameparam is not None and paramdef is not None
    return GameInputs(gameparam, paramdef, maps, scripts, wakeup, **boss_files, **extras)


def resolve_mods_folder(selected: Path | str) -> Path:
    """Resolve BBLauncher's inactive ``Mods`` library from the player's pick."""
    if not str(selected).strip():
        raise SetupError("Choose BBLauncher's Mods folder.")
    path = _absolute(selected)
    if any(part.casefold() == ACTIVE_MODS_DIR_NAME.casefold() for part in path.parts):
        raise SetupError(
            f"Choose BBLauncher's Mods folder, not '{ACTIVE_MODS_DIR_NAME}'. "
            "The randomizer never writes into active mods."
        )
    if path.is_dir() and path.name.casefold() != "mods":
        child = _child(path, "Mods")
        if child is not None:
            path = child
    if path.name.casefold() != "mods":
        raise SetupError(
            f"{path} is not BBLauncher's Mods folder. Choose the folder named Mods "
            "inside your BBLauncher folder (or the BBLauncher folder itself)."
        )
    if not path.is_dir() or path.is_symlink():
        raise SetupError(
            f"BBLauncher's Mods folder does not exist: {path}. Start BBLauncher once "
            "so it creates its Mods folder, then try again."
        )
    return path


def resolve_bbport_mods_folder(selected: Path | str) -> Path:
    """BBPort accepts a configurable library name; use the exact selected folder."""
    if not str(selected).strip():
        raise SetupError("Choose the Mods folder configured in BBPort's Mods & patches page.")
    path = _absolute(selected)
    if not path.is_dir() or path.is_symlink():
        raise SetupError(f"BBPort's mods folder does not exist or is a link: {path}.")
    if (any(part.casefold() == ACTIVE_MODS_DIR_NAME.casefold() for part in path.parts)
            or any((path / name).exists() for name in (DVDROOT, "eboot.bin", "sce_sys"))):
        raise SetupError("Choose BBPort's mods library, separate from the game files.")
    return path


def overlaps(left: Path, right: Path) -> bool:
    """True when one path is the other or contains it (case-insensitively on Windows)."""
    try:
        common = os.path.commonpath((os.path.normcase(str(left)), os.path.normcase(str(right))))
    except ValueError:
        return False
    return common in {os.path.normcase(str(left)), os.path.normcase(str(right))}


def require_separate(write_root: Path, protected: Iterable[tuple[str, Path]]) -> None:
    for label, path in protected:
        if overlaps(write_root, path):
            raise SetupError(f"{label} must be separate from {write_root}: {path}")
