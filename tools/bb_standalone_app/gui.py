"""Thin tkinter window over :mod:`tools.bb_standalone_app.pipeline`.

All decisions live in the pipeline, install and settings modules; this file
only lays out widgets, copies their values into a request, and shows events.
The look is the launcher's Bloodborne theme (:mod:`tools.bb_tk_theme`).
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import subprocess
import sys
import tkinter as tk
import tomllib
from pathlib import Path
from tkinter import filedialog, ttk
from typing import Any, Callable

from tools import bb_tk_theme as theme
from tools.bb_enemizer.boss_selection import (
    CHALICE_FAMILIES, MAIN_FAMILIES, PRESETS, RELEASE_ARENAS, SELECTABLE_FAMILIES,
)

from .install import SetupError
from .pipeline import (
    BOSS_LABELS, BOSS_POOL_LABELS, GOAL_LABELS, BackgroundRun, RandomizerPipeline, RandomizerRequest, RunResult,
    describe_game_folder, describe_mods_folder, new_run_log, roll_seed,
)
from .settings import AppDirs, AppSettings, default_app_dirs, load_settings, save_settings
from .version import product_version

POLL_MS = 100
# Status text on the night ground; the theme's dot reds are too dark for text.
STATUS_OK = theme.THEME_OK
STATUS_BAD = "#e0675f"
INDENT = 26
WAITING_FOR_FOLDERS = "Randomize unlocks once both folders above check out."
BOSS_POOL_CAPTIONS = {
    "reviewed": "Shuffles the main game's own bosses between their arenas, each boss once.",
    "custom": "Pick the bosses that appear. With fewer bosses than arenas they repeat "
              "to fill every arena. Chalice Dungeon bosses support CUSA03173 and CUSA00900 1.09.",
}
# Preset buttons for the custom boss pool (boss_selection.PRESETS keys).
BOSS_PRESET_LABELS = (("main", "Main game"), ("good", "Good bosses"),
                      ("chalice", "Chalice Dungeon"), ("all", "All"))
RUNTIME_LABELS = {
    "shadps4": "shadPS4 (BBLauncher mod package)",
    "bbport": "BBPort (experimental mod package)",
    "bbhost": "bbhost (offline Hunter's Dream runtime)",
}


def enable_dpi_awareness() -> None:
    """Render sharply on scaled Windows displays instead of being stretched.

    Must run before the first Tk window exists.  Tk then measures the real
    DPI, so point-sized fonts come out at the right size.
    """
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # system DPI aware
    except (AttributeError, OSError):
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            pass


def _wrap_to_width(label: ttk.Label, minimum: int = 160) -> None:
    """Wrap ``label`` at whatever width the layout gives it, never wider."""
    label.bind("<Configure>",
               lambda event: label.configure(wraplength=max(event.width - 4, minimum)))


class RandomizerWindow:
    def __init__(self, root: tk.Tk, *, dirs: AppDirs,
                 pipeline: RandomizerPipeline) -> None:
        self.root = root
        self.dirs = dirs
        self.pipeline = pipeline
        self.run: BackgroundRun | None = None
        self.result: RunResult | None = None
        self.inflight_request: RandomizerRequest | None = None
        self.prepared_request: RandomizerRequest | None = None
        self.bbhost_process: subprocess.Popen[Any] | None = None
        self.log_path: Path | None = None
        self.closing = False
        self.game_ok = False
        self.mods_ok = False
        self.dialogs = theme.Dialogs(tk, ttk, root)
        settings = load_settings(dirs.settings_file)

        root.title(f"Bloodborne Randomizer {product_version()}")
        theme.apply_theme(root, ttk)
        self._styles()
        self.game_folder = tk.StringVar(value=settings.game_folder)
        self.mods_folder = tk.StringVar(value=settings.mods_folder)
        self.bbport_mods_folder = tk.StringVar(value=settings.bbport_mods_folder)
        self.runtime = tk.StringVar(value=RUNTIME_LABELS[settings.runtime])
        self.bbhost_executable = tk.StringVar(value=settings.bbhost_executable)
        self.bbhost_game_root = tk.StringVar(value=settings.bbhost_game_root)
        self.bbhost_eboot = tk.StringVar(value=settings.bbhost_eboot)
        self.seed = tk.StringVar(value=roll_seed())
        self.include_dlc = tk.BooleanVar(value=settings.include_dlc)
        self.goal = tk.StringVar(value=GOAL_LABELS[settings.goal])
        self.randomize_items = tk.BooleanVar(value=settings.randomize_items)
        self.shuffle_shops = tk.BooleanVar(value=settings.shuffle_shops)
        self.randomize_enemies = tk.BooleanVar(value=settings.randomize_enemies)
        self.randomize_bosses = tk.BooleanVar(value=settings.randomize_bosses)
        self.boss_pool = tk.StringVar(value=settings.boss_pool)
        self.boss_choice = {family: tk.BooleanVar(value=family in settings.boss_selection)
                            for family in SELECTABLE_FAMILIES}
        self.boss_count = tk.StringVar(value="")
        self.no_winter_lanterns = tk.BooleanVar(value=settings.no_winter_lanterns)
        self.enemy_rng_version = tk.StringVar(value=settings.enemy_rng_version)
        self.status = tk.StringVar(value="")
        # Every input the player can change; all are locked while a run works.
        self.inputs: list[ttk.Widget] = []

        root.columnconfigure(0, weight=1)
        root.rowconfigure(1, weight=1)
        self._header(root).grid(row=0, column=0, sticky="ew")
        host = ttk.Frame(root)
        host.grid(row=1, column=0, sticky="nsew")
        body = theme.scroll_page(tk, ttk, host, padding=(28, 16, 28, 20))
        row = self._folders(body, 0)
        row = self._seed(body, row)
        row = self._options(body, row)
        self._log(body, row)
        self._action_bar(root).grid(row=2, column=0, sticky="ew")

        for variable in (self.randomize_items, self.shuffle_shops, self.randomize_enemies,
                         self.randomize_bosses, self.boss_pool, self.no_winter_lanterns,
                         *self.boss_choice.values()):
            variable.trace_add("write", lambda *_: self._options_changed())
        self.runtime.trace_add("write", lambda *_: self._runtime_changed())
        for variable in (self.bbhost_executable, self.bbhost_game_root, self.bbhost_eboot):
            variable.trace_add("write", lambda *_: self._check_mods_folder())
        for variable in (self.seed, self.include_dlc, self.goal,
                         self.game_folder, self.mods_folder, self.bbport_mods_folder):
            variable.trace_add("write", lambda *_: self._sync_widgets())
        self._check_game_folder()
        self._check_mods_folder()
        root.bind("<Return>", lambda _event: self._randomize())
        root.protocol("WM_DELETE_WINDOW", self._close)
        self._size_window()
        theme.enable_dark_titlebar(root)

    # Layout -----------------------------------------------------------------

    def _styles(self) -> None:
        style = ttk.Style(self.root)
        # The theme sizes check and radio marks in pixels; keep them legible
        # on scaled displays.
        mark = max(10, round(10 * self.root.winfo_fpixels("1i") / 96))
        for name in ("TCheckbutton", "TRadiobutton"):
            style.configure(name, indicatorsize=mark)
        style.configure("Note.TLabel", foreground=theme.THEME_MUTED, font=theme.FONT_SMALL)
        style.configure("Ok.TLabel", foreground=STATUS_OK, font=theme.FONT_SMALL)
        style.configure("Bad.TLabel", foreground=STATUS_BAD, font=theme.FONT_SMALL)
        style.configure("Bar.TFrame", background=theme.THEME_SIDEBAR)
        for name, colour in (("Bar", theme.THEME_MUTED), ("BarOk", STATUS_OK),
                             ("BarBad", STATUS_BAD)):
            style.configure(f"{name}.TLabel", background=theme.THEME_SIDEBAR,
                            foreground=colour)

    def _size_window(self) -> None:
        """Open at a comfortable size that always fits the screen."""
        self.root.update_idletasks()
        scale = self.root.winfo_fpixels("1i") / 96
        width = min(int(760 * scale), self.root.winfo_screenwidth() - int(40 * scale))
        height = min(int(880 * scale), self.root.winfo_screenheight() - int(90 * scale))
        self.root.minsize(int(520 * scale), int(360 * scale))
        self.root.geometry(f"{width}x{height}")

    def _header(self, parent: tk.Misc) -> tk.Frame:
        frame = tk.Frame(parent, bg=theme.THEME_SIDEBAR)
        frame.columnconfigure(0, weight=1)
        tk.Label(frame, text=" ".join("BLOODBORNE"), bg=theme.THEME_SIDEBAR,
                 fg=theme.THEME_GOLD_DIM, font=theme.FONT_CAPTION, anchor="w").grid(
            row=0, column=0, sticky="w", padx=28, pady=(16, 0))
        tk.Label(frame, text="Randomizer", bg=theme.THEME_SIDEBAR, fg=theme.THEME_GOLD,
                 font=theme.FONT_PAGE_TITLE, anchor="w").grid(
            row=1, column=0, sticky="w", padx=28, pady=(0, 12))
        tk.Label(frame, text=f"Version {product_version()}", bg=theme.THEME_SIDEBAR,
                 fg=theme.THEME_DIM, font=theme.FONT_SMALL).grid(
            row=1, column=1, sticky="se", padx=28, pady=(0, 14))
        tk.Frame(frame, bg=theme.THEME_BLOOD, height=2).grid(
            row=2, column=0, columnspan=2, sticky="ew")
        return frame

    def _status_label(self, parent: ttk.Frame, row: int) -> ttk.Label:
        label = ttk.Label(parent, style="Note.TLabel", wraplength=360, justify="left")
        label.grid(row=row, column=1, columnspan=2, sticky="ew", pady=(0, 6))
        _wrap_to_width(label)
        return label

    def _folders(self, body: ttk.Frame, row: int) -> int:
        row = theme.section(ttk, body, row, "Game files", first=True)
        _name, game, browse = theme.field(ttk, body, row, "Bloodborne folder", self.game_folder,
                                          browse=self._browse_game)
        game.bind("<FocusOut>", lambda _event: self._check_game_folder())
        game.bind("<Return>", lambda _event: (self._check_game_folder(), "break")[1])
        self.game_label = self._status_label(body, row + 1)
        ttk.Label(body, text="Runtime", style="Field.TLabel").grid(
            row=row + 2, column=0, sticky="w", padx=(0, 14), pady=4)
        runtime = ttk.Combobox(body, textvariable=self.runtime, state="readonly", width=38,
                               values=list(RUNTIME_LABELS.values()))
        runtime.grid(row=row + 2, column=1, sticky="w", pady=4)
        self.mods_name, mods, browse_mods = theme.field(
            ttk, body, row + 3, "Mods folder", self.mods_folder, browse=self._browse_mods)
        self.mods_entry = mods
        mods.bind("<FocusOut>", lambda _event: self._check_mods_folder())
        mods.bind("<Return>", lambda _event: (self._check_mods_folder(), "break")[1])
        self.mods_widgets = (mods, browse_mods)
        self.mods_label = self._status_label(body, row + 4)
        _name, bbhost, browse_bbhost = theme.field(
            ttk, body, row + 5, "bbhost executable", self.bbhost_executable,
            browse=self._browse_bbhost)
        _name, bb_game, browse_bb_game = theme.field(
            ttk, body, row + 6, "bbhost merged 1.09 app0", self.bbhost_game_root,
            browse=self._browse_bbhost_game)
        _name, eboot, browse_eboot = theme.field(
            ttk, body, row + 7, "Decrypted 1.09 eboot", self.bbhost_eboot,
            browse=self._browse_bbhost_eboot)
        self.bbhost_widgets = (bbhost, browse_bbhost, bb_game, browse_bb_game,
                               eboot, browse_eboot)
        self.bbhost_label = self._status_label(body, row + 8)
        self.inputs += [game, browse, runtime, mods, browse_mods, *self.bbhost_widgets]
        return row + 9

    def _seed(self, body: ttk.Frame, row: int) -> int:
        row = theme.section(ttk, body, row, "Seed")
        _name, entry, roll = theme.field(ttk, body, row, "Seed", self.seed,
                                         browse=lambda: self.seed.set(roll_seed()),
                                         browse_text="Roll")
        note = ttk.Label(body, text="Share the seed and these options and a friend gets "
                         "exactly the same run.", style="Note.TLabel", wraplength=360)
        note.grid(row=row + 1, column=1, columnspan=2, sticky="ew")
        _wrap_to_width(note)
        self.inputs += [entry, roll]
        return row + 2

    def _option(self, parent: ttk.Frame, row: int, widget: ttk.Widget, caption: str,
                indent: int = 0) -> ttk.Widget:
        """A control with a wrapping one-line explanation under it."""
        holder = ttk.Frame(parent)
        holder.grid(row=row, column=0, columnspan=3, sticky="ew", padx=(indent, 0), pady=2)
        holder.columnconfigure(0, weight=1)
        widget.grid(in_=holder, row=0, column=0, sticky="w")
        widget.lift(holder)
        note = ttk.Label(holder, text=caption, style="Note.TLabel", wraplength=360)
        note.grid(row=1, column=0, sticky="ew", padx=(INDENT, 0))
        _wrap_to_width(note)
        return widget

    def _options(self, body: ttk.Frame, row: int) -> int:
        row = theme.section(ttk, body, row, "Options")
        ttk.Label(body, text="Goal", style="Field.TLabel").grid(
            row=row, column=0, sticky="w", padx=(0, 14), pady=4)
        goal = ttk.Combobox(body, textvariable=self.goal, state="readonly", width=38,
                            values=list(GOAL_LABELS.values()))
        goal.grid(row=row, column=1, sticky="w", pady=4)
        items = self._option(body, row + 1, ttk.Checkbutton(
            body, text="Randomize items", variable=self.randomize_items),
            "Turn off to leave item placements unchanged in this build. In offline "
            "bbhost they remain vanilla.")
        shops = self._option(body, row + 2, ttk.Checkbutton(
            body, text="Shuffle shops and quest gifts", variable=self.shuffle_shops),
            "Mixes shop stock, gifts from characters and ordinary pickups together. "
            "Keys and hunter badges are not affected.")
        self.shops_widget = shops
        dlc = self._option(body, row + 3, ttk.Checkbutton(
            body, text="Include The Old Hunters item locations", variable=self.include_dlc),
            "Also shuffles the items found in the DLC areas when items are enabled.")
        enemies = self._option(body, row + 4, ttk.Checkbutton(
            body, text="Randomize ordinary enemies", variable=self.randomize_enemies),
            "Shuffles ordinary enemy placements and scales them for their new areas. "
            "Turn off to leave ordinary enemies unchanged in this build. Offline "
            "bbhost supplies its own same-area enemy randomizer.")
        self.enemy_widget = enemies
        bosses = self._option(body, row + 5, ttk.Checkbutton(
            body, text="Randomize bosses", variable=self.randomize_bosses),
            "Swaps bosses between supported arenas. Boss swaps are experimental; "
            "report a broken fight with its seed and log. Turn off to leave bosses unchanged.")
        preset = ttk.Button(body, text="Bosses only (all supported arenas)", style="Link.TButton",
                            command=self._boss_only_preset)
        preset.grid(row=row + 6, column=0, columnspan=3, sticky="w",
                    padx=(INDENT - 4, 0), pady=(4, 0))
        # Fine-tuning stays folded away unless the player already changed it.
        self.advanced_toggle = ttk.Button(body, style="Link.TButton",
                                          command=self._toggle_advanced)
        self.advanced_toggle.grid(row=row + 7, column=0, columnspan=3, sticky="w",
                                  padx=(INDENT - 4, 0), pady=(6, 0))
        self.advanced = ttk.Frame(body)
        self.advanced.grid(row=row + 8, column=0, columnspan=3, sticky="ew",
                           padx=(INDENT * 2, 0))
        self.advanced.columnconfigure(0, weight=1)
        self.boss_widgets: list[ttk.Widget] = []
        for index, (pool, label) in enumerate(BOSS_POOL_LABELS.items()):
            self.boss_widgets.append(self._option(self.advanced, index, ttk.Radiobutton(
                self.advanced, text=label, variable=self.boss_pool, value=pool),
                BOSS_POOL_CAPTIONS[pool]))
        self._boss_picker(self.advanced, 2)
        self.winter_widget = self._option(self.advanced, 3, ttk.Checkbutton(
            self.advanced, text="No Winter Lanterns", variable=self.no_winter_lanterns),
            "Replaces the nine Winter Lanterns in Nightmare of Mensis, Nightmare Frontier "
            "and Fishing Hamlet, and keeps them out of the ordinary enemy pool.")
        algorithm = ttk.Combobox(self.advanced, textvariable=self.enemy_rng_version,
                                 state="readonly", values=("slot-v2", "legacy-v1"))
        self.boss_widgets.append(self._option(
            self.advanced, 4, algorithm,
            "Enemy algorithm: slot-v2 keeps other placements stable when a slot is removed "
            "without changing its candidate pool. Choose legacy-v1 to reproduce older seeds."))
        self.inputs.append(algorithm)
        self._show_advanced(self.enemy_rng_version.get() == "legacy-v1"
                            or self.boss_pool.get() != "reviewed"
                            or self.no_winter_lanterns.get())
        self.inputs += [goal, items, shops, dlc, enemies, bosses, preset, self.advanced_toggle]
        self.dlc_widget = dlc
        return row + 9

    def _boss_picker(self, parent: ttk.Frame, row: int) -> None:
        """Checkboxes for the custom pool's bosses, with presets and a count."""
        self.picker = ttk.Frame(parent)
        self.picker.grid(row=row, column=0, columnspan=3, sticky="ew", padx=(INDENT, 0), pady=(0, 6))
        self.picker_widgets: list[ttk.Widget] = []
        presets = ttk.Frame(self.picker)
        presets.grid(row=0, column=0, sticky="w")
        for column, (preset, label) in enumerate((*BOSS_PRESET_LABELS, (None, "None"))):
            button = ttk.Button(presets, text=label, style="Link.TButton",
                                command=lambda preset=preset: self._boss_preset(preset))
            button.grid(row=0, column=column, sticky="w", padx=(0, 10))
            self.picker_widgets.append(button)
        line = 1
        for title, families in (("Main game", MAIN_FAMILIES), ("Chalice Dungeon", CHALICE_FAMILIES)):
            ttk.Label(self.picker, text=title, style="Field.TLabel").grid(
                row=line, column=0, sticky="w", pady=(6, 0))
            grid = ttk.Frame(self.picker)
            grid.grid(row=line + 1, column=0, sticky="w")
            for index, family in enumerate(sorted(families, key=BOSS_LABELS.__getitem__)):
                box = ttk.Checkbutton(grid, text=BOSS_LABELS[family],
                                      variable=self.boss_choice[family])
                box.grid(row=index // 3, column=index % 3, sticky="w", padx=(0, 12))
                self.picker_widgets.append(box)
            line += 2
        ttk.Label(self.picker, textvariable=self.boss_count, style="Note.TLabel").grid(
            row=line, column=0, sticky="w", pady=(4, 0))
        self._boss_picker_changed()

    def _selected_bosses(self) -> tuple[str, ...]:
        return tuple(sorted(family for family, chosen in self.boss_choice.items() if chosen.get()))

    def _boss_preset(self, preset: str | None) -> None:
        chosen = set(PRESETS[preset]) if preset else set()
        for family, variable in self.boss_choice.items():
            variable.set(family in chosen)

    def _boss_picker_changed(self) -> None:
        if self.boss_pool.get() == "custom":
            self.picker.grid()
        else:
            self.picker.grid_remove()
        count, arenas = len(self._selected_bosses()), len(RELEASE_ARENAS)
        self.boss_count.set(
            "Choose at least one boss." if count == 0
            else f"{count} chosen: each appears once." if count == arenas
            else f"{count} chosen: {arenas} of them appear, each once." if count > arenas
            else f"{count} chosen: they repeat to fill all {arenas} arenas.")

    def _boss_only_preset(self) -> None:
        """Set up a boss-only build without changing the seed or game folders."""
        self.randomize_items.set(False)
        self.randomize_enemies.set(False)
        self.randomize_bosses.set(True)
        self.no_winter_lanterns.set(False)

    def _show_advanced(self, shown: bool) -> None:
        self.advanced_shown = shown
        if shown:
            self.advanced.grid()
        else:
            self.advanced.grid_remove()
        self.advanced_toggle.configure(
            text=("▾" if shown else "▸") + "  Advanced enemy options")

    def _toggle_advanced(self) -> None:
        self._show_advanced(not self.advanced_shown)

    def _log(self, body: ttk.Frame, row: int) -> None:
        row = theme.section(ttk, body, row, "Log")
        well = ttk.Frame(body)
        well.grid(row=row, column=0, columnspan=3, sticky="ew")
        well.columnconfigure(0, weight=1)
        self.log_text = theme.text_well(tk, well, height=9)
        self.log_text.grid(row=0, column=0, sticky="ew")
        bar = ttk.Scrollbar(well, orient="vertical", command=self.log_text.yview)
        bar.grid(row=0, column=1, sticky="ns")
        self.log_text.configure(yscrollcommand=theme.autohide(bar))
        links = ttk.Frame(body)
        links.grid(row=row + 1, column=0, columnspan=3, sticky="w", pady=(4, 0))
        ttk.Button(links, text="Copy log", style="Link.TButton",
                   command=self._copy_log).grid(row=0, column=0)
        ttk.Button(links, text="Open log folder", style="Link.TButton",
                   command=self._open_logs).grid(row=0, column=1, padx=(8, 0))

    def _action_bar(self, parent: tk.Misc) -> ttk.Frame:
        bar = ttk.Frame(parent, style="Bar.TFrame")
        bar.columnconfigure(0, weight=1)
        tk.Frame(bar, bg=theme.THEME_BORDER_SOFT, height=1).grid(row=0, column=0, sticky="ew")
        self.progress = ttk.Progressbar(bar, mode="indeterminate")
        self.progress.grid(row=1, column=0, sticky="ew")
        self.progress.grid_remove()
        inner = ttk.Frame(bar, style="Bar.TFrame", padding=(28, 12, 28, 14))
        inner.grid(row=2, column=0, sticky="ew")
        inner.columnconfigure(3, weight=1)
        self.randomize_button = ttk.Button(inner, text="Randomize", style="Accent.TButton",
                                           command=self._randomize)
        self.randomize_button.grid(row=0, column=0, sticky="w")
        self.cancel_button = ttk.Button(inner, text="Stop", style="Ghost.TButton",
                                        command=self._cancel)
        self.cancel_button.grid(row=0, column=1, sticky="w", padx=(10, 0))
        self.cancel_button.grid_remove()
        self.launch_button = ttk.Button(inner, text="Launch offline bbhost",
                                        style="Ghost.TButton", command=self._launch_bbhost)
        self.launch_button.grid(row=0, column=2, sticky="w", padx=(10, 0))
        self.launch_button.grid_remove()
        self.status_label = ttk.Label(inner, textvariable=self.status, style="Bar.TLabel",
                                      wraplength=300, justify="left")
        self.status_label.grid(row=0, column=3, sticky="ew", padx=(16, 0))
        _wrap_to_width(self.status_label)
        return bar

    # Behaviour ----------------------------------------------------------------

    def _settings(self) -> AppSettings:
        goal = next((key for key, label in GOAL_LABELS.items()
                     if label == self.goal.get()), "moon_presence")
        return AppSettings(
            game_folder=self.game_folder.get().strip(),
            mods_folder=self.mods_folder.get().strip(),
            bbport_mods_folder=self.bbport_mods_folder.get().strip(),
            runtime=next((key for key, label in RUNTIME_LABELS.items()
                          if label == self.runtime.get()), "shadps4"),
            bbhost_executable=self.bbhost_executable.get().strip(),
            bbhost_game_root=self.bbhost_game_root.get().strip(),
            bbhost_eboot=self.bbhost_eboot.get().strip(),
            include_dlc=self.include_dlc.get(),
            goal=goal,
            randomize_items=self.randomize_items.get(),
            shuffle_shops=self.shuffle_shops.get(),
            randomize_enemies=self.randomize_enemies.get(),
            randomize_bosses=self.randomize_bosses.get(),
            boss_pool=self.boss_pool.get(),
            no_winter_lanterns=self.no_winter_lanterns.get(),
            enemy_rng_version=self.enemy_rng_version.get(),
            boss_selection=self._selected_bosses(),
        )

    def _save(self) -> None:
        try:
            save_settings(self.dirs.settings_file, self._settings())
        except OSError:
            pass

    def _options_changed(self) -> None:
        # The files a build reads depend on the options; this also re-syncs.
        self._boss_picker_changed()
        self._check_game_folder()

    def _runtime_changed(self) -> None:
        if self._settings().runtime == "bbhost":
            self.randomize_enemies.set(False)
            self.no_winter_lanterns.set(False)
        self._check_game_folder()
        self._check_mods_folder()

    def _mods_variable(self) -> tk.StringVar:
        return self.bbport_mods_folder if self._settings().runtime == "bbport" else self.mods_folder

    def _sync_widgets(self) -> None:
        idle = self.run is None
        for widget in self.inputs:
            widget.state(["!disabled"] if idle else ["disabled"])
        for widget in self.bbhost_widgets:
            widget.state(["!disabled"] if idle and self._settings().runtime == "bbhost"
                          else ["disabled"])
        for widget in self.mods_widgets:
            widget.state(["!disabled"] if idle and self._settings().runtime != "bbhost"
                          else ["disabled"])
        bosses = idle and self.randomize_bosses.get()
        for widget in self.boss_widgets:
            widget.state(["!disabled"] if bosses else ["disabled"])
        for widget in self.picker_widgets:
            widget.state(["!disabled"] if bosses and self.boss_pool.get() == "custom"
                         else ["disabled"])
        self.winter_widget.state(["!disabled"] if idle and self.randomize_enemies.get()
                                 else ["disabled"])
        self.enemy_widget.state(["!disabled"] if idle and self._settings().runtime != "bbhost"
                                 else ["disabled"])
        self.shops_widget.state(["!disabled"] if idle and self.randomize_items.get()
                                else ["disabled"])
        self.dlc_widget.state(["!disabled"] if idle and self.randomize_items.get()
                              else ["disabled"])
        chosen = (self.randomize_items.get() or self.randomize_enemies.get()
                  or self.randomize_bosses.get())
        ready = idle and self.game_ok and self.mods_ok and chosen
        self.randomize_button.state(["!disabled"] if ready else ["disabled"])
        if self.result is not None and self.result.runtime == "bbhost" and idle:
            self.launch_button.grid()
            same_choices = self.prepared_request == RandomizerRequest.from_settings(
                self._settings(), seed=self.seed.get())
            stopped = self.bbhost_process is None or self.bbhost_process.poll() is not None
            self.launch_button.state(["!disabled"] if same_choices and stopped
                                     else ["disabled"])
        else:
            self.launch_button.grid_remove()
        if idle and not ready and not self.status.get():
            self._set_status(WAITING_FOR_FOLDERS)
        elif ready and self.status.get() == WAITING_FOR_FOLDERS:
            self._set_status("")

    def _set_status(self, text: str, style: str = "Bar") -> None:
        self.status.set(text)
        self.status_label.configure(style=f"{style}.TLabel")

    def _report(self, label: ttk.Label, check: Callable[[], str]) -> bool:
        try:
            message, style, ok = check(), "Ok.TLabel", True
        except SetupError as error:
            message, style, ok = str(error), "Bad.TLabel", False
        label.configure(text=message, style=style)
        return ok

    def _check_game_folder(self) -> None:
        if not self.game_folder.get().strip():
            self.game_label.configure(
                text="Choose the folder that contains dvdroot_ps4 (usually CUSA03173 or CUSA00900).",
                style="Note.TLabel")
            self.game_ok = False
        else:
            self.game_ok = self._report(self.game_label,
                                        lambda: describe_game_folder(self._settings()))
        self._sync_widgets()

    def _check_mods_folder(self) -> None:
        manager = "BBPort" if self._settings().runtime == "bbport" else "BBLauncher"
        selected = self._mods_variable()
        self.mods_name.configure(text=f"{manager} Mods folder")
        self.mods_entry.configure(textvariable=selected)
        if self._settings().runtime == "bbhost":
            self.mods_label.configure(
                text="Offline bbhost uses an isolated profile built from the new overlay.",
                style="Note.TLabel")
            self.bbhost_label.configure(
                text="Choose an audited patched bbhost, merged 1.09 app0 and decrypted "
                     "1.09 eboot. bbhost owns same-area ordinary enemies; choose items "
                     "and bosses above. Shops and Chalice randomization stay vanilla. "
                     "Online play is unavailable in this mode.",
                style="Note.TLabel")
            self.mods_ok = all(value.get().strip() for value in (
                self.bbhost_executable, self.bbhost_game_root, self.bbhost_eboot))
            self._sync_widgets()
            return
        self.bbhost_label.configure(text="bbhost fields apply only to offline bbhost.",
                                    style="Note.TLabel")
        if not selected.get().strip():
            self.mods_label.configure(
                text=("Choose the mods folder configured in BBPort's Mods & patches page."
                      if manager == "BBPort" else "Choose the Mods folder inside your BBLauncher folder."),
                style="Note.TLabel")
            self.mods_ok = False
        else:
            def check() -> str:
                mods, message = describe_mods_folder(selected.get(), self._settings().runtime)
                if str(mods) != selected.get().strip():
                    selected.set(str(mods))
                return message
            self.mods_ok = self._report(self.mods_label, check)
        self._sync_widgets()

    def _browse_game(self) -> None:
        chosen = filedialog.askdirectory(title="Choose the Bloodborne game folder",
                                         initialdir=self.game_folder.get() or None)
        if chosen:
            self.game_folder.set(os.path.normpath(chosen))
            self._check_game_folder()

    def _browse_mods(self) -> None:
        manager = "BBPort" if self._settings().runtime == "bbport" else "BBLauncher"
        selected = self._mods_variable()
        chosen = filedialog.askdirectory(title=f"Choose {manager}'s Mods folder",
                                         initialdir=selected.get() or None)
        if chosen:
            selected.set(os.path.normpath(chosen))
            self._check_mods_folder()

    def _browse_bbhost(self) -> None:
        chosen = filedialog.askopenfilename(title="Choose patched offline bbhost")
        if chosen:
            self.bbhost_executable.set(os.path.normpath(chosen))

    def _browse_bbhost_game(self) -> None:
        chosen = filedialog.askdirectory(title="Choose merged Bloodborne 1.09 app0")
        if chosen:
            self.bbhost_game_root.set(os.path.normpath(chosen))

    def _browse_bbhost_eboot(self) -> None:
        chosen = filedialog.askopenfilename(title="Choose decrypted Bloodborne 1.09 eboot")
        if chosen:
            self.bbhost_eboot.set(os.path.normpath(chosen))

    def _append_log(self, line: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", line + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _set_running(self, running: bool) -> None:
        if running:
            self.progress.grid()
            self.progress.start(12)
            self.cancel_button.state(["!disabled"])
            self.cancel_button.grid()
        else:
            self.progress.stop()
            self.progress.grid_remove()
            self.cancel_button.grid_remove()
        self._sync_widgets()

    def _randomize(self) -> None:
        if self.run is not None or self.randomize_button.instate(["disabled"]):
            return
        settings = self._settings()
        self._save()
        request = RandomizerRequest.from_settings(settings, seed=self.seed.get())
        self.result = None
        self.prepared_request = None
        self.inflight_request = request
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")
        run_log = new_run_log(self.dirs)
        self.log_path = run_log.path
        self._set_status("Randomizing…" + (" Enemy and boss builds take a few minutes."
                          if settings.randomize_enemies or settings.randomize_bosses else ""))
        self.run = BackgroundRun(self.pipeline, request, run_log)
        self._set_running(True)
        self.run.start()
        self.root.after(POLL_MS, self._poll)

    def _poll(self) -> None:
        if self.run is None:
            return
        for kind, value in self.run.drain():
            if kind == "log":
                self._append_log(value)
            else:
                self._finish(kind, value)
                return
        self.root.after(POLL_MS, self._poll)

    def _finish(self, kind: str, value: Any) -> None:
        if self.run is not None:
            for event, line in self.run.drain():
                if event == "log":
                    self._append_log(line)
        self.run = None
        self._set_running(False)
        if self.closing:
            self._save()
            self.root.destroy()
            return
        if kind == "done":
            result: RunResult = value
            self.result = result
            self.prepared_request = self.inflight_request
            self.inflight_request = None
            self._sync_widgets()
            if result.runtime == "bbhost":
                self._set_status(f"Ready: {result.package_name}. Launch offline bbhost.",
                                 "BarOk")
            elif result.runtime == "bbport":
                self._set_status(f"Ready: {result.package_name}. Check BBPort's Mods & patches.",
                                 "BarOk")
            else:
                self._set_status(f"Ready: {result.package_name}. Activate it in BBLauncher's "
                                 "Mod Manager.", "BarOk")
            self.dialogs.showinfo("Randomizer ready", result.activation_message(),
                                  parent=self.root)
        elif kind == "cancelled":
            self.inflight_request = None
            self._set_status(value)
        else:
            self.inflight_request = None
            self._set_status("Failed. See the message and the log.", "BarBad")
            self.dialogs.showerror("Randomization failed", value or "Unknown error",
                                   parent=self.root)

    def _launch_bbhost(self) -> None:
        result = self.result
        if result is None or result.runtime != "bbhost" or result.launch_spec is None:
            return
        if self.bbhost_process is not None and self.bbhost_process.poll() is None:
            return
        try:
            from tools.bbhost_compat import offline_launch_spec, preflight

            saved = result.launch_spec
            if self.prepared_request != RandomizerRequest.from_settings(
                    self._settings(), seed=self.seed.get()):
                raise SetupError("The choices changed since this bbhost run was prepared. "
                                 "Randomize again before launching.")
            receipt = json.loads(result.receipt_path.read_text(encoding="utf-8"))
            if (receipt.get("runtime") != "bbhost"
                    or receipt.get("mode") != "offline-composed"
                    or receipt.get("provenance") != saved["provenance"]
                    or Path(receipt.get("overlay_root", "")).resolve() != result.overlay_path.resolve()
                    or receipt.get("config_path") != saved["config_path"]):
                raise SetupError("The bbhost run receipt changed. Randomize again.")
            config = Path(str(saved["config_path"]))
            digest = hashlib.sha256(config.read_bytes()).hexdigest()
            if digest != saved["provenance"]["config_sha256"]:
                raise SetupError("The isolated bbhost config changed. Randomize again to "
                                 "prepare a new profile.")
            settings = tomllib.loads(config.read_text(encoding="utf-8"))
            paths = settings["paths"]
            provenance = saved["provenance"]
            if Path(paths["app0"]).resolve() != Path(provenance["game_root"]).resolve():
                raise SetupError("The bbhost app0 changed. Randomize again.")
            if hashlib.sha256(Path(paths["eboot"]).read_bytes()).hexdigest() != provenance["eboot_sha256"]:
                raise SetupError("The bbhost eboot changed. Randomize again.")
            executable = Path(str(saved["argv"][0]))
            if hashlib.sha256(executable.read_bytes()).hexdigest() != provenance["bbhost_executable_sha256"]:
                raise SetupError("The patched bbhost executable changed. Randomize again.")
            overlay = preflight(result.overlay_path)
            if (overlay["overlay_identity_sha256"] != provenance["overlay_identity_sha256"]
                    or overlay["overlay_receipt_sha256"] != provenance["overlay_receipt_sha256"]):
                raise SetupError("The randomized build changed. Randomize again.")
            spec = offline_launch_spec(Path(str(saved["argv"][0])), config,
                                       result.overlay_path)
            self.bbhost_process = subprocess.Popen(spec["argv"], env=spec["env"],
                                                    cwd=spec["cwd"])
            self._set_status("Offline bbhost launched. Multiplayer is unavailable.", "BarOk")
            self._sync_widgets()
            self.root.after(1000, self._poll_bbhost_process)
        except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
            self.dialogs.showerror("bbhost launch failed", str(error), parent=self.root)

    def _poll_bbhost_process(self) -> None:
        if self.closing or self.bbhost_process is None:
            return
        if self.bbhost_process.poll() is None:
            self.root.after(1000, self._poll_bbhost_process)
            return
        self._set_status("Offline bbhost closed.")
        self._sync_widgets()

    def _cancel(self) -> None:
        if self.run is None:
            return
        self.run.cancel()
        self.cancel_button.state(["disabled"])
        self._set_status("Stopping… removing what this run wrote.")

    def _copy_log(self) -> None:
        text = self.log_text.get("1.0", "end").strip()
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        if self.run is None:
            self._set_status("Log copied to the clipboard.")

    def _open_logs(self) -> None:
        folder = self.dirs.logs
        folder.mkdir(parents=True, exist_ok=True)
        try:
            if sys.platform.startswith("win"):
                os.startfile(folder)  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(folder)])
            else:
                subprocess.Popen(["xdg-open", str(folder)])
        except OSError as error:
            self.dialogs.showerror("Could not open folder", f"{folder}\n\n{error}",
                                   parent=self.root)

    def _close(self) -> None:
        if self.run is not None:
            if self.closing or not self.dialogs.askyesno(
                    "Stop randomizing?",
                    "Randomizing is still running. Stop it and quit?\n\nThe app removes "
                    "everything this run wrote before it closes. If the package is already "
                    "being added to BBLauncher, that finishes first.", parent=self.root):
                return
            self.closing = True
            self._cancel()
            return
        self._save()
        self.root.destroy()


def run_gui(*, package_root: Path, dirs: AppDirs | None = None,
            pipeline: RandomizerPipeline | None = None) -> int:
    app_dirs = dirs or default_app_dirs()
    enable_dpi_awareness()
    root = tk.Tk()
    RandomizerWindow(root, dirs=app_dirs, pipeline=pipeline or RandomizerPipeline(
        package_root=package_root, dirs=app_dirs))
    root.mainloop()
    return 0
