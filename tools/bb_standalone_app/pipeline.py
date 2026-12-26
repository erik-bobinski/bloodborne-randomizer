"""Validate choices and build verified standalone desktop runs.

The builder owns planning and native writes. This module resolves folders and
stages update-over-base sources in the app's work directory. shadPS4 receives
a verified inactive BBLauncher export; BBPort receives a loose-file package;
bbhost receives an isolated offline profile. It never writes to the game
folder or an existing save.
"""
from __future__ import annotations

import collections
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, Collection, Mapping, Sequence

from .install import (
    ACTIVE_MODS_DIR_NAME, CHALICE_DONOR_SERIALS, SERIAL, GameFolders, GameInputs,
    MissingGameFiles, SetupError,
    check_game_inputs, require_separate, resolve_game_folder, resolve_mods_folder,
    resolve_bbport_mods_folder,
)
from .settings import BOSS_POOLS, GOALS, RUNTIMES, AppDirs, AppSettings
from .version import product_version
from tools.bb_enhancements.rules import Rules

ITEM_WRITER_NAME = "BBStandaloneItemWriter" + (".exe" if os.name == "nt" else "")
ENEMY_WRITER_NAME = "BBStandaloneEnemyWriter" + (".exe" if os.name == "nt" else "")
GOAL_LABELS = {
    "moon_presence": "Childhood's Beginning (Moon Presence)",
    "refuse_gehrman": "Yharnam Sunrise (refuse Gehrman)",
    "submit_to_gehrman": "Honoring Wishes (submit to Gehrman)",
}
BOSS_POOL_LABELS = {
    "reviewed": "Vanilla bosses",
    "custom": "Choose bosses (experimental)",
}
from tools.bb_enemizer.boss_selection import ARENA_LABELS, BOSS_LABELS  # noqa: E402
SEED_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
MAX_SEED_LENGTH = 64
CREATE_NO_WINDOW = 0x08000000
Log = Callable[[str], None]


def roll_seed(choice: Callable[[str], str] = secrets.choice) -> str:
    """A short, unambiguous random seed such as ``K7QF2-M9XRA``."""
    letters = "".join(choice(SEED_ALPHABET) for _ in range(10))
    return f"{letters[:5]}-{letters[5:]}"


def clean_seed(raw: str, label: str = "Seed") -> str:
    seed = raw.strip()
    if not seed:
        raise SetupError(f"{label} is empty. Type one or press Roll.")
    if len(seed) > MAX_SEED_LENGTH:
        raise SetupError(f"{label} is longer than {MAX_SEED_LENGTH} characters.")
    if any(ord(character) < 32 for character in seed):
        raise SetupError(f"{label} contains control characters.")
    return seed


@dataclass(frozen=True)
class RandomizerRequest:
    """Everything the player chose for one Randomize click."""

    game_folder: str
    mods_folder: str
    seed: str
    runtime: str = "shadps4"
    bbhost_executable: str = ""
    bbhost_game_root: str = ""
    bbhost_eboot: str = ""
    include_dlc: bool = False
    goal: str = "moon_presence"
    randomize_items: bool = True
    randomize_enemies: bool = False
    randomize_bosses: bool = False
    boss_pool: str = "reviewed"
    no_winter_lanterns: bool = False
    enemy_rng_version: str = "slot-v2"
    boss_selection: tuple[str, ...] = ()
    rules: Rules | None = None

    @property
    def shuffles_shops(self) -> bool:
        return self.rules is not None and self.randomize_items and self.rules.uses_item_names

    @property
    def offers_weapons(self) -> bool:
        return self.rules is not None and self.randomize_items and self.rules.random_starting_weapons

    @property
    def delivers_effects(self) -> bool:
        return self.rules is not None and self.randomize_enemies

    @property
    def shuffle_bosses(self) -> bool:
        """Retain the builder's name for the independent boss choice."""
        return self.randomize_bosses

    @classmethod
    def from_settings(
        cls, settings: AppSettings, *, seed: str
    ) -> "RandomizerRequest":
        return cls(
            game_folder=settings.game_folder,
            mods_folder=(settings.bbport_mods_folder if settings.runtime == "bbport"
                         else settings.mods_folder),
            seed=seed,
            runtime=settings.runtime,
            bbhost_executable=settings.bbhost_executable,
            bbhost_game_root=settings.bbhost_game_root,
            bbhost_eboot=settings.bbhost_eboot,
            include_dlc=settings.include_dlc,
            goal=settings.goal,
            randomize_items=settings.randomize_items,
            randomize_enemies=settings.randomize_enemies,
            randomize_bosses=settings.randomize_bosses,
            boss_pool=settings.boss_pool,
            no_winter_lanterns=settings.randomize_enemies and settings.no_winter_lanterns,
            enemy_rng_version=settings.enemy_rng_version,
            boss_selection=tuple(settings.boss_selection),
            rules=settings.rules(),
        )

    def summary(self) -> list[str]:
        lines = [
            f"Seed: {self.seed}",
            f"Runtime: {self.runtime}",
            f"Goal: {GOAL_LABELS.get(self.goal, self.goal)}",
            f"Include DLC: {'yes' if self.include_dlc else 'no'}",
            f"Randomize items: {'yes' if self.randomize_items else 'no'}",
            f"Shuffle shops and quest gifts: {'yes' if self.shuffles_shops else 'no'}",
            f"Randomize enemies: {'yes' if self.randomize_enemies else 'no'}",
            f"Randomize bosses: {'yes' if self.randomize_bosses else 'no'}",
        ]
        if self.randomize_bosses:
            pool, selection = boss_choice(self.boss_pool, self.boss_selection, checked=False)
            lines += [
                f"  Enemy algorithm: {self.enemy_rng_version}",
                f"  Boss pool: {BOSS_POOL_LABELS.get(pool, pool)}",
            ]
            if pool == "custom":
                lines.append(f"  Bosses ({len(selection)}): " + ", ".join(
                    BOSS_LABELS.get(boss, boss) for boss in selection))
        if self.randomize_enemies:
            lines.append(f"  No Winter Lanterns: {'yes' if self.no_winter_lanterns else 'no'}")
        return lines


