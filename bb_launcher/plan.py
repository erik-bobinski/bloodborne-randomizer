"""Hash-pinned process plan generation (bb-archipelago#65 slice 3).

A packaged player should never hand-write the launch plan: the package already
carries the client and the planner tools, and the plan's
per-machine paths are exactly the kind of tester-authored JSON the launcher
exists to retire. This module builds a `bb-launcher-process-plan-v1` document
from discovered or selected components:

- every executable is pinned by SHA-256 at generation time;
- the AP client's config and ledger are the `{runtime_config}` / `{ledger}`
  placeholders the launcher substitutes at launch, so the plan is portable
  across machines and sessions;
- shadPS4 is told to boot the game by PATH, through the same mechanism: the
  `{game_path}` placeholder resolves at launch to the game directory the
  launcher settings already name (bb-archipelago#177). The bare `CUSA03173`
  game ID it used to pass could only be resolved against shadPS4's own
  `install_dirs` config, which is empty on any never-configured emulator copy,
  so a correct launcher setup still died with "Game ID or file path not
  found". Passing the directory keeps shadPS4's `<serial>-patch` and
  `<serial>-mods` overlay resolution intact (CUSA03173 or CUSA00900): the emulator derives both from
  the booted eboot's own parent folder, not from its library config;
- the client derives the active character from fresh shadPS4 save-write events
  and durably binds that verified slot before checks or deliveries can arm.

A generated plan has exactly two children: shadPS4 and the AP client
(bb-archipelago#153). Item delivery is the client's own native path, which is
its default; the Cheat Engine bridge is no longer part of the packaged shape.
It survives only as a host-directed fallback (`--delivery=ce-bridge`, Cheat
Engine opened by hand), because the bridge can mark a backlog of items as
delivered when none arrived and lose them for the run (#163). A dead lane the
launcher keeps arming is a lane players end up on silently.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .client_config import (
    CLIENT_LOG_FLAG,
    CLIENT_LOG_PLACEHOLDER,
    GAME_PATH_PLACEHOLDER,
    TRACKER_VIEW_PLACEHOLDER,
)
from .core import (
    OVERLAY_LAYER_NAME,
    OVERLAY_MANIFEST_NAME,
    ValidationError,
    _write_json_atomic,
    sha256_file,
)
from .workflow import PROCESS_PLAN_FORMAT, load_process_plan


DEFAULT_SHAD_BUILD = "0.18.0"
# Where a launcher package keeps the in-game overlay layer, under tools/.
OVERLAY_DIR_NAME = "bb_tracker_layer"
# What a generated plan hands shadPS4 as its positional game argument. shadPS4
# 0.18's CLI takes "Game path or ID" positionally and only falls back to its
# library config when the argument is not an existing path, so a real directory
# needs no in-emulator setup at all.
GAME_PATH_ARGUMENT = "{" + GAME_PATH_PLACEHOLDER + "}"
# 38281 is MultiServer's default port; 38282 only ever existed here.
DEFAULT_SERVER = "localhost:38281"
# Where the AP client writes its own session log. Resolved at launch to this
# session's ``client.log``, the same file the early-exit dialog reads
# (bb-archipelago#181).
CLIENT_LOG_ARGUMENT = "{" + CLIENT_LOG_PLACEHOLDER + "}"


def _pinned_executable(raw: Path | str, label: str) -> dict[str, Any]:
    path = Path(raw).expanduser().resolve()
    if not path.is_file() or path.is_symlink():
        raise ValidationError(f"{label} is not a regular file: {path}")
    return {"path": path, "sha256": sha256_file(path)}


def generate_process_plan(
    *,
    shad_executable: Path | str,
    runtime_build: str,
    slot: str,
    client_executable: Path | str,
    shad_build: str = DEFAULT_SHAD_BUILD,
    server: str = DEFAULT_SERVER,
    dock_tracker: bool = False,
    overlay_layer_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Build the plan document. Pure I/O: reads only the pinned executables.

    `dock_tracker` starts the client with its tracker docked over the game
    window (docs/SPEC-in-game-tracker.md, section 4). Off, the arguments are
    exactly what they were before the option existed.

    `overlay_layer_dir` (a folder holding the overlay layer's manifest and
    DLL) turns on the in-game overlay: shadPS4 alone gets the Vulkan layer in
    its environment, and the client writes the view the layer draws
    (docs/SPEC-in-game-tracker.md sections 4 and 7.3).
    """

    if not runtime_build.strip():
        raise ValidationError("process plan generation requires a runtime build")
    if not shad_build.strip():
        raise ValidationError("process plan generation requires a shadPS4 build")
    if not slot.strip():
        raise ValidationError("process plan generation requires the AP slot name")
    if not server.strip() or any(character.isspace() for character in server):
        raise ValidationError(f"invalid AP server address: {server!r}")
    overlay_environment: dict[str, str] | None = None
    if overlay_layer_dir is not None:
        layer_dir = Path(overlay_layer_dir).expanduser().resolve()
        if not (layer_dir / OVERLAY_MANIFEST_NAME).is_file():
            raise ValidationError(
                f"the in-game overlay is not installed: no {OVERLAY_MANIFEST_NAME} in {layer_dir}"
            )
        overlay_environment = {
            "VK_ADD_LAYER_PATH": str(layer_dir),
            "VK_INSTANCE_LAYERS": OVERLAY_LAYER_NAME,
            "BB_TRACKER_VIEW": "{" + TRACKER_VIEW_PLACEHOLDER + "}",
        }
    shad = _pinned_executable(shad_executable, "shadPS4 executable")
    client = _pinned_executable(client_executable, "AP client executable")
    processes: list[dict[str, Any]] = [
        {
            "name": "shadPS4",
            "executable": str(shad["path"]),
            "sha256": shad["sha256"],
            "arguments": [GAME_PATH_ARGUMENT],
            # Only with the overlay on: the layer is enabled on shadPS4 alone.
            **({"environment": overlay_environment} if overlay_environment else {}),
        }
    ]
    processes.append(
        {
            "name": "AP client",
            "executable": str(client["path"]),
            "sha256": client["sha256"],
            "arguments": [
                server,
                slot,
                "{runtime_config}",
                "{ledger}",
                # The client tees its own output to the console AND this file
                # (clients#425): the console stays live for the player while
                # client.log keeps the evidence a startup refusal needs. The
                # launcher does not redirect this entry -- see
                # `resolve_process_plan` (bb-archipelago#181).
                CLIENT_LOG_FLAG,
                CLIENT_LOG_ARGUMENT,
                # Only when asked: a client older than the flag would read an
                # unknown argument as its optional password.
                *(["--dock-tracker"] if dock_tracker else []),
                *(["--overlay-view", "{" + TRACKER_VIEW_PLACEHOLDER + "}"]
                  if overlay_environment else []),
            ],
        }
    )
    return {
        "format": PROCESS_PLAN_FORMAT,
        "shad_build": shad_build,
        "runtime_build": runtime_build,
        "processes": processes,
    }


def write_process_plan(path: Path | str, plan: dict[str, Any], *, force: bool = False) -> Path:
    """Publish a generated plan atomically, then prove it loads.

    An existing plan is never overwritten without `force`: a player may have
    hand-validated their launch arguments, and regeneration must not silently
    replace them.
    """

    destination = Path(path).expanduser().resolve()
    if destination.exists() and not force:
        raise ValidationError(
            f"process plan already exists: {destination} (use force to regenerate it)"
        )
    _write_json_atomic(destination, plan)
    loaded = load_process_plan(destination)
    if len(loaded.processes) != len(plan["processes"]):
        raise ValidationError(f"generated process plan {destination} did not round-trip")
    return destination
