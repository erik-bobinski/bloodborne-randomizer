"""The standalone randomizer's displayed product version.

This is the single source the window title and run logs read.  Packaging can
stamp a release by bundling ``standalone-version.json`` (``{"product_version":
"..."}``) at the root of the frozen application's resources; without it the
development default is shown.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

DEV_VERSION = "dev"
VERSION_FILE_NAME = "standalone-version.json"


def _resource_root() -> Path:
    bundled = getattr(sys, "_MEIPASS", None)
    if bundled:
        return Path(bundled)
    return Path(__file__).resolve().parents[2]


def product_version(resource_root: Path | None = None) -> str:
    """Return the stamped product version, or :data:`DEV_VERSION`."""
    path = (resource_root or _resource_root()) / VERSION_FILE_NAME
    try:
        value = json.loads(path.read_text(encoding="utf-8")).get("product_version")
    except (OSError, ValueError, AttributeError):
        return DEV_VERSION
    if isinstance(value, str) and value.strip():
        return " ".join(value.split())
    return DEV_VERSION