@dataclass(frozen=True)
class PreparedRun:
    seed: str
    folders: GameFolders
    inputs: GameInputs
    mods: Path | None  # None for the command line, which exports separately
    item_writer: Path | None
    enemy_writer: Path | None


def prepare_inputs(
    request: RandomizerRequest, *, package_root: Path, supplied: Collection[str] = (),
    item_writer: Path | None = None, enemy_writer: Path | None = None,
) -> PreparedRun:
    """Resolve the game folder, its original files and the native writers.

    Shared by the desktop app and the command line so both read the same
    update-over-base files.  ``supplied`` inputs and writer overrides are the
    command line's development overrides; the builder checks those itself.
    """
    seed = clean_seed(request.seed)
    if request.goal not in GOALS:
        raise SetupError(f"Unknown goal: {request.goal}")
    if request.runtime not in RUNTIMES:
        raise SetupError(f"Unknown runtime: {request.runtime}")
    if request.runtime == "bbhost" and request.randomize_enemies:
        raise SetupError("Offline bbhost owns ordinary enemy randomization. "
                         "Turn off Randomize ordinary enemies in this app.")
    if not (request.randomize_items or request.randomize_enemies or request.randomize_bosses):
        raise SetupError("Choose at least one category to randomize.")
    if request.no_winter_lanterns and not request.randomize_enemies:
        raise SetupError("No Winter Lanterns works only together with Randomize enemies.")
    if request.boss_pool not in BOSS_POOLS:
        raise SetupError(f"Unknown boss pool: {request.boss_pool}")
    pool, selection = boss_choice(request.boss_pool, request.boss_selection,
                                  checked=request.randomize_bosses)
    folders = resolve_game_folder(request.game_folder, include_updates=request.runtime != "bbport")
    require_boss_pool_support(folders, request.randomize_bosses, pool, selection)
    if request.randomize_bosses and pool == "custom":
        check_boss_selection(selection, seed)
    inputs = check_game_inputs(
        folders, randomize_enemies=request.randomize_enemies,
        expanded_coverage=request.randomize_enemies,
        shuffle_bosses=request.shuffle_bosses, boss_pool=pool, boss_selection=selection,
        no_winter_lanterns=request.no_winter_lanterns, supplied=supplied,
        shuffle_shops=request.shuffles_shops, enemy_effects=request.delivers_effects,
        dream_script=request.offers_weapons)
    tools = package_root / "tools"
    bundled = [] if item_writer is not None or not request.randomize_items else [tools / ITEM_WRITER_NAME]
    if (request.randomize_enemies or request.randomize_bosses) and enemy_writer is None:
        bundled.append(tools / ENEMY_WRITER_NAME)
    for writer in bundled:
        if not writer.is_file() or writer.is_symlink():
            raise SetupError(
                f"The randomizer is missing {writer.name} next to it ({writer}). "
                "Re-extract the whole download into a new folder."
            )
    item = (item_writer or tools / ITEM_WRITER_NAME) if request.randomize_items else None
    enemy = (enemy_writer or tools / ENEMY_WRITER_NAME) if (request.randomize_enemies or request.randomize_bosses) else None
    return PreparedRun(seed, folders, inputs, None, item, enemy)


def boss_choice(pool: str, selection: Sequence[str] = (), *,
                checked: bool = True) -> tuple[str, tuple[str, ...]]:
    """The builder's pool and boss selection for a request.

    The former "Only the good bosses" pool is now the Good preset of a custom
    selection. ``checked=False`` tolerates an invalid selection that is unused
    because boss shuffle is off.
    """
    from tools.bb_enemizer.boss_selection import normalize_selection

    if pool == "good":
        return "custom", normalize_selection(["preset:good"])
    if pool != "custom":
        return "reviewed", ()
    try:
        return "custom", normalize_selection(selection)
    except ValueError as error:
        if not checked:
            return "custom", ()
        raise SetupError(f"Boss selection: {error}.") from error


def check_boss_selection(selection: Sequence[str], seed: str = "check") -> None:
    """Refuse, before any file is copied, a selection that cannot fill every arena."""
    from tools.bb_enemizer.boss_selection import selection_problem

    problem = selection_problem(selection, seed)
    if problem:
        raise SetupError(problem)


def require_boss_pool_support(folders: GameFolders, randomize_bosses: bool,
                              boss_pool: str, selection: Sequence[str] = ()) -> None:
    """Require a supported release before resolving its Chalice donor files."""
    from tools.bb_enemizer.boss_selection import CHALICE_FAMILIES
    from tools.build_standalone_randomizer import uses_chalice

    if not randomize_bosses or folders.serial in CHALICE_DONOR_SERIALS:
        return
    if uses_chalice(boss_pool, selection):
        chosen = [BOSS_LABELS[boss] for boss in selection if boss in CHALICE_FAMILIES]
        raise SetupError(
            f"Chalice Dungeon bosses are not available for unsupported release {folders.serial}. "
            "Use CUSA03173 or CUSA00900 1.09. Selected bosses: " + ", ".join(chosen) + ".")


