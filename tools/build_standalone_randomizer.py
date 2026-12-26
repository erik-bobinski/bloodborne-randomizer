#!/usr/bin/env python3
"""Build a local, static Bloodborne item, enemy, and boss overlay.

This command is intentionally separate from the Archipelago launcher.  It
can apply the item plan, ordinary enemy plan, and reviewed boss shuffle
independently. The boss compiler owns every map, AI, parameter, event and
effect output in one pass, with the ordinary plan when selected. It never
installs the overlay or touches saves.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.bb_standalone import StandaloneOptions, generate_plan
from tools.bb_enhancements.apply import apply_enhancements
from tools.bb_enhancements.rules import Rules, is_enemy
from tools.bb_enhancements.spots import SPOTS_FILE
from tools.bb_enhancements.starters import DREAM
from tools.bb_standalone.catalog import CATALOG_PATH
from tools.bb_standalone.schema import GAMEPARAM_PATH, PARAMDEF_PATH
from tools.bb_enemizer.boss_sources import chalice_requirements, resolve_chalice_maps


BUILD_FORMAT = "bb-standalone-build-identity-v1"
RECEIPT_FORMAT = "bb-standalone-build-receipt-v1"
MAP_ROOT = Path("dvdroot_ps4/map/MapStudio")
# Different models one area may hold. The original game has at most 33. With 84 it ran out of
# memory for characters, and crashed, when the player came back to a neighbouring area.
KINDS_PER_AREA = 45
SCRIPT_ROOT = Path("dvdroot_ps4/script")
WAKEUP_EVENT_PATH = "dvdroot_ps4/event/m24_01_00_00.emevd.dcx"
WAKEUP_REPORT_NAME = "wakeup-fallback-report.json"
EXPANDED_RELEASES = ("contracts", "spawns", "chara", "wakeup")
RELEASE_ROOT = ROOT / "research" / "enemizer"
# Legacy development paths; production enemy tables are extracted locally.
DEFAULT_ENEMY_INVENTORY = RELEASE_ROOT / "standalone_enemy_inventory.tsv"
SCALING_PARAMS = RELEASE_ROOT / "standalone_scaling_params.json"
BOSS_DATA_ROOT = ROOT / "tools" / "bb_enemizer"
NATIVE_ROUTES = (BOSS_DATA_ROOT / 'native_routes_base.json', BOSS_DATA_ROOT / 'native_routes_update.json')
NATIVE_PLANS = BOSS_DATA_ROOT / 'native_plan_templates.json'
BOSS_BUILDER_SOURCES = (
    "tools/build_boss_encounters.py", "tools/build_boss_shuffle.py",
    "tools/standalone_boss_builder.py", "tools/bb_inputs.py",
    "tools/native_subprocess.py",
)
BOSS_POOLS = ("reviewed", "good", "custom")
# The frozen package's twin executables (packaging/standalone_entry.py).
FROZEN_EXECUTABLES = ("BloodborneRandomizer.exe", "BloodborneRandomizerGUI.exe",
                      "BloodborneRandomizer", "BloodborneRandomizerGUI")
# The boss builder applies scripted-AI fallbacks itself; AP releases this
# tranche only alongside the expanded tranches and a boss pool.
SCRIPTED_RELEASE = "scripted"
EVENT_ROOT = Path("dvdroot_ps4/event")
SFX_ROOT = Path("dvdroot_ps4/sfx")
CHARACTER_ROOT = Path("dvdroot_ps4/chr")
ITEM_TEXT_PATH = "dvdroot_ps4/msg/engus/item.msgbnd.dcx"
BOSS_REPORT_NAME = "boss-encounters-report.json"
BOSS_PLAN_NAME = "bb-enemizer-plan.json"
BOSS_SOURCE_PLAN_NAME = "source-enemizer-plan.json"
SCALING_REPORT_NAME = "scaling-report.json"
AI_REPORT_PATH = "dvdroot_ps4/script.json"
AI_RECEIPT_NAME = "enemy-ai-receipt.json"
# The exact game paths the native boss writer may emit (mirrors the AP
# launcher's boss-encounter ingress in bb_launcher/core.py).
BOSS_GAME_PATTERNS = (
    re.compile(r"dvdroot_ps4/param/gameparam/gameparam\.parambnd\.dcx\Z"),
    re.compile(r"dvdroot_ps4/map/MapStudio/[^/]+\.msb\.dcx\Z"),
    re.compile(r"dvdroot_ps4/script/m\d{2}_\d{2}_\d{2}_00\.luabnd\.dcx\Z"),
    re.compile(r"dvdroot_ps4/event/m\d{2}_\d{2}_\d{2}_\d{2}\.emevd\.dcx\Z"),
    re.compile(r"dvdroot_ps4/sfx/frpg_sfxbnd_(?:m\d{2}(?:_\d{2})?|m29[a-d])\.ffxbnd\.dcx\Z"),
)
BOSS_AUXILIARY = frozenset({
    BOSS_PLAN_NAME, BOSS_SOURCE_PLAN_NAME, SCALING_REPORT_NAME, AI_REPORT_PATH,
})
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
Runner = Callable[..., subprocess.CompletedProcess[str]]


@dataclass(frozen=True)
class EnemyOptions:
    enabled: bool = False
    seed: str | None = None
    allow_tier_mixing: bool = True
    preserve_locomotion: bool = False
    normalize_scaling: bool = True
    expanded_coverage: bool = False
    # Programmatic legacy callers retain their original algorithm. New CLI/GUI
    # generation selects slot-v2 explicitly.
    rng_version: str = "legacy-v1"

    def __post_init__(self) -> None:
        from tools.bb_enemizer.rng_version import validate_rng_version
        validate_rng_version(self.rng_version)


@dataclass(frozen=True)
class BossOptions:
    """Reviewed boss shuffle, as the AP launcher exposes it.

    ``pool`` is ``reviewed`` (the main game's bosses, each once), the
    experimental ``good`` roster, or ``custom``: the families in ``bosses``
    (see ``tools.bb_enemizer.boss_selection``), repeated to fill every arena
    when fewer are chosen. Scaling follows ``EnemyOptions.normalize_scaling``
    and the seed follows the enemy seed if ordinary enemies are also selected.
    """

    enabled: bool = False
    pool: str = "reviewed"
    no_winter_lanterns: bool = False
    bosses: tuple[str, ...] = ()


def boss_option_record(boss: BossOptions) -> dict[str, Any]:
    """Boss options as recorded in the build identity and receipt.

    The selection is recorded only for the custom pool, so reviewed and good
    builds keep their existing identities.
    """
    record = asdict(boss)
    if boss.pool != "custom":
        record.pop("bosses")
    else:
        record["bosses"] = list(boss.bosses)
    return record


def uses_chalice(pool: str, bosses: Sequence[str] = ()) -> bool:
    """Whether a boss pool reads the Chalice Dungeon (m29) donor files."""
    from tools.bb_enemizer.boss_selection import uses_chalice as selection_uses_chalice

    return selection_uses_chalice(pool, bosses)


@dataclass(frozen=True)
class BuildConfig:
    seed: str
    gameparam: Path
    paramdef: Path
    item_writer: Path | None
    output: Path
    dotnet: Path | None = None
    item_options: StandaloneOptions = StandaloneOptions()
    enemy_options: EnemyOptions = EnemyOptions()
    maps: Path | None = None
    scripts: Path | None = None
    enemy_writer: Path | None = None
    enemy_inventory: Path | None = None
    wakeup_event: Path | None = None
    boss_options: BossOptions = BossOptions()
    events: Path | None = None
    sfx: Path | None = None
    characters: Path | None = None
    randomize_items: bool = True
    runtime: str = "shadps4"
    # Optional shop, quest-gift and enemy-effect passes; None builds as before.
    rules: Rules | None = None
    item_text: Path | None = None
    effect_banks: Mapping[str, Path] = field(default_factory=dict)
    effect_characters: Mapping[str, Path] = field(default_factory=dict)
    # Every original event script by file name, to adapt the spots of scripted enemies.
    spot_events: Mapping[str, Path] = field(default_factory=dict)

    @property
    def shuffles_shops(self) -> bool:
        return self.rules is not None and self.randomize_items and self.rules.uses_item_names

    @property
    def offers_weapons(self) -> bool:
        return self.rules is not None and self.randomize_items and self.rules.random_starting_weapons

    @property
    def delivers_effects(self) -> bool:
        return self.rules is not None and self.enemy_options.enabled

    @property
    def removes_lanterns(self) -> bool:
        return self.enemy_options.enabled and (
            self.boss_options.no_winter_lanterns if self.rules is None
            else self.rules.no_winter_lanterns)


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _frozen_code_hash() -> str:
    """Pin the frozen package's code the same way from either executable.

    The console and windowed executables are twins over one shared runtime;
    each embeds the frozen Python code beside its own bootloader. Hashing only
    the running executable gave the CLI and the desktop app different build
    identities, and so different package names, for the same seed. Hash both
    twins in a fixed order instead (plus the running executable if it has
    another name), so the identity still binds every shipped code archive.
    """
    running = Path(sys.executable).resolve()
    directory = running.parent
    executables = [directory / name for name in FROZEN_EXECUTABLES
                   if (directory / name).is_file()]
    if running.name.casefold() not in {name.casefold() for name in FROZEN_EXECUTABLES}:
        executables.append(running)
    if not executables:
        raise ValueError(f"frozen standalone executables are missing: {directory}")
    digest = hashlib.sha256()
    for path in executables:
        digest.update(path.name.encode("utf-8"))
        digest.update(bytes.fromhex(_hash_file(path)))
    return digest.hexdigest()


def _planner_hash(package: str) -> str:
    """Pin the code that made the plan in source and frozen installations."""
    if getattr(sys, "frozen", False):
        return _frozen_code_hash()
    directory = ROOT / "tools" / package
    sources = sorted(directory.rglob("*.py"))
    if not sources:
        raise ValueError(f"standalone planner sources are missing: {directory}")
    digest = hashlib.sha256()
    for path in sources:
        digest.update(path.relative_to(ROOT).as_posix().encode("utf-8"))
        digest.update(bytes.fromhex(_hash_file(path)))
    return digest.hexdigest()


def _boss_builder_hash() -> str:
    """Pin the boss builder entry and its non-package modules."""
    if getattr(sys, "frozen", False):
        return _frozen_code_hash()
    digest = hashlib.sha256()
    for relative in BOSS_BUILDER_SOURCES:
        digest.update(relative.encode("utf-8"))
        digest.update(bytes.fromhex(_hash_file(ROOT / relative)))
    digest.update(bytes.fromhex(_planner_hash('bb_enemizer')))
    return digest.hexdigest()


def _boss_data_files() -> list[Path]:
    return sorted(path for path in BOSS_DATA_ROOT.glob("*.json") if path.name != 'native_event_catalog.json')


def boss_event_requirements(pool: str, no_winter_lanterns: bool = False,
                            bosses: Sequence[str] = ()) -> list[str]:
    """Original event files (relative to the event root) a boss build reads.

    Every reviewed arena's map events and ``common.emevd.dcx``; the Winter
    Lantern callee maps when that option is on; the Chalice events for the
    good pool. Scripted and wakeup fallbacks only touch arena maps.
    """
    names = {name for path in NATIVE_ROUTES
             for name in _read_object(path, 'native route layer')['original_files']}
    if no_winter_lanterns:
        from tools.bb_enemizer.winter_lanterns import CALLEES

        names.update(f"{name}.emevd.dcx" for name in CALLEES)
    if uses_chalice(pool, bosses):
        names.update(chalice_requirements()[0])
    return sorted(names)


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _read_object(path: Path, label: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot read {label}: {error}") from error
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be a JSON object")
    return value


def _regular_file(path: Path, label: str) -> None:
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"{label} is not a regular file: {path}")


def _source_files(root: Path, suffixes: tuple[str, ...], label: str) -> list[Path]:
    if not root.is_dir() or root.is_symlink():
        raise ValueError(f"{label} is not a directory: {root}")
    files = sorted(
        path
        for path in root.rglob("*")
        if path.is_file()
        and not path.is_symlink()
        and path.name.lower().endswith(suffixes)
    )
    if not files:
        raise ValueError(f"{label} contains no supported source files: {root}")
    return files


def _is_under(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
    except ValueError:
        return False
    return True


def _native_command(dotnet: Path | None, writer: Path) -> list[str]:
    if writer.suffix.lower() == ".dll":
        if dotnet is None:
            raise ValueError(f"--dotnet is required for writer DLL: {writer}")
        return [str(dotnet), "--roll-forward", "Major", str(writer)]
    return [str(writer)]


def _run(
    command: Sequence[str], runner: Runner, *, capture: bool = False
) -> subprocess.CompletedProcess[str]:
    options: dict[str, Any] = {"cwd": ROOT, "check": True, "text": True}
    if capture:
        options["capture_output"] = True
    else:
        # The frozen backend reserves stdout for JSON-lines protocol records.
        # Native writers and the enemy planner may print progress directly to
        # their OS stdout handles, so Python redirect_stdout is insufficient.
        options.update(stdout=sys.stderr, stderr=sys.stderr)
    return runner(list(command), **options)


def _verify_player_inputs(root: Path, config: BuildConfig) -> None:
    from tools.bb_enemizer.player_inputs import verify_player_inputs
    assert config.maps is not None
    verify_player_inputs(root, maps=config.maps, gameparam=config.gameparam, paramdef=config.paramdef)


def _parse_writer_receipt(stdout: str) -> dict[str, Any]:
    try:
        value = json.loads(stdout)
    except json.JSONDecodeError:
        value = None
    if isinstance(value, dict):
        return value
    decoder = json.JSONDecoder()
    for offset, character in enumerate(stdout):
        if character != "{":
            continue
        try:
            value, _ = decoder.raw_decode(stdout[offset:])
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    raise ValueError("standalone item writer produced no JSON receipt")


def _snapshot(config: BuildConfig) -> tuple[dict[str, str], dict[Path, str]]:
    source_hashes = {
        GAMEPARAM_PATH: _hash_file(config.gameparam),
        PARAMDEF_PATH: _hash_file(config.paramdef),
    }
    physical = {
        config.gameparam: source_hashes[GAMEPARAM_PATH],
        config.paramdef: source_hashes[PARAMDEF_PATH],
    }
    if config.enemy_options.enabled or config.boss_options.enabled:
        assert config.maps is not None and config.scripts is not None
        for path in _source_files(config.maps, (".msb", ".msb.dcx"), "MapStudio source"):
            relative = path.relative_to(config.maps).as_posix()
            logical = f"{MAP_ROOT.as_posix()}/{relative}"
            if logical in source_hashes:
                raise ValueError(f"duplicate source identity path: {logical}")
            source_hashes[logical] = physical[path] = _hash_file(path)
        for path in _source_files(config.scripts, (".luabnd", ".luabnd.dcx"), "enemy script source"):
            relative = path.relative_to(config.scripts).as_posix()
            logical = f"{SCRIPT_ROOT.as_posix()}/{relative}"
            if logical in source_hashes:
                raise ValueError(f"duplicate source identity path: {logical}")
            source_hashes[logical] = physical[path] = _hash_file(path)
        if config.enemy_options.enabled and config.enemy_inventory is not None:
            physical[config.enemy_inventory] = _hash_file(config.enemy_inventory)
        if config.enemy_options.expanded_coverage and not config.boss_options.enabled:
            assert config.wakeup_event is not None
            source_hashes[WAKEUP_EVENT_PATH] = physical[config.wakeup_event] = _hash_file(
                config.wakeup_event)
    if config.boss_options.enabled:
        assert config.events is not None and config.sfx is not None
        assert config.characters is not None
        for root, suffix, logical_root, label in (
                (config.events, ".emevd.dcx", EVENT_ROOT, "event source"),
                (config.sfx, ".ffxbnd.dcx", SFX_ROOT, "effect source"),
                (config.characters, ".anibnd.dcx", CHARACTER_ROOT, "character source"),
        ):
            for path in _source_files(root, (suffix,), label):
                logical = f"{logical_root.as_posix()}/{path.relative_to(root).as_posix()}"
                if logical in source_hashes:
                    raise ValueError(f"duplicate source identity path: {logical}")
                source_hashes[logical] = physical[path] = _hash_file(path)
    extra: dict[str, Path] = {}
    if config.shuffles_shops:
        assert config.item_text is not None
        extra[ITEM_TEXT_PATH] = config.item_text
    if config.delivers_effects:
        extra.update({f"{SFX_ROOT.as_posix()}/{name}": path
                      for name, path in config.effect_banks.items()})
        extra.update({f"{CHARACTER_ROOT.as_posix()}/{name}": path
                      for name, path in config.effect_characters.items()})
        extra.update({f"{EVENT_ROOT.as_posix()}/{name}": path
                      for name, path in config.spot_events.items()})
    elif config.offers_weapons:
        extra[f"{EVENT_ROOT.as_posix()}/{DREAM}"] = config.spot_events[DREAM]
    for logical, path in sorted(extra.items()):
        digest = physical.get(path) or _hash_file(path)
        if source_hashes.setdefault(logical, digest) != digest:
            raise ValueError(f"two different sources for {logical}")
        physical[path] = digest
    return source_hashes, physical


def _validate(config: BuildConfig) -> None:
    if not config.seed.strip():
        raise ValueError("standalone seed must be non-empty")
    if not isinstance(config.randomize_items, bool):
        raise ValueError("randomize_items must be a boolean")
    if config.runtime not in ("shadps4", "bbport", "bbhost"):
        raise ValueError("standalone runtime must be shadps4, bbport or bbhost")
    if not (config.randomize_items or config.enemy_options.enabled or config.boss_options.enabled):
        raise ValueError("select at least one standalone randomization category")
    for path, label in (
        (config.gameparam, "original gameparam"),
        (config.paramdef, "original paramdef"),
    ):
        _regular_file(path, label)
    if config.randomize_items:
        if config.item_writer is None:
            raise ValueError("item randomization requires --item-writer")
        _regular_file(config.item_writer, "standalone item writer")
        _regular_file(CATALOG_PATH, "standalone award catalog")
        if config.item_writer.suffix.lower() == ".dll":
            if config.dotnet is None:
                raise ValueError("--dotnet is required for an item-writer DLL")
            _regular_file(config.dotnet, "dotnet host")
    if config.shuffles_shops:
        if config.item_text is None:
            raise ValueError("shuffling shops requires the game's English item names")
        _regular_file(config.item_text, "English item names")
    if config.delivers_effects:
        if not config.effect_banks or not config.effect_characters:
            raise ValueError("enemy effects require the game's sfx and chr files")
        if "common.emevd.dcx" not in config.spot_events:
            raise ValueError("moving scripted enemies requires the game's event scripts")
        for path in (*config.effect_banks.values(), *config.effect_characters.values(),
                     *config.spot_events.values()):
            _regular_file(path, "effect or event source")
    if config.offers_weapons:
        if DREAM not in config.spot_events:
            raise ValueError("random starting weapons require the Hunter's Dream's event script")
        _regular_file(config.spot_events[DREAM], "event source")
    if config.output.exists() or config.output.is_symlink():
        raise ValueError(f"refusing to overwrite existing output: {config.output}")
    for source in (config.gameparam, config.paramdef):
        if config.output == source or _is_under(config.output, source.parent):
            raise ValueError(f"output must be outside original input directory: {source.parent}")
    enemy = config.enemy_options
    if not isinstance(enemy.expanded_coverage, bool):
        raise ValueError("expanded enemy coverage must be a boolean")
    if enemy.expanded_coverage and not enemy.enabled:
        raise ValueError("expanded enemy coverage requires enemy randomization")
    if enemy.enabled:
        if enemy.allow_tier_mixing is not True:
            raise ValueError("standalone enemy randomization requires mixed tiers")
        if enemy.expanded_coverage and not config.boss_options.enabled:
            if config.wakeup_event is None:
                raise ValueError("expanded enemy coverage requires the original wakeup event")
            _regular_file(config.wakeup_event, "original wakeup event")
            for tranche in EXPANDED_RELEASES:
                _regular_file(RELEASE_ROOT / f"release_{tranche}.json",
                              f"expanded enemy {tranche} release")
    if enemy.enabled or config.boss_options.enabled:
        if config.maps is None or config.scripts is None or config.enemy_writer is None:
            raise ValueError(
                "enemy or boss randomization requires --maps, --enemy-scripts and --enemy-writer"
            )
        _regular_file(config.enemy_writer, "enemy writer")
        if enemy.enabled and config.enemy_inventory is not None:
            _regular_file(config.enemy_inventory, "enemy inventory")
        if config.enemy_writer.suffix.lower() == ".dll":
            if config.dotnet is None:
                raise ValueError("--dotnet is required for an enemy-writer DLL")
            _regular_file(config.dotnet, "dotnet host")
        _source_files(config.maps, (".msb", ".msb.dcx"), "MapStudio source")
        _source_files(config.scripts, (".luabnd", ".luabnd.dcx"), "enemy script source")
        for source_root in (config.maps, config.scripts):
            if _is_under(config.output, source_root):
                raise ValueError(f"output must be outside original input directory: {source_root}")
    _validate_boss_options(config)


def _validate_boss_options(config: BuildConfig) -> None:
    """Validate the standalone boss compiler's required inputs."""
    boss, enemy = config.boss_options, config.enemy_options
    if not isinstance(boss.enabled, bool) or not isinstance(boss.no_winter_lanterns, bool):
        raise ValueError("boss shuffle options must be booleans")
    if boss.pool not in BOSS_POOLS:
        raise ValueError("boss pool must be 'reviewed', 'good' or 'custom'")
    if boss.pool == "custom":
        from tools.bb_enemizer.boss_selection import normalize_selection

        if tuple(normalize_selection(boss.bosses)) != tuple(boss.bosses):
            raise ValueError("custom boss selection must be sorted, known boss families")
    elif boss.bosses:
        raise ValueError("a boss selection requires the custom boss pool")
    if boss.no_winter_lanterns and not boss.enabled:
        raise ValueError("No Winter Lanterns requires boss shuffle for its event patches")
    if not boss.enabled:
        if boss != BossOptions():
            raise ValueError("boss pool options require boss shuffle")
        if any(path is not None for path in (config.events, config.sfx, config.characters)):
            raise ValueError("boss event, effect and character inputs require boss shuffle")
        return
    if boss.no_winter_lanterns and not enemy.enabled:
        raise ValueError("No Winter Lanterns requires ordinary enemy randomization")
    if boss.no_winter_lanterns is not config.removes_lanterns:
        raise ValueError("the rules and the boss options disagree about Winter Lanterns")
    if config.wakeup_event is not None:
        raise ValueError(
            "boss shuffle applies the wakeup fallbacks itself from --boss-events; "
            "omit --wakeup-event")
    if config.enemy_inventory is not None:
        # Both planners must use actors read from the same player installation.
        raise ValueError(
            "boss shuffle reads the player's enemy inventory; omit --enemy-inventory")
    if config.events is None or config.sfx is None or config.characters is None:
        raise ValueError("boss shuffle requires --boss-events, --boss-sfx and --boss-characters")
    for path in (*NATIVE_ROUTES, NATIVE_PLANS):
        _regular_file(path, 'native boss patch resource')
    if enemy.expanded_coverage:
        for tranche in (*EXPANDED_RELEASES, SCRIPTED_RELEASE):
            _regular_file(RELEASE_ROOT / f"release_{tranche}.json",
                          f"expanded enemy {tranche} release")
    _source_files(config.events, (".emevd.dcx",), "event source")
    for relative in boss_event_requirements(boss.pool, boss.no_winter_lanterns, boss.bosses):
        _regular_file(config.events / relative, f"original event {relative}")
    _source_files(config.sfx, (".ffxbnd.dcx",), "effect source")
    _source_files(config.characters, (".anibnd.dcx",), "character source")
    if uses_chalice(boss.pool, boss.bosses):
        assert config.maps is not None
        sources, missing = resolve_chalice_maps(
            lambda relative: config.maps / relative if (config.maps / relative).is_file() else None)
        for relative in missing:
            _regular_file(config.maps / relative, f"original Chalice map {relative}")
        for relative, source in sources.items():
            _regular_file(source, f"original Chalice map {relative}")
    for source_root in (config.events, config.sfx, config.characters):
        if _is_under(config.output, source_root):
            raise ValueError(f"output must be outside original input directory: {source_root}")


def _verify_item_receipt(
    receipt: Mapping[str, Any], plan_path: Path, source: Path, output: Path
) -> None:
    expected = {
        "format": "bb-standalone-item-receipt-v1",
        "plan_sha256": _hash_file(plan_path),
        "source_sha256": _hash_file(source),
        "output_sha256": _hash_file(output),
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            raise ValueError(f"standalone item writer receipt has invalid {key}")


def _verify_enemy_plan(path: Path, seed: str, rng_version: str = "legacy-v1") -> dict[str, Any]:
    plan = _read_object(path, "enemy plan")
    if (
        plan.get("format") != "bb-enemizer-plan-v2"
        or plan.get("dry_run") is not True
        or plan.get("seed") != seed
        or plan.get("rng_version", "legacy-v1") != rng_version
        or not isinstance(plan.get("swaps"), list)
        or not plan["swaps"]
    ):
        raise ValueError("ordinary enemy planner produced an invalid or empty plan")
    return plan


def _verify_wakeup_receipt(
    report_path: Path, plan_path: Path, source: Path, output: Path,
    fallbacks: list[dict[str, Any]],
) -> dict[str, Any]:
    report = _read_object(report_path, "wakeup fallback report")
    if (report.get("format") != "bb-enemizer-wakeup-fallback-v1"
            or report.get("applied") is not True
            or report.get("plan_sha256") != _hash_file(plan_path)
            or report.get("source_event_sha256") != _hash_file(source)
            or report.get("wakeup_fallbacks") != fallbacks
            or not output.is_file() or output.is_symlink()
            or report.get("output_event_sha256") != _hash_file(output)):
        raise ValueError("wakeup fallback writer produced an invalid report or event")
    return report


def _verify_ai(stage: Path, plan_path: Path) -> dict[str, Any]:
    script_root = stage / SCRIPT_ROOT
    report = _read_object(Path(str(script_root) + ".json"), "enemy AI receipt")
    if (
        report.get("format") != "bb-enemizer-ai-v1"
        or report.get("applied") is not True
        or report.get("plan_sha256") != _hash_file(plan_path)
        or not isinstance(report.get("maps"), list)
        or not report["maps"]
    ):
        raise ValueError("enemy AI writer produced an invalid receipt")
    expected: set[Path] = set()
    for row in report["maps"]:
        if not isinstance(row, dict) or int(row.get("missing_goals_after", -1)) != 0:
            raise ValueError("enemy AI receipt reports unresolved goals")
        name = str(row.get("map", ""))
        if Path(name).name != name:
            raise ValueError("enemy AI receipt contains an escaping path")
        output = script_root / name
        if (
            not output.is_file()
            or output.is_symlink()
            or row.get("output_sha256") != _hash_file(output)
        ):
            raise ValueError(f"enemy AI output verification failed: {name}")
        expected.add(output)
    actual = {path for path in script_root.iterdir() if path.is_file()}
    if actual != expected:
        raise ValueError("enemy AI output file set differs from its receipt")
    return report


def _fallback_keys(rows: Any, label: str) -> list[str]:
    if not isinstance(rows, list):
        raise ValueError(f"{label} must be a list")
    keys = [row.get("logical_key") if isinstance(row, dict) else None for row in rows]
    if any(not isinstance(key, str) or not key for key in keys):
        raise ValueError(f"{label} has an invalid fallback row")
    return sorted(keys)


def _verify_boss_overlay(
    stage: Path, *, item_binder: Path, ordinary_plan: Mapping[str, Any] | None,
    seed: str,
    source_hashes: Mapping[str, str], boss: BossOptions, scaling: bool,
) -> dict[str, Any]:
    """Verify the boss builder's published overlay as one closed file set.

    Mirrors the AP launcher's boss-encounter ingress: the native report must
    list every file exactly, only boss game paths and the four retained
    diagnostics may appear, the scaling and AI receipts must bind the item
    archive and the retained plans, and every rewritten event must start from
    the player's own original event file.
    """
    report = _read_object(stage / BOSS_REPORT_NAME, "boss encounter receipt")
    if (report.get("format") != "bb-boss-encounters-v1" or report.get("applied") is not True
            or not isinstance(report.get("encounters"), list) or not report["encounters"]
            or not isinstance(report.get("files"), list) or not report["files"]):
        raise ValueError("boss encounter writer produced an invalid receipt")
    listed: dict[str, dict[str, Any]] = {}
    for row in report["files"]:
        if not isinstance(row, dict):
            raise ValueError("boss encounter receipt has an invalid file record")
        relative = row.get("path")
        if (not isinstance(relative, str) or not relative or "\\" in relative
                or relative.startswith("/") or any(part in ("", ".", "..")
                                                   for part in relative.split("/"))):
            raise ValueError("boss encounter receipt has an unsafe file path")
        if relative.casefold() in {name.casefold() for name in listed}:
            raise ValueError(f"boss encounter receipt repeats {relative}")
        path = stage / relative
        if (not path.is_file() or path.is_symlink() or path.stat().st_size != row.get("size")
                or _hash_file(path) != row.get("sha256")):
            raise ValueError(f"boss encounter output differs from its receipt: {relative}")
        if relative not in BOSS_AUXILIARY and not any(
                pattern.fullmatch(relative) for pattern in BOSS_GAME_PATTERNS):
            raise ValueError(f"boss encounter writer produced an unexpected file: {relative}")
        listed[relative] = row
    actual = {path.relative_to(stage).as_posix() for path in stage.rglob("*") if path.is_file()}
    if actual != set(listed) | {BOSS_REPORT_NAME}:
        raise ValueError("boss encounter output file set differs from its receipt")
    if not BOSS_AUXILIARY.issubset(listed) or GAMEPARAM_PATH not in listed:
        raise ValueError("boss encounter output is missing its parameter archive or receipts")
    if not any(name.startswith(MAP_ROOT.as_posix() + "/") for name in listed):
        raise ValueError("boss encounter output has no MapStudio files")

    plan = _read_object(stage / BOSS_PLAN_NAME, "boss encounter plan")
    source_plan = _read_object(stage / BOSS_SOURCE_PLAN_NAME, "boss encounter source plan")
    for document, label in ((plan, "applied"), (source_plan, "source")):
        if (document.get("format") != "bb-enemizer-plan-v2"
                or document.get("seed") != seed
                or not isinstance(document.get("boss_contract"), dict)
                or not isinstance(document.get("boss_encounters"), dict)):
            raise ValueError(f"boss encounter {label} plan is not this seed's boss plan")
    if source_plan.get("wakeup_fallbacks", []) != []:
        raise ValueError("boss plan left wakeup fallbacks for another writer")
    expected_fallbacks = (_fallback_keys((ordinary_plan or {}).get("wakeup_fallbacks", []), "wakeup fallbacks")
                          + _fallback_keys((ordinary_plan or {}).get("scripted_fallbacks", []),
                                           "scripted fallbacks"))
    if _fallback_keys(source_plan.get("boss_scripted_fallbacks", []),
                      "boss fallbacks") != sorted(expected_fallbacks):
        raise ValueError("boss plan did not apply exactly the ordinary plan's fallbacks")
    options = source_plan.get("options", {})
    planned_pool = options.get("boss_pool") if options.get("boss_pool") in ("good", "custom") else "reviewed"
    if planned_pool != boss.pool or tuple(options.get("boss_selection", ())) != boss.bosses:
        raise ValueError("boss plan pool differs from the requested pool")

    scaling_report = _read_object(stage / SCALING_REPORT_NAME, "boss scaling receipt")
    # A roster of bosses without a known tier (Micolash alone) leaves nothing to scale.
    scaled = scaling and source_plan.get("scaling", {}).get("changes") != []
    if (scaling_report.get("format") != "bb-enemizer-scaling-v1"
            or scaling_report.get("applied") is not scaled
            or plan.get("scaling", {}).get("enabled") is not scaled
            or scaling_report.get("source_gameparam_sha256") != _hash_file(item_binder)
            or scaling_report.get("output_gameparam_sha256") != listed[GAMEPARAM_PATH]["sha256"]
            or scaling_report.get("source_plan_sha256") != listed[BOSS_SOURCE_PLAN_NAME]["sha256"]
            or scaling_report.get("output_plan_sha256") != listed[BOSS_PLAN_NAME]["sha256"]):
        raise ValueError("boss scaling receipt does not bind the item archive and boss plans")
    if not scaling and (
            plan.get("options", {}).get("normalize_scaling") is not False
            or "boss_actor_scaling" in plan
            or listed[GAMEPARAM_PATH]["sha256"] != _hash_file(item_binder)):
        raise ValueError("unscaled boss build changed the parameter archive")
    _verify_ai(stage, stage / BOSS_PLAN_NAME)

    events = {name.removeprefix(EVENT_ROOT.as_posix() + "/")
              for name in listed if name.startswith(EVENT_ROOT.as_posix() + "/")}
    encounter_files = set()
    for row in report["encounters"]:
        name = row.get("destination_event_file") if isinstance(row, dict) else None
        if not isinstance(name, str) or name in encounter_files or name not in events:
            raise ValueError("boss encounter receipt names an unwritten event file")
        logical = f"{EVENT_ROOT.as_posix()}/{name}"
        if (row.get("original_event_sha256") != source_hashes.get(logical)
                or row.get("output_event_sha256") != listed[logical]["sha256"]):
            raise ValueError(f"boss event {name} does not start from the original input")
        encounter_files.add(name)
    if encounter_files != events:
        raise ValueError("boss encounter output has events without an encounter record")
    return report


def _build_bosses(
    config: BuildConfig, runner: Runner, *, stage: Path, item_binder: Path,
    ordinary_plan_path: Path | None, ordinary_plan: Mapping[str, Any] | None, enemy_seed: str,
    source_hashes: Mapping[str, str],
) -> dict[str, Any]:
    """Run the reviewed boss builder; it publishes the whole game payload.

    Its native writer owns map, AI, parameter, event and effect output in one
    pass. An ordinary dry-run plan is supplied only when ordinary enemies are
    selected. Arguments mirror the AP launcher's boss compiler without its AP
    event overrides.
    """
    assert config.enemy_writer is not None and config.maps is not None
    assert config.scripts is not None and config.events is not None
    assert config.sfx is not None and config.characters is not None
    command = ([sys.executable, "--internal-boss-builder"] if getattr(sys, "frozen", False)
               else [sys.executable, "-m", "tools.standalone_boss_builder"]) + [
        "--writer", str(config.enemy_writer),
        "--gameparam", str(item_binder),
        "--paramdef", str(config.paramdef),
        "--maps", str(config.maps),
        "--scripts", str(config.scripts),
        "--events", str(config.events),
        "--sfx", str(config.sfx),
        "--characters", str(config.characters),
        "--pool", config.boss_options.pool,
        *(["--bosses", ",".join(config.boss_options.bosses)] if config.boss_options.pool == "custom" else []),
        "--seed", enemy_seed,
        "--output", str(stage),
        "--apply",
    ]
    if ordinary_plan_path is not None:
        command.extend(["--ordinary-plan", str(ordinary_plan_path)])
    if config.enemy_writer.suffix.lower() == ".dll":
        assert config.dotnet is not None
        command.extend(["--dotnet", str(config.dotnet)])
    if not config.enemy_options.normalize_scaling:
        command.append("--no-scaling")
    _run(command, runner)
    if not stage.is_dir() or stage.is_symlink():
        raise ValueError("boss encounter builder produced no overlay")
    report = _verify_boss_overlay(
        stage, item_binder=item_binder, ordinary_plan=ordinary_plan, seed=enemy_seed,
        source_hashes=source_hashes, boss=config.boss_options,
        scaling=config.enemy_options.normalize_scaling)
    if (ordinary_plan or {}).get("options", {}).get("no_winter_lanterns", False) \
            is not config.boss_options.no_winter_lanterns:
        raise ValueError("ordinary plan No Winter Lanterns differs from the request")
    return report


def _verify_scaling(stage: Path, plan_path: Path, item_binder: Path) -> dict[str, Any]:
    report = _read_object(stage / "scaling-report.json", "enemy scaling receipt")
    output = stage / GAMEPARAM_PATH
    if (
        report.get("applied") is not True
        or report.get("source_plan_sha256") != _hash_file(plan_path)
        or report.get("source_gameparam_sha256") != _hash_file(item_binder)
        or report.get("output_gameparam_sha256") != _hash_file(output)
        or report.get("output_plan_sha256") != _hash_file(stage / "bb-enemizer-plan.json")
    ):
        raise ValueError("enemy scaling writer produced an invalid composition receipt")
    return report


def _assert_sources_unchanged(snapshot: Mapping[Path, str]) -> None:
    changed = [str(path) for path, digest in snapshot.items() if not path.is_file() or _hash_file(path) != digest]
    if changed:
        raise ValueError("original input changed during standalone build: " + ", ".join(changed))


def _file_records(root: Path) -> list[dict[str, Any]]:
    return [
        {
            "path": path.relative_to(root).as_posix(),
            "sha256": _hash_file(path),
            "size": path.stat().st_size,
        }
        for path in sorted(item for item in root.rglob("*") if item.is_file())
    ]


def _release_snatcher(source: Path, work: Path) -> Path:
    """Let the planner replace the Cathedral Ward Snatcher it normally keeps.

    Its scripts use the same operations as the three other Snatchers there, which the
    contracts release already covers. The item plan drops the kidnapping route with it.
    """
    record = _read_object(source, "contracts release")
    sibling = record["releases"]["m24_00_00_00:c2020_0001"]
    record["releases"]["m24_00_00_00:c2020_0000"] = {**sibling, "entity_ids": [2400360]}
    target = work / "release_contracts.json"
    _write_json(target, record)
    return target


def build(
    config: BuildConfig,
    *,
    runner: Runner = subprocess.run,
    planner: Callable[[str, Mapping[str, str], StandaloneOptions], dict[str, Any]] = generate_plan,
) -> dict[str, Any]:
    """Build and atomically publish one verified standalone overlay."""
    _validate(config)
    source_hashes, physical_snapshot = _snapshot(config)
    config.output.parent.mkdir(parents=True, exist_ok=True)
    nonce = uuid.uuid4().hex
    work = config.output.parent / f".bb-standalone-work-{nonce}"
    stage = config.output.parent / f".bb-standalone-build-{nonce}"
    if work.exists() or stage.exists():
        raise ValueError("refusing to reuse standalone staging paths")
    work.mkdir()
    try:
        item_plan: dict[str, Any] | None = None
        item_plan_path: Path | None = None
        item_receipt: dict[str, Any] | None = None
        item_binder = config.gameparam
        if config.randomize_items:
            assert config.item_writer is not None
            item_plan = planner(
                config.seed,
                {
                    GAMEPARAM_PATH: source_hashes[GAMEPARAM_PATH],
                    PARAMDEF_PATH: source_hashes[PARAMDEF_PATH],
                },
                config.item_options,
            )
            item_plan_path = work / "standalone-item-plan.json"
            _write_json(item_plan_path, item_plan)
            item_binder = work / "gameparam.items.parambnd.dcx"
            item_command = _native_command(config.dotnet, config.item_writer) + [
                "--standalone-items", str(item_plan_path), str(CATALOG_PATH),
                str(config.gameparam), str(config.paramdef), str(item_binder), "--apply",
            ]
            completed = _run(item_command, runner, capture=True)
            if not item_binder.is_file():
                raise ValueError("standalone item writer produced no parameter archive")
            item_receipt = _parse_writer_receipt(completed.stdout or "")
            _verify_item_receipt(item_receipt, item_plan_path, config.gameparam, item_binder)

        enemy_plan: dict[str, Any] | None = None
        enemy_plan_path: Path | None = None
        enemy_receipt: dict[str, Any] | None = None
        wakeup_receipt: dict[str, Any] | None = None
        enemy_inventory_path: Path | None = None
        enemy_inventory_sha256: str | None = None
        scaling_params_sha256: str | None = None
        boss_report: dict[str, Any] | None = None
        player_inputs: Path | None = None
        boss = config.boss_options.enabled
        releases = EXPANDED_RELEASES + ((SCRIPTED_RELEASE,) if boss else ())
        if config.enemy_options.enabled:
            enemy_seed = config.enemy_options.seed or config.seed
            assert config.enemy_writer is not None and config.maps is not None
            player_inputs = work / "player-inputs"
            _run(_native_command(config.dotnet, config.enemy_writer) + [
                "--player-inputs", str(config.maps), str(config.gameparam),
                str(config.paramdef), str(player_inputs),
            ], runner)
            _verify_player_inputs(player_inputs, config)
            # Copy the input into the private work directory so the hash
            # recorded below is the hash of exactly the bytes the planner read.
            enemy_inventory_path = work / "enemy-inventory.tsv"
            shutil.copyfile(config.enemy_inventory or player_inputs / "enemy-inventory.tsv",
                            enemy_inventory_path)
            enemy_inventory_sha256 = _hash_file(enemy_inventory_path)
            enemy_plan_path = work / "standalone-enemy-plan.json"
            tags_path = ROOT / "research/enemizer/enemy_tags.json"
            if config.rules is not None:
                tags = _read_object(tags_path, "enemy tags")
                for key, tag in tags.items():
                    tag["target"] = tag["target"] and is_enemy(key)
                tags_path = work / "enemy-tags.json"
                _write_json(tags_path, tags)
            planner_command = ([sys.executable, "--internal-enemy-planner"]
                               if getattr(sys, "frozen", False)
                               else [sys.executable, "-m", "tools.bb_enemizer.cli"]) + [
                "--seed",
                enemy_seed,
                "--rng-version", config.enemy_options.rng_version,
                "--inventory",
                str(enemy_inventory_path),
                "--tags",
                str(tags_path),
                "--slot-policy",
                str(ROOT / "research/enemizer/slot_policy.json"),
                "--facts",
                str(player_inputs / "archetype-facts.json"),
                "--output",
                str(enemy_plan_path),
            ]
            planner_command.append("--allow-tier-mixing")
            if config.rules is not None:
                planner_command.extend(["--max-size-up", str(config.rules.max_size_up),
                                        "--max-size-down", str(config.rules.max_size_down)])
                planner_command.extend(["--freed-spots", str(SPOTS_FILE),
                                        "--kinds-per-area", str(KINDS_PER_AREA)])
                for model in config.rules.excluded_models:
                    planner_command.extend(["--exclude-model", model])
            if config.enemy_options.preserve_locomotion:
                planner_command.append("--preserve-locomotion")
            if config.removes_lanterns:
                planner_command.append("--no-winter-lanterns")
            if config.enemy_options.expanded_coverage:
                for tranche in releases:
                    release_path = RELEASE_ROOT / f"release_{tranche}.json"
                    if (tranche == "contracts" and config.rules is not None
                            and not config.rules.keep_snatcher):
                        release_path = _release_snatcher(release_path, work)
                    planner_command.extend(["--release-file", str(release_path)])
            # Boss composition requires a normalized ordinary plan even when
            # the player declines scaling; the boss builder then removes it.
            if config.enemy_options.normalize_scaling or boss:
                scaling_params_path = work / "scaling-params.json"
                shutil.copyfile(player_inputs / "scaling-params.json", scaling_params_path)
                scaling_params_sha256 = _hash_file(scaling_params_path)
                planner_command.extend(
                    ["--normalize-scaling", "--scaling-params", str(scaling_params_path)]
                )
            _run(planner_command, runner)
            enemy_plan = _verify_enemy_plan(enemy_plan_path, enemy_seed, config.enemy_options.rng_version)
            if config.enemy_options.expanded_coverage:
                plan_options = enemy_plan.get("options")
                if (not isinstance(plan_options, dict)
                        or plan_options.get("release_tranches") != sorted(releases)
                        or not isinstance(enemy_plan.get("wakeup_fallbacks"), list)):
                    raise ValueError("expanded enemy plan omitted or added release tranches")
            assert config.maps is not None and config.scripts is not None
            assert config.enemy_writer is not None
            enemy_native = _native_command(config.dotnet, config.enemy_writer)
            if boss:
                boss_report = _build_bosses(
                    config, runner, stage=stage, item_binder=item_binder,
                    ordinary_plan_path=enemy_plan_path, ordinary_plan=enemy_plan,
                    enemy_seed=enemy_seed, source_hashes=source_hashes)
                enemy_receipt = _read_object(stage / SCALING_REPORT_NAME, "boss scaling receipt")
            elif config.enemy_options.normalize_scaling:
                _run(
                    enemy_native
                    + [
                        "--scaled",
                        str(enemy_plan_path),
                        str(item_binder),
                        str(config.paramdef),
                        str(config.maps),
                        str(config.scripts),
                        str(stage),
                        "--apply",
                    ],
                    runner,
                )
                enemy_receipt = _verify_scaling(stage, enemy_plan_path, item_binder)
            else:
                stage.mkdir()
                final_binder = stage / GAMEPARAM_PATH
                final_binder.parent.mkdir(parents=True)
                shutil.copyfile(item_binder, final_binder)
                map_output = stage / MAP_ROOT
                _run(
                    enemy_native
                    + [str(enemy_plan_path), str(config.maps), str(map_output), "--apply"],
                    runner,
                )
                map_files = list(map_output.glob("*.msb.dcx")) if map_output.is_dir() else []
                if not map_files or any(path.is_symlink() for path in map_files):
                    raise ValueError("enemy writer produced no regular compressed map files")
                unexpected = [path for path in map_output.iterdir() if path.is_file() and path not in map_files]
                if unexpected:
                    raise ValueError("enemy writer produced unexpected map files")
                script_output = stage / SCRIPT_ROOT
                _run(
                    enemy_native
                    + [
                        "--ai",
                        str(enemy_plan_path),
                        str(final_binder),
                        str(config.paramdef),
                        str(config.scripts),
                        str(script_output),
                        "--apply",
                    ],
                    runner,
                )
                enemy_receipt = _verify_ai(stage, enemy_plan_path)
            # Native writers place their audit next to script/. Keep it in the
            # build records, outside the game payload consumed by BBLauncher.
            applied_plan = (stage / "bb-enemizer-plan.json"
                            if config.enemy_options.normalize_scaling or boss
                            else enemy_plan_path)
            _verify_ai(stage, applied_plan)
            (stage / "dvdroot_ps4/script.json").rename(stage / "enemy-ai-receipt.json")
            # In a boss build the boss writer already applied every fallback.
            if (not boss and config.enemy_options.expanded_coverage
                    and enemy_plan["wakeup_fallbacks"]):
                assert config.wakeup_event is not None
                output_event = stage / WAKEUP_EVENT_PATH
                output_event.parent.mkdir(parents=True, exist_ok=True)
                report_path = work / WAKEUP_REPORT_NAME
                _run(enemy_native + [
                    "--wakeup-fallback", str(enemy_plan_path),
                    str(config.wakeup_event), str(output_event), str(report_path),
                ], runner)
                wakeup_receipt = _verify_wakeup_receipt(
                    report_path, enemy_plan_path, config.wakeup_event, output_event,
                    enemy_plan["wakeup_fallbacks"],
                )
                shutil.copyfile(report_path, stage / WAKEUP_REPORT_NAME)
        else:
            if boss:
                boss_report = _build_bosses(
                    config, runner, stage=stage, item_binder=item_binder,
                    ordinary_plan_path=None, ordinary_plan=None,
                    enemy_seed=config.seed, source_hashes=source_hashes)
                enemy_receipt = _read_object(stage / SCALING_REPORT_NAME, "boss scaling receipt")
                (stage / "dvdroot_ps4/script.json").rename(stage / "enemy-ai-receipt.json")
            else:
                stage.mkdir()
                final_binder = stage / GAMEPARAM_PATH
                final_binder.parent.mkdir(parents=True)
                shutil.copyfile(item_binder, final_binder)

        if not (stage / GAMEPARAM_PATH).is_file():
            raise ValueError("standalone build produced no composed parameter archive")
        if item_plan_path is not None:
            shutil.copyfile(item_plan_path, stage / "standalone-item-plan.json")
        if enemy_plan_path is not None:
            shutil.copyfile(enemy_plan_path, stage / "standalone-enemy-plan.json")
        if item_receipt is not None:
            _write_json(stage / "item-writer-receipt.json", item_receipt)

        enhancements: dict[str, Any] | None = None
        if config.rules is not None:
            enhancements = apply_enhancements(
                stage, rules=config.rules, seed=config.seed, gameparam=config.gameparam,
                item_plan=item_plan, enemy_plan=enemy_plan, item_text=config.item_text,
                sfx=config.effect_banks, characters=config.effect_characters,
                spot_events=config.spot_events,
                boss_plan=_read_object(stage / BOSS_PLAN_NAME, "boss plan") if boss else None,
                log=lambda line: print(line, file=sys.stderr))

        tool_hashes = {}
        if config.rules is not None:
            tool_hashes["enhancements"] = _planner_hash("bb_enhancements")
        if config.randomize_items:
            assert config.item_writer is not None
            tool_hashes.update({
                "award_catalog": _hash_file(CATALOG_PATH),
                "item_writer": _hash_file(config.item_writer),
                "item_planner": _planner_hash("bb_standalone"),
            })
        if config.enemy_options.enabled:
            assert config.enemy_writer is not None
            tool_hashes.update(
                {
                    "enemy_writer": _hash_file(config.enemy_writer),
                    "enemy_inventory": enemy_inventory_sha256,
                    "enemy_planner": _planner_hash("bb_enemizer"),
                    "enemy_tags": _hash_file(ROOT / "research/enemizer/enemy_tags.json"),
                    "enemy_slot_policy": _hash_file(ROOT / "research/enemizer/slot_policy.json"),
                    "enemy_facts": _hash_file(player_inputs / "archetype-facts.json"),
                }
            )
            if config.enemy_options.expanded_coverage:
                tool_hashes.update({
                    f"enemy_release_{tranche}": _hash_file(
                        RELEASE_ROOT / f"release_{tranche}.json")
                    for tranche in releases
                })
            if scaling_params_sha256 is not None:
                tool_hashes["enemy_scaling_params"] = scaling_params_sha256
        options: dict[str, Any] = {
            "items": asdict(config.item_options),
            "enemies": asdict(config.enemy_options),
        }
        if not config.randomize_items:
            options["items"]["enabled"] = False
        if config.delivers_effects:
            options["enemies"]["effects"] = "all"
        if boss:
            options["bosses"] = boss_option_record(config.boss_options)
            assert config.enemy_writer is not None
            tool_hashes["boss_writer"] = _hash_file(config.enemy_writer)
            tool_hashes["boss_builder"] = _boss_builder_hash()
            tool_hashes.update({f"boss_data/{path.name}": _hash_file(path)
                                for path in _boss_data_files()})
        identity = {
            "format": BUILD_FORMAT,
            "seed": config.seed,
            "runtime": config.runtime,
            "generator_build": item_plan.get("generator_build") if item_plan else None,
            "options": options,
            "source_hashes": source_hashes,
            "tool_hashes": tool_hashes,
            "item_plan_sha256": (
                _hash_file(stage / "standalone-item-plan.json") if item_plan_path else None),
            "enemy_plan_sha256": (
                None
                if enemy_plan_path is None
                else _hash_file(stage / "standalone-enemy-plan.json")
            ),
        }
        if config.rules is not None:
            identity["rules"] = config.rules.record()
        if boss:
            identity["boss_plan_sha256"] = _hash_file(stage / BOSS_PLAN_NAME)
            identity["boss_report_sha256"] = _hash_file(stage / BOSS_REPORT_NAME)
        _write_json(stage / "standalone-build-identity.json", identity)
        _assert_sources_unchanged(physical_snapshot)
        receipt = {
            "format": RECEIPT_FORMAT,
            "applied": True,
            "identity_sha256": _hash_file(stage / "standalone-build-identity.json"),
            "source_hashes": source_hashes,
            "composed_gameparam_sha256": _hash_file(stage / GAMEPARAM_PATH),
            "item_writer": item_receipt,
            "enemy_writer": enemy_receipt,
            "wakeup_writer": wakeup_receipt,
            "files": _file_records(stage),
        }
        if enhancements is not None:
            receipt["enhancements"] = {
                key: enhancements[key] for key in ("format", "shops", "files")}
        if boss_report is not None:
            receipt["boss_writer"] = {
                "format": boss_report["format"],
                "report_sha256": _hash_file(stage / BOSS_REPORT_NAME),
                "pool": config.boss_options.pool,
                **({"bosses": list(config.boss_options.bosses)} if config.boss_options.pool == "custom" else {}),
                "encounter_event_files": sorted(
                    row["destination_event_file"] for row in boss_report["encounters"]),
                "runtime_validated": False,
            }
        _write_json(stage / "standalone-build-receipt.json", receipt)
        # A same-parent rename publishes either the complete build or nothing.
        stage.rename(config.output)
        return receipt
    except Exception:
        if stage.is_dir():
            shutil.rmtree(stage)
        raise
    finally:
        if work.is_dir():
            shutil.rmtree(work)


def _parse_args(argv: Sequence[str] | None) -> BuildConfig:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", required=True)
    parser.add_argument("--gameparam", type=Path, required=True)
    parser.add_argument("--paramdef", type=Path, required=True)
    parser.add_argument("--item-writer", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--dotnet", type=Path)
    parser.add_argument("--randomize-items", dest="randomize_items", action="store_true", default=True)
    parser.add_argument("--no-randomize-items", dest="randomize_items", action="store_false")
    parser.add_argument("--include-dlc", action="store_true")
    parser.add_argument("--reduced-item-pool", action="store_true")
    parser.add_argument(
        "--goal",
        choices=("submit_to_gehrman", "refuse_gehrman", "moon_presence"),
        default="moon_presence",
    )
    parser.add_argument("--randomize-enemies", action="store_true")
    parser.add_argument("--enemy-seed")
    parser.add_argument("--maps", type=Path)
    parser.add_argument("--enemy-rng-version", choices=("legacy-v1", "slot-v2"),
                        default="slot-v2", help="ordinary enemy algorithm (default: slot-v2)")
    parser.add_argument("--enemy-scripts", type=Path)
    parser.add_argument("--enemy-writer", type=Path)
    parser.add_argument(
        "--enemy-inventory", type=Path,
        help="ordinary enemy inventory instead of the bundled one (not with --shuffle-bosses)",
    )
    parser.add_argument("--wakeup-event", type=Path)
    parser.add_argument("--preserve-locomotion", action="store_true")
    parser.add_argument("--normalize-enemy-scaling", dest="normalize_enemy_scaling",
                        action="store_true", default=True,
                        help="normalize enemy scaling (default: on)")
    parser.add_argument("--no-normalize-enemy-scaling", dest="normalize_enemy_scaling",
                        action="store_false", help="keep the original enemy scaling")
    parser.add_argument("--expanded-coverage", action="store_true")
    parser.add_argument("--randomize-bosses", "--shuffle-bosses", dest="randomize_bosses",
                        action="store_true", help="compose the reviewed boss shuffle")
    parser.add_argument("--boss-pool", choices=BOSS_POOLS,
                        help="reviewed (default), the experimental good pool, or custom")
    parser.add_argument("--bosses", help="custom pool: comma-separated boss families or preset:<name>")
    parser.add_argument("--no-winter-lanterns", action="store_true",
                        help="replace Winter Lanterns' normal spawns (requires --shuffle-bosses)")
    parser.add_argument("--boss-events", type=Path,
                        help="original event directory (map EMEVD, common, and Chalice for good)")
    parser.add_argument("--boss-sfx", type=Path, help="original sfx directory (*.ffxbnd.dcx)")
    parser.add_argument("--boss-characters", type=Path,
                        help="original chr directory (c*.anibnd.dcx)")
    parser.add_argument(
        "--apply", action="store_true", help="write a new verified overlay directory"
    )
    args = parser.parse_args(argv)
    if not args.apply:
        parser.error("refusing to build without --apply")
    paths = {
        name: value.resolve()
        for name, value in vars(args).items()
        if isinstance(value, Path)
    }
    return BuildConfig(
        seed=args.seed,
        gameparam=paths["gameparam"],
        paramdef=paths["paramdef"],
        item_writer=paths.get("item_writer"),
        output=paths["output"],
        dotnet=paths.get("dotnet"),
        item_options=StandaloneOptions(
            include_dlc=args.include_dlc,
            full_item_pool=not args.reduced_item_pool,
            goal=args.goal,
        ),
        enemy_options=EnemyOptions(
            enabled=args.randomize_enemies,
            seed=args.enemy_seed,
            rng_version=args.enemy_rng_version,
            allow_tier_mixing=True,
            preserve_locomotion=args.preserve_locomotion,
            normalize_scaling=args.normalize_enemy_scaling,
            expanded_coverage=args.expanded_coverage,
        ),
        maps=paths.get("maps"),
        scripts=paths.get("enemy_scripts"),
        enemy_writer=paths.get("enemy_writer"),
        enemy_inventory=paths.get("enemy_inventory"),
        wakeup_event=paths.get("wakeup_event"),
        boss_options=BossOptions(
            enabled=args.randomize_bosses,
            pool=args.boss_pool or "reviewed",
            no_winter_lanterns=args.no_winter_lanterns,
            bosses=_selected_bosses(args.bosses),
        ),
        events=paths.get("boss_events"),
        sfx=paths.get("boss_sfx"),
        characters=paths.get("boss_characters"),
        randomize_items=args.randomize_items,
    )


def _selected_bosses(value: str | None) -> tuple[str, ...]:
    if not value:
        return ()
    from tools.bb_enemizer.boss_selection import normalize_selection

    return normalize_selection(value.split(","))


def main(argv: Sequence[str] | None = None) -> int:
    config = _parse_args(argv)
    receipt = build(config)
    print(f"Verified standalone overlay built: {config.output}")
    print(f"Seed: {config.seed}; verified files: {len(receipt['files'])}")
    print(f"Build receipt: {config.output / 'standalone-build-receipt.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
