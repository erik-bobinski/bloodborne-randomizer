"""Per-user working directories and remembered choices for the desktop app."""
from __future__ import annotations

import json
import os
import sys
import uuid
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any, Mapping

APP_DIR_NAME = "BloodborneRandomizer"
DATA_DIR_OVERRIDE = "BB_RANDOMIZER_DATA_DIR"
SETTINGS_FORMAT = "bb-standalone-app-settings-v2"
LEGACY_SETTINGS_FORMAT = "bb-standalone-app-settings-v1"
GOALS = ("moon_presence", "refuse_gehrman", "submit_to_gehrman")
BOSS_POOLS = ("reviewed", "good", "custom")
RUNTIMES = ("shadps4", "bbport", "bbhost")


@dataclass(frozen=True)
class AppDirs:
    """Everything the app writes, kept outside the game and BBLauncher."""

    root: Path

    @property
    def settings_file(self) -> Path:
        return self.root / "settings.json"

    @property
    def overlays(self) -> Path:
        return self.root / "builds"

    @property
    def receipts(self) -> Path:
        return self.root / "receipts"

    @property
    def inputs(self) -> Path:
        return self.root / "work"

    @property
    def logs(self) -> Path:
        return self.root / "logs"

    def create(self) -> None:
        for directory in (self.overlays, self.receipts, self.inputs, self.logs):
            directory.mkdir(parents=True, exist_ok=True)


def default_app_dirs(
    environ: Mapping[str, str] | None = None, platform: str | None = None
) -> AppDirs:
    """``%LOCALAPPDATA%\\BloodborneRandomizer`` on Windows; XDG-ish elsewhere."""
    env = os.environ if environ is None else environ
    system = sys.platform if platform is None else platform
    override = env.get(DATA_DIR_OVERRIDE, "").strip()
    if override:
        return AppDirs(Path(override).expanduser())
    home = Path(env.get("USERPROFILE") or env.get("HOME") or Path.home())
    if system.startswith("win"):
        base = Path(env["LOCALAPPDATA"]) if env.get("LOCALAPPDATA") else home / "AppData" / "Local"
    elif system == "darwin":
        base = home / "Library" / "Application Support"
    else:
        base = Path(env["XDG_DATA_HOME"]) if env.get("XDG_DATA_HOME") else home / ".local" / "share"
    return AppDirs(base / APP_DIR_NAME)


@dataclass(frozen=True)
class AppSettings:
    """Folders and options remembered between runs (seeds are not)."""

    game_folder: str = ""
    mods_folder: str = ""
    bbport_mods_folder: str = ""
    runtime: str = "shadps4"
    bbhost_executable: str = ""
    bbhost_game_root: str = ""
    bbhost_eboot: str = ""
    include_dlc: bool = False
    goal: str = "moon_presence"
    randomize_items: bool = True
    randomize_enemies: bool = False
    randomize_bosses: bool = False
    shuffle_shops: bool = True
    boss_pool: str = "reviewed"
    no_winter_lanterns: bool = False
    enemy_rng_version: str = "slot-v2"
    # Boss families for the custom pool; see tools.bb_enemizer.boss_selection.
    boss_selection: tuple[str, ...] = ()

    def rules(self) -> "Rules":
        from tools.bb_enhancements.rules import Rules

        return Rules(shuffle_echo_shop=self.shuffle_shops, shuffle_insight_shop=self.shuffle_shops,
                     shuffle_quest_gifts=self.shuffle_shops,
                     no_winter_lanterns=self.no_winter_lanterns)

    @classmethod
    def from_mapping(cls, value: Any, *, legacy: bool = False) -> "AppSettings":
        """Keep every well-typed field; anything else falls back to the default."""
        if not isinstance(value, dict):
            return cls()
        defaults = cls()
        accepted: dict[str, Any] = {}
        for field in fields(cls):
            raw = value.get(field.name)
            if isinstance(raw, type(getattr(defaults, field.name))):
                accepted[field.name] = raw
        if accepted.get("goal", defaults.goal) not in GOALS:
            accepted.pop("goal", None)
        if accepted.get("boss_pool", defaults.boss_pool) not in BOSS_POOLS:
            accepted.pop("boss_pool", None)
        from tools.bb_enemizer.boss_selection import PRESETS, SELECTABLE_FAMILIES
        saved = value.get("boss_selection")
        if isinstance(saved, list):
            accepted["boss_selection"] = tuple(sorted(
                {item for item in saved if isinstance(item, str) and item in SELECTABLE_FAMILIES}))
        if accepted.get("boss_pool") == "good":
            # "Only the good bosses" is now the Good preset of a custom selection.
            accepted["boss_pool"] = "custom"
            accepted["boss_selection"] = tuple(sorted(PRESETS["good"]))
        if accepted.get("runtime", defaults.runtime) not in RUNTIMES:
            accepted.pop("runtime", None)
        if legacy:
            # Version 1 always coupled boss shuffle to ordinary enemies.
            accepted["randomize_bosses"] = accepted.get("randomize_enemies", False)
        # Existing saved setups predate versioning and must keep their seeds.
        from tools.bb_enemizer.rng_version import RNG_VERSIONS
        accepted["enemy_rng_version"] = (
            value.get("enemy_rng_version", "legacy-v1")
            if value.get("enemy_rng_version", "legacy-v1") in RNG_VERSIONS
            else "legacy-v1")
        return cls(**accepted)


def load_settings(path: Path) -> AppSettings:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return AppSettings()
    if not isinstance(data, dict) or data.get("format") not in (SETTINGS_FORMAT, LEGACY_SETTINGS_FORMAT):
        return AppSettings()
    return AppSettings.from_mapping(
        data.get("settings"), legacy=data["format"] == LEGACY_SETTINGS_FORMAT)


def save_settings(path: Path, settings: AppSettings) -> None:
    """Atomically replace the settings file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    payload = {"format": SETTINGS_FORMAT, "settings": asdict(settings)}
    try:
        temporary.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n",
                             encoding="utf-8")
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()