def preflight(request: RandomizerRequest, *, package_root: Path, dirs: AppDirs) -> PreparedRun:
    """Check everything that can be checked before any file is written."""
    prepared = prepare_inputs(request, package_root=package_root)
    protected = [("The game folder", root) for root in prepared.folders.protected_roots()]
    if request.runtime in ("shadps4", "bbport"):
        mods = (resolve_bbport_mods_folder(request.mods_folder) if request.runtime == "bbport"
                else resolve_mods_folder(request.mods_folder))
        require_separate(mods, protected)
        library = (("BBPort's mods folder", mods) if request.runtime == "bbport"
                   else ("BBLauncher's folder", mods.parent))
        require_separate(dirs.root, protected + [library])
        return replace(prepared, mods=mods)
    from tools.bbhost_compat import EBOOT_SHA256, probe_binary

    for label, value, directory in (
        ("bbhost executable", request.bbhost_executable, False),
        ("bbhost merged 1.09 app0", request.bbhost_game_root, True),
        ("decrypted 1.09 eboot", request.bbhost_eboot, False),
    ):
        if not value.strip():
            raise SetupError(f"Choose the {label} for offline bbhost.")
        path = Path(value).expanduser()
        if not (path.is_dir() if directory else path.is_file()) or path.is_symlink():
            raise SetupError(f"The {label} is missing or invalid: {path}")
    game_root = Path(request.bbhost_game_root).resolve()
    if not (game_root / "dvdroot_ps4").is_dir():
        raise SetupError("bbhost app0 must contain the merged Bloodborne 1.09 dvdroot_ps4.")
    bb_game = resolve_game_folder(game_root)
    if bb_game.base != game_root or bb_game.patch is not None:
        raise SetupError("bbhost app0 must be a separate merged 1.09 folder, "
                         "with update files already applied.")
    eboot = Path(request.bbhost_eboot).resolve()
    if _file_sha256(eboot) != EBOOT_SHA256:
        raise SetupError("bbhost requires its supported decrypted Bloodborne 1.09 eboot.")
    try:
        capable = probe_binary(Path(request.bbhost_executable))
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        raise SetupError(f"Could not check the patched bbhost capability: {error}") from error
    if not capable:
        raise SetupError("This bbhost lacks the audited offline composition capability. "
                         "Build the pinned patched bbhost before using this runtime.")
    require_separate(dirs.root, protected + [("bbhost app0", game_root)])
    return prepared


def describe_game_folder(settings: AppSettings) -> str:
    """One status line for the game folder, checked for the chosen options.

    Raises :class:`SetupError` with a short, plain message; the full list of
    missing files is left for the run log.
    """
    folders = resolve_game_folder(settings.game_folder, include_updates=settings.runtime != "bbport")
    enemies = settings.randomize_enemies
    bosses = settings.randomize_bosses
    pool, selection = boss_choice(settings.boss_pool, settings.boss_selection, checked=bosses)
    require_boss_pool_support(folders, bosses, pool, selection)
    try:
        check_game_inputs(
            folders, randomize_enemies=enemies, expanded_coverage=enemies,
            shuffle_bosses=bosses, boss_pool=pool, boss_selection=selection,
            no_winter_lanterns=enemies and settings.no_winter_lanterns,
            shuffle_shops=settings.randomize_items and settings.rules().uses_item_names,
            enemy_effects=enemies,
            dream_script=settings.randomize_items and settings.rules().random_starting_weapons)
    except MissingGameFiles as error:
        count = len(error.missing)
        raise SetupError(
            f"Bloodborne 1.09 found, but {count} game file{'s' if count != 1 else ''} the "
            f"chosen options read {'are' if count != 1 else 'is'} missing (for example "
            f"{error.missing[0]}). Make sure the game is fully installed and extracted."
        ) from error
    layers = (f"base game + update folder {folders.patch.name}" if folders.patch
              else "1.09 install")
    region = ("" if folders.serial == SERIAL
              else f" {folders.serial}: supported; not yet gameplay tested.")
    return f"Bloodborne found ({layers}). Every game file the chosen options read is here.{region}"


def describe_mods_folder(selected: str, runtime: str = "shadps4") -> tuple[Path, str]:
    """The resolved Mods folder and its status line; raises :class:`SetupError`."""
    if runtime == "bbport":
        mods = resolve_bbport_mods_folder(selected)
        return mods, ("Experimental BBPort support. Close BBPort before randomizing. New folders "
                      "are enabled automatically; disable older randomizer packages "
                      "in Mods & patches before playing.")
    mods = resolve_mods_folder(selected)
    return mods, "BBLauncher's Mods folder. New packages are added here, inactive."


def _override(request: RandomizerRequest, folder: Path | None, suffix: str) -> dict[str, Path]:
    if folder is None or not (request.delivers_effects or request.offers_weapons):
        return {}
    return {path.name: path for path in sorted(folder.glob(f"*{suffix}")) if path.is_file()}


def build_config(
    request: RandomizerRequest, prepared: PreparedRun, *, output: Path,
    maps: Path | None = None, scripts: Path | None = None,
    events: Path | None = None, sfx: Path | None = None, characters: Path | None = None,
):
    """Map the player's choices onto the standalone builder's configuration.

    The full item pool, scaling normalization and full enemy coverage are not
    choices: their alternatives only make a seed blander or less fair.
    """
    from tools.bb_standalone import StandaloneOptions
    from tools.build_standalone_randomizer import BossOptions, BuildConfig, EnemyOptions

    enemies = request.randomize_enemies
    bosses = request.shuffle_bosses
    pool, selection = boss_choice(request.boss_pool, request.boss_selection)
    boss_options = (BossOptions(enabled=True, pool=pool, bosses=selection,
                                no_winter_lanterns=request.no_winter_lanterns)
                    if bosses else BossOptions())
    return BuildConfig(
        seed=prepared.seed,
        gameparam=prepared.inputs.gameparam,
        paramdef=prepared.inputs.paramdef,
        item_writer=prepared.item_writer,
        output=output,
        runtime=request.runtime,
        randomize_items=request.randomize_items,
        item_options=StandaloneOptions(
            include_dlc=request.include_dlc,
            full_item_pool=True,
            goal=request.goal,
            # Darkbeast Paarl and the kidnapping route count like any other area.
            alternate_hypogean_gaol_routes=request.rules is not None,
            snatcher_abduction=(request.rules is None or request.rules.keep_snatcher
                                or not enemies),
        ),
        enemy_options=EnemyOptions(
            enabled=enemies,
            seed=None,  # one seed drives items and enemies
            rng_version=request.enemy_rng_version,
            allow_tier_mixing=True,
            preserve_locomotion=request.rules is not None and request.rules.preserve_locomotion,
            normalize_scaling=request.rules is None or request.rules.normalize_scaling,
            expanded_coverage=enemies,
        ),
        maps=maps if enemies or bosses else None,
        scripts=scripts if enemies or bosses else None,
        enemy_writer=prepared.enemy_writer if enemies or bosses else None,
        # A boss build applies the wakeup fallbacks from its event folder.
        wakeup_event=prepared.inputs.wakeup_event if enemies and not bosses else None,
        boss_options=boss_options,
        events=events if bosses else None,
        sfx=sfx if bosses else None,
        characters=characters if bosses else None,
        rules=request.rules,
        item_text=prepared.inputs.item_text,
        # A command-line override folder stands in for the game's own.
        effect_banks=prepared.inputs.effect_banks or _override(request, sfx, ".ffxbnd.dcx"),
        effect_characters=(prepared.inputs.effect_characters
                           or _override(request, characters, ".anibnd.dcx")),
        spot_events=prepared.inputs.spot_events or _override(request, events, ".emevd.dcx"),
    )


class RunCancelled(Exception):
    """The player stopped the run; the pipeline removes what it wrote."""


def _kill_tree(process: Any) -> None:
    """Stop a helper and every program it started (writers run under it)."""
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW,
                           check=False)
        else:
            process.kill()
    except OSError:
        pass


class CancelToken:
    """Lets the window stop a run between steps and kill the running helper."""

    def __init__(self, kill: Callable[[Any], None] = _kill_tree) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._process: Any = None
        self._kill = kill

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def check(self) -> None:
        if self._event.is_set():
            raise RunCancelled("Randomizing was stopped.")

    def cancel(self) -> None:
        self._event.set()
        with self._lock:
            process = self._process
        if process is not None:
            self._kill(process)

    def attach(self, process: Any) -> None:
        with self._lock:
            self._process = process
        if self._event.is_set():
            self._kill(process)

    def detach(self) -> None:
        with self._lock:
            self._process = None


TAIL_LINES = 200


def subprocess_runner(
    log: Log, *, popen: Callable[..., Any] = subprocess.Popen, windows: bool | None = None,
    cancel: CancelToken | None = None,
) -> Callable[..., subprocess.CompletedProcess]:
    """A builder runner that streams child output to ``log`` without consoles.

    The builder normally forwards child output to its own stderr, which a
    windowed executable does not have, and Windows would open a console for
    every native writer.  This keeps the builder's call contract (``check``,
    ``capture_output``) while piping output into the app's log instead.  A
    failure carries the helper's last lines, so the player sees why; a
    ``cancel`` token can kill the running helper.
    """
    hide = os.name == "nt" if windows is None else windows

    def run(command: Sequence[str], *, cwd: Any = None, check: bool = False,
            capture_output: bool = False, **_ignored: Any) -> subprocess.CompletedProcess:
        arguments = [str(part) for part in command]
        log(f"> {Path(arguments[0]).name} {' '.join(arguments[1:2])}".rstrip())
        options: dict[str, Any] = {
            "cwd": cwd, "stdin": subprocess.DEVNULL, "text": True,
            "encoding": "utf-8", "errors": "replace",
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE if capture_output else subprocess.STDOUT,
        }
        if hide:
            options["creationflags"] = CREATE_NO_WINDOW
        if cancel is not None:
            cancel.check()
        process = popen(arguments, **options)
        if cancel is not None:
            cancel.attach(process)
        tail: collections.deque[str] = collections.deque(maxlen=TAIL_LINES)
        try:
            if capture_output:
                stdout, stderr = process.communicate()
                for line in (stderr or "").splitlines():
                    log(f"  {line}")
                    tail.append(line)
            else:
                stdout = stderr = None
                assert process.stdout is not None
                for line in process.stdout:
                    log(f"  {line.rstrip()}")
                    tail.append(line.rstrip())
                process.wait()
        finally:
            if cancel is not None:
                cancel.detach()
        if cancel is not None:
            cancel.check()
        if check and process.returncode:
            raise subprocess.CalledProcessError(
                process.returncode, arguments,
                stdout if capture_output else "\n".join(tail),
                "\n".join(tail) if capture_output else None)
        return subprocess.CompletedProcess(arguments, process.returncode, stdout, stderr)

    return run


class RunLog:
    """Timestamped run log mirrored to a file for support requests."""

    def __init__(self, path: Path, sink: Log | None = None,
                 clock: Callable[[], float] = time.time) -> None:
        self.path = path
        self.sink = sink
        self._clock = clock
        self._lines: list[str] = []
        path.parent.mkdir(parents=True, exist_ok=True)

    def __call__(self, message: str) -> None:
        stamp = time.strftime("%H:%M:%S", time.localtime(self._clock()))
        for line in str(message).splitlines() or [""]:
            entry = f"[{stamp}] {line}"
            self._lines.append(entry)
            try:
                with self.path.open("a", encoding="utf-8") as stream:
                    stream.write(entry + "\n")
            except OSError:
                pass
            if self.sink is not None:
                self.sink(entry)

    def text(self) -> str:
        return "\n".join(self._lines) + ("\n" if self._lines else "")


def new_run_log(dirs: AppDirs, sink: Log | None = None,
                clock: Callable[[], float] = time.time) -> RunLog:
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(clock()))
    return RunLog(dirs.logs / f"randomize-{stamp}-{uuid.uuid4().hex[:6]}.log", sink, clock)


@dataclass(frozen=True)
class RunResult:
    package_name: str
    package_path: Path
    receipt_path: Path
    overlay_path: Path
    seed: str
    reused_existing: bool = False
    runtime: str = "shadps4"
    launch_spec: Mapping[str, Any] | None = None

    def activation_message(self) -> str:
        if self.runtime == "bbport":
            return (f"Created and verified {self.package_name} in {self.package_path.parent}.\n\n"
                    "Open BBPort's Mods & patches page, enable Load mods and select this "
                    "mods folder. New folders are enabled automatically. Keep only this "
                    "randomizer package enabled; disable older seeds and conflicting mods. "
                    "Lower entries load later and win conflicts. Then play through BBPort. "
                    "BBPort support is experimental. Linux upstream gameplay remains "
                    "unverified; Windows fork playtests do not establish upstream compatibility.")
        if self.runtime == "bbhost":
            return (f"Prepared {self.package_name} for offline bbhost. The generated "
                    "files and isolated config passed their checks; in-game behavior "
                    "has not been verified here.\n\n"
                    "Use Launch bbhost to start the audited patched host with this "
                    "isolated profile. bbhost randomizes ordinary enemies within each "
                    "area; item and boss changes come only from this build. Disabled "
                    "item and boss categories, shops and Chalice randomization stay "
                    "vanilla. Multiplayer is unavailable in this mode.")
        if self.reused_existing:
            lead = (f"This seed and these options were already exported as "
                    f"{self.package_name}, and it verified unchanged.")
        else:
            lead = f"Done. Created and verified the mod package {self.package_name}."
        return (
            f"{lead}\n\nNext: close Bloodborne if it is running, open BBLauncher, "
            f"go to its Mod Manager and activate \"{self.package_name}\". Deactivate "
            "any other randomizer packages first. Then start the game from BBLauncher."
        )


def _safe_name(seed: str) -> str:
    value = re.sub(r"[^A-Za-z0-9._-]+", "-", seed.strip()).strip(" .-_")
    return (value or "seed")[:32]


def _never_cancelled() -> None:
    return None


def _stage_directory(files: Mapping[str, Path], destination: Path,
                     check: Callable[[], None] = _never_cancelled) -> Path:
    destination.mkdir(parents=True)
    for source in files.values():
        check()
        shutil.copyfile(source, destination / source.name)
    return destination


def _stage_tree(files: Mapping[str, Path], destination: Path,
                check: Callable[[], None] = _never_cancelled) -> Path:
    """Copy files to their relative paths (e.g. Chalice maps in sub-folders)."""
    destination.mkdir(parents=True, exist_ok=True)
    for relative, source in files.items():
        target = destination.joinpath(*Path(relative).parts)
        if destination not in target.parents or ".." in Path(relative).parts:
            raise SetupError(f"Refusing to stage an escaping game path: {relative}")
        target.parent.mkdir(parents=True, exist_ok=True)
        check()
        shutil.copyfile(source, target)
    return destination


SOURCE_DIRECTORIES = ("maps", "scripts", "events", "sfx", "characters")


def stage_sources(
    request: RandomizerRequest, inputs: GameInputs, staging: Path, log: Log, *,
    supplied: Mapping[str, Path] | None = None, check: Callable[[], None] = _never_cancelled,
) -> dict[str, Path | None]:
    """Copy the update-over-base originals a build reads into ``staging``.

    Returns :func:`build_config`'s source directories.  A directory named in
    ``supplied`` (a command-line development override) is used as given.
    Shared by the desktop app and the command line.
    """
    given = dict(supplied or {})
    sources: dict[str, Path | None] = {name: given.get(name) for name in SOURCE_DIRECTORIES}
    if not (request.randomize_enemies or request.randomize_bosses):
        return sources
    log(f"Copying {len(inputs.maps)} map and "
        f"{len(inputs.scripts)} AI script files (update over base)...")
    if sources["maps"] is None:
        sources["maps"] = _stage_directory(inputs.maps, staging / "MapStudio", check)
    if sources["scripts"] is None:
        sources["scripts"] = _stage_directory(inputs.scripts, staging / "script", check)
    if request.shuffle_bosses:
        log(f"Copying {len(inputs.events)} event, {len(inputs.sfx)} effect and "
            f"{len(inputs.characters)} animation files for boss shuffle "
            "(update over base; this needs a few GB of free space)...")
        if inputs.chalice_maps and "maps" not in given:
            _stage_tree(inputs.chalice_maps, staging / "MapStudio", check)
        for name, files, directory in (("events", inputs.events, "event"),
                                       ("sfx", inputs.sfx, "sfx"),
                                       ("characters", inputs.characters, "chr")):
            if sources[name] is None:
                sources[name] = _stage_tree(files, staging / directory, check)
    return sources


# "ValueError: ...", "FileNotFoundException: ...", "error: ..." (argparse).
ERROR_LINE = re.compile(r"(?:Error|Exception):|^Error\b", re.IGNORECASE)


def last_error_line(output: str | None) -> str | None:
    """The helper's own reason for failing: its last error line, else last line."""
    lines = [line.strip() for line in (output or "").splitlines() if line.strip()]
    for line in reversed(lines):
        if ERROR_LINE.search(line):
            return line
    return lines[-1] if lines else None


def explain_failure(error: BaseException) -> str:
    """Turn a pipeline exception into a message a player can act on."""
    if isinstance(error, RunCancelled):
        return "Randomizing was stopped. Nothing was added to BBLauncher."
    if isinstance(error, SetupError):
        return str(error)
    if isinstance(error, subprocess.CalledProcessError):
        command = error.cmd if isinstance(error.cmd, (list, tuple)) else [str(error.cmd)]
        program = Path(str(command[0])).name if command else "a helper program"
        reason = last_error_line(error.stderr) or last_error_line(error.output)
        return (f"A randomizer step ({program}) failed with exit code {error.returncode}."
                + (f"\n\n{reason}" if reason else "")
                + "\n\nThe log has the full output; please include the log file if you "
                "report this.")
    message = str(error)
    lowered = message.casefold()
    if "already exists in bblauncher's active mods directory" in lowered:
        return ("A package with this exact seed and options is already active in "
                "BBLauncher. Nothing to do: start the game from BBLauncher, or pick a "
                f"different seed.\n\nDetails: {message}")
    if "refusing to overwrite existing bblauncher package" in lowered:
        return ("BBLauncher's Mods folder already has a different package with this "
                "name. Delete or rename it in BBLauncher's Mod Manager, or use a "
                f"different seed.\n\nDetails: {message}")
    if "refusing to overwrite existing bbport package" in lowered:
        return ("BBPort's mods folder already contains a different package with this "
                "name. Keep it and use a different seed, or move it out of the library."
                f"\n\nDetails: {message}")
    if "active mods directory" in lowered:
        return ("Choose BBLauncher's Mods folder, not 'Mods-Active (DO NOT DELETE)'."
                f"\n\nDetails: {message}")
    if "original input changed during standalone build" in lowered:
        return ("The game files changed while randomizing (was the game or an "
                f"updater running?). Close it and try again.\n\nDetails: {message}")
    if isinstance(error, OSError):
        return f"A file operation failed: {message}"
    return f"Randomization failed: {message}"


# Build retention.  A build is only needed to re-verify the package exported
# from it, so the app removes a build of its own only when one of these holds:
#   * a newer build has the same identity and byte-identical build receipt
#     (re-running a seed rebuilds it; either copy verifies the package), or
#   * no package of that name is in Mods or Mods-Active and the app's export
#     receipt for it was superseded (the player removed the package and the
#     app set the receipt aside).
# Never: the build this run made, a build younger than BUILD_GRACE_SECONDS
# (another window may still be exporting it), a build no export receipt of
# the app refers to, or anything not named like the app's own builds.
BUILD_NAME = re.compile(r"\d{8}-\d{6}-[A-Za-z0-9._-]+-[0-9a-f]{8}")
BUILD_GRACE_SECONDS = 24 * 60 * 60
CURRENT_RECEIPT_SUFFIX = ".export-receipt.json"
SUPERSEDED_RECEIPT_MARK = ".superseded-"


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _export_receipts(receipts: Path) -> dict[str, list[tuple[str, bool]]]:
    """Build identity SHA-256 -> [(package name, receipt is current)]."""
    found: dict[str, list[tuple[str, bool]]] = {}
    if not receipts.is_dir() or receipts.is_symlink():
        return found
    for path in receipts.iterdir():
        current = path.name.endswith(CURRENT_RECEIPT_SUFFIX)
        if (not (current or SUPERSEDED_RECEIPT_MARK in path.name)
                or not path.is_file() or path.is_symlink()):
            continue
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        package = value.get("package_name") if isinstance(value, dict) else None
        build = value.get("build") if isinstance(value, dict) else None
        identity = build.get("identity_sha256") if isinstance(build, dict) else None
        if (not isinstance(package, str) or not isinstance(identity, str)
                or not path.name.startswith(package + ".")):
            continue
        found.setdefault(identity, []).append((package, current))
    return found


def prune_builds(dirs: AppDirs, mods: Path, *, keep: Path, log: Log,
                 now: float | None = None) -> list[Path]:
    """Remove builds the retention rule above no longer needs; return them."""
    overlays = dirs.overlays
    if not overlays.is_dir() or overlays.is_symlink():
        return []
    exports = _export_receipts(dirs.receipts)
    present = {child.name.casefold()
               for root in (mods, mods.with_name(ACTIVE_MODS_DIR_NAME))
               if root.is_dir() for child in root.iterdir()}
    builds: list[tuple[Path, tuple[str, str]]] = []
    for path in sorted(overlays.iterdir()):
        identity = path / "standalone-build-identity.json"
        receipt = path / "standalone-build-receipt.json"
        if (not BUILD_NAME.fullmatch(path.name) or path.is_symlink() or not path.is_dir()
                or path.resolve().parent != overlays.resolve()):
            continue
        if not all(item.is_file() and not item.is_symlink() for item in (identity, receipt)):
            continue
        builds.append((path, (_file_sha256(identity), _file_sha256(receipt))))
    # Of identical builds keep this run's, else the most recently written one.
    newest: dict[tuple[str, str], Path] = {}
    for path, key in sorted(builds, key=lambda build: (build[0] == keep,
                                                         build[0].stat().st_mtime,
                                                         build[0].name)):
        newest[key] = path
    cutoff = (time.time() if now is None else now) - BUILD_GRACE_SECONDS
    removed = []
    for path, key in builds:
        records = exports.get(key[0])
        if not records or path == keep or path.stat().st_mtime > cutoff:
            continue
        duplicate = newest[key] != path
        abandoned = (not any(current for _name, current in records)
                     and not any(name.casefold() in present for name, _current in records))
        if duplicate or abandoned:
            shutil.rmtree(path)
            removed.append(path)
            log(f"Removed an old build no longer needed to verify a package: {path.name}")
    return removed


STAGING_NAME = re.compile(r"run-[0-9a-f]{32}")
# Folders a stopped native writer cannot remove itself, beside the builds.
WRITER_SCRATCH_NAME = re.compile(r"\.bb-[a-z-]+-[A-Za-z0-9_]+")


def prune_stale_staging(dirs: AppDirs, log: Log, *, now: float | None = None) -> list[Path]:
    """Remove staged game copies a stopped or crashed run left behind.

    A run removes its own staging; one killed with the app cannot.  Only
    folders named like the app's own, untouched for ``BUILD_GRACE_SECONDS``
    (another window may still be using a newer one), are removed.
    """
    cutoff = (time.time() if now is None else now) - BUILD_GRACE_SECONDS
    removed = []
    leftovers = [path for root, pattern in ((dirs.inputs, STAGING_NAME),
                                            (dirs.overlays, WRITER_SCRATCH_NAME))
                 if root.is_dir() and not root.is_symlink()
                 for path in sorted(root.iterdir()) if pattern.fullmatch(path.name)]
    for path in leftovers:
        if path.is_dir() and not path.is_symlink() and path.stat().st_mtime <= cutoff:
            shutil.rmtree(path, ignore_errors=True)
            removed.append(path)
            log(f"Removed game files left over from an earlier, unfinished run: {path.name}")
    return removed


def drop_scratch(dirs: AppDirs, before: Collection[Path], staging: Path) -> None:
    """Remove the scratch folders a stopped build's helpers left beside the builds.

    Skipped while another window may be building, whose folders look the same;
    :func:`prune_stale_staging` then gets them a day later.
    """
    if any(path != staging and STAGING_NAME.fullmatch(path.name) for path in dirs.inputs.iterdir()):
        return
    for path in dirs.overlays.iterdir():
        if (path not in before and WRITER_SCRATCH_NAME.fullmatch(path.name)
                and path.is_dir() and not path.is_symlink()):
            shutil.rmtree(path, ignore_errors=True)


class RandomizerPipeline:
    """Build a fresh overlay, then export or prepare the chosen runtime."""

    def __init__(
        self, *, package_root: Path, dirs: AppDirs,
        build: Callable[..., Any] | None = None,
        export: Callable[..., Any] | None = None,
        verify: Callable[..., Any] | None = None,
        popen: Callable[..., Any] = subprocess.Popen,
    ) -> None:
        self.package_root = package_root
        self.dirs = dirs
        self._build = build
        self._export = export
        self._verify = verify
        self._popen = popen

    def run(self, request: RandomizerRequest, log: Log,
            cancel: CancelToken | None = None) -> RunResult:
        result = self._run(request, log, cancel or CancelToken())
        # Only once this run's package is verified; a tidy-up never fails a run.
        if result.runtime == "shadps4":
            try:
                prune_builds(self.dirs, result.package_path.parent,
                             keep=result.overlay_path, log=log)
            except OSError as error:
                log(f"Could not remove old builds: {error}")
        return result

    def _run(self, request: RandomizerRequest, log: Log, cancel: CancelToken) -> RunResult:
        from tools.export_standalone_mod import package_name, validate_overlay

        export = self._export
        verify = self._verify
        if export is None or verify is None:
            from tools.export_standalone_mod import export_directory, verify_export
            export = export or export_directory
            verify = verify or verify_export
        log(f"Bloodborne Standalone Randomizer {product_version()}")
        for line in request.summary():
            log(line)
        log("Checking folders and game files...")
        prepared = preflight(request, package_root=self.package_root, dirs=self.dirs)
        folders = prepared.folders
        log(f"Game folder: {folders.base}")
        log(f"Update folder: {folders.patch or '(none; merged 1.09 install)'}")
        log(f"Version checked from the {folders.version_source}")
        if request.runtime in ("shadps4", "bbport"):
            manager = "BBPort" if request.runtime == "bbport" else "BBLauncher"
            log(f"{manager} Mods folder: {prepared.mods}")
        else:
            log("bbhost target: isolated offline profile; existing configs remain untouched")
        self.dirs.create()
        try:
            prune_stale_staging(self.dirs, log)
        except OSError as error:
            log(f"Could not remove leftover game files: {error}")
        cancel.check()
        overlay = self.dirs.overlays / (
            f"{time.strftime('%Y%m%d-%H%M%S')}-{_safe_name(prepared.seed)}-{uuid.uuid4().hex[:8]}")
        staging = self.dirs.inputs / f"run-{uuid.uuid4().hex}"
        before = set(self.dirs.overlays.iterdir())
        try:
            sources = stage_sources(request, prepared.inputs, staging, log,
                                    check=cancel.check)
            config = build_config(request, prepared, output=overlay, **sources)
            log("Building the randomized files"
                + (" (boss shuffle takes longer than enemy randomization alone)..."
                   if request.shuffle_bosses
                   else " (enemy randomization can take several minutes)..."
                   if request.randomize_enemies else "..."))
            build = self._build
            if build is None:
                from tools.build_standalone_randomizer import build as build
            runner = subprocess_runner(log, popen=self._popen, cancel=cancel)
            build(config, runner=runner)
            cancel.check()
        except BaseException:
            if overlay.exists():
                shutil.rmtree(overlay, ignore_errors=True)
            drop_scratch(self.dirs, before, staging)
            raise
        finally:
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)
        log(f"Build verified: {overlay}")

        if request.runtime == "bbhost":
            from tools.bbhost_compat import prepare_offline_run

            cancel.check()
            validated = validate_overlay(overlay)
            name = package_name(validated)
            work_root = self.dirs.root / "bbhost-runs"
            work_root.mkdir(parents=True, exist_ok=True)
            spec = prepare_offline_run(
                overlay, Path(request.bbhost_game_root), Path(request.bbhost_eboot),
                Path(request.bbhost_executable), work_root)
            loaded_overlay = Path(str(spec.get("overlay_root", overlay))).resolve()
            loaded = validate_overlay(loaded_overlay)
            if (loaded.identity_sha256 != validated.identity_sha256
                    or loaded.receipt_sha256 != validated.receipt_sha256):
                raise SetupError("The bbhost profile selected a different build. "
                                 "Keep the saved profile and try again.")
            receipt = self.dirs.receipts / f"{name}.{uuid.uuid4().hex[:8]}.bbhost-run.json"
            document = {
                "format": "bb-standalone-bbhost-run-v1",
                "runtime": "bbhost",
                "mode": spec["mode"],
                "online_supported": False,
                "package_name": name,
                "overlay_root": str(loaded_overlay),
                "config_path": spec["config_path"],
                "provenance": spec["provenance"],
            }
            receipt.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n",
                               encoding="utf-8")
            log(f"Offline bbhost profile ready: {spec['config_path']}")
            log(f"Run receipt: {receipt}")
            if loaded_overlay != overlay.resolve():
                shutil.rmtree(overlay)
                log("Reused the verified existing bbhost build and profile.")
            return RunResult(name, loaded_overlay, receipt, loaded_overlay, prepared.seed,
                             runtime="bbhost", launch_spec=spec)

        try:
            # The last point a stop is honoured: an export always runs to the end.
            cancel.check()
            name = package_name(validate_overlay(overlay))
            target = prepared.mods / name
            receipt = self.dirs.receipts / f"{name}.export-receipt.json"
            if target.exists() and receipt.is_file():
                log(f"{name} already exists in Mods; checking it is this exact build...")
                try:
                    verify(target, receipt, overlay_root=overlay)
                except (OSError, ValueError) as error:
                    log(f"The existing package differs from this build: {error}")
                else:
                    log("The existing package matches this build byte for byte.")
                    return RunResult(name, target, receipt, overlay, prepared.seed, True,
                                     runtime=request.runtime)
            active = prepared.mods.with_name(ACTIVE_MODS_DIR_NAME)
            if (request.runtime == "shadps4" and active.is_dir()
                    and any(child.name.casefold() == name.casefold() for child in active.iterdir())):
                raise SetupError(
                    f"This exact seed and options are already active in BBLauncher as "
                    f"{name}. Nothing to do: start the game from BBLauncher, or pick a "
                    "different seed.")
            if receipt.is_file() and not target.exists():
                # The player removed the package in BBLauncher; the app's own old
                # receipt would make the exporter refuse, so keep it aside.
                stale = receipt.with_name(
                    f"{name}.superseded-{time.strftime('%Y%m%d-%H%M%S')}"
                    f"-{uuid.uuid4().hex[:6]}.json")
                receipt.rename(stale)
                log(f"Kept the previous receipt for a removed package as {stale.name}")
            log("Exporting into BBPort's mods library (new mods enable automatically)..."
                if request.runtime == "bbport" else "Exporting into BBLauncher's Mods folder (inactive)...")
            exported = export(overlay, mods_root=prepared.mods, receipt_root=self.dirs.receipts)
        except BaseException:
            shutil.rmtree(overlay, ignore_errors=True)
            raise
        log("Verifying the exported package against the build...")
        verify(exported.package_path, exported.receipt_path, overlay_root=overlay)
        log(f"Verified: {exported.package_path}")
        log(f"Receipt: {exported.receipt_path}")
        return RunResult(name, Path(exported.package_path), Path(exported.receipt_path),
                         overlay, prepared.seed, runtime=request.runtime)


class BackgroundRun:
    """Run the pipeline on a worker thread and hand events to the UI thread.

    The UI polls :meth:`drain`; events are ``("log", line)``, then exactly one
    of ``("done", RunResult)``, ``("failed", message)`` or
    ``("cancelled", message)`` after :meth:`cancel`.
    """

    def __init__(self, pipeline: RandomizerPipeline, request: RandomizerRequest,
                 run_log: RunLog) -> None:
        import queue
        import threading

        self._events: "queue.Queue[tuple[str, Any]]" = queue.Queue()
        self._pipeline = pipeline
        self._request = request
        self.run_log = run_log
        self.cancel_token = CancelToken()
        run_log.sink = lambda line: self._events.put(("log", line))
        self._thread = threading.Thread(target=self._work, name="randomizer", daemon=True)

    def start(self) -> "BackgroundRun":
        self._thread.start()
        return self

    @property
    def running(self) -> bool:
        return self._thread.is_alive()

    def join(self, timeout: float | None = None) -> None:
        self._thread.join(timeout)

    def cancel(self) -> None:
        """Ask the run to stop; it reports ``cancelled`` once it has cleaned up."""
        self.cancel_token.cancel()

    def _work(self) -> None:
        try:
            result = self._pipeline.run(self._request, self.run_log, self.cancel_token)
        except RunCancelled:
            message = explain_failure(RunCancelled())
            self.run_log(message)
            self.run_log(f"Log file: {self.run_log.path}")
            self._events.put(("cancelled", message))
        except BaseException as error:  # noqa: BLE001 - every failure must reach the UI
            message = explain_failure(error)
            self.run_log(f"FAILED: {message}")
            if not isinstance(error, (SetupError, subprocess.CalledProcessError)):
                self.run_log(f"({type(error).__name__}: {error})")
            self.run_log(f"Log file: {self.run_log.path}")
            self._events.put(("failed", message))
        else:
            self.run_log(f"Log file: {self.run_log.path}")
            self._events.put(("done", result))

    def drain(self) -> list[tuple[str, Any]]:
        import queue

        events = []
        while True:
            try:
                events.append(self._events.get_nowait())
            except queue.Empty:
                return events
