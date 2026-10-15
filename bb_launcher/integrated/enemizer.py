"""Validated integrated protocol representation of workflow enemizer choices."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any, Mapping

from .protocol import ProtocolError


_BOOLEAN_FIELDS = (
    "enabled", "allow_tier_mixing", "preserve_locomotion", "normalize_scaling",
    "no_winter_lanterns", "boss_canary", "release_contracts", "release_spawns", "release_chara",
)
_OPTIONAL_TEXT_FIELDS = ("seed", "boss_pool", "rng_version")


def parse_enemizer_options(params: Mapping[str, Any]):
    """Parse the prepare request; integrated launches default to no randomization."""

    from ..workflow import EnemizerOptions

    raw = params.get("enemizer", {})
    if raw is None:
        raw = {}
    if not isinstance(raw, Mapping):
        raise ProtocolError("bad-request", "enemizer must be an object")
    allowed = set(_BOOLEAN_FIELDS) | set(_OPTIONAL_TEXT_FIELDS) | {"boss_selection"}
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise ProtocolError("bad-request", "unknown enemizer option(s): " + ", ".join(unknown))
    values: dict[str, Any] = {name: False for name in _BOOLEAN_FIELDS}
    values["normalize_scaling"] = True
    values.update({name: None for name in _OPTIONAL_TEXT_FIELDS})
    for name in _BOOLEAN_FIELDS:
        if name in raw:
            if not isinstance(raw[name], bool):
                raise ProtocolError("bad-request", f"enemizer.{name} must be a boolean")
            values[name] = raw[name]
    for name in _OPTIONAL_TEXT_FIELDS:
        if name in raw and raw[name] is not None and not isinstance(raw[name], str):
            raise ProtocolError("bad-request", f"enemizer.{name} must be a string or null")
        values[name] = raw.get(name)
    if values["rng_version"] is not None:
        from tools.bb_enemizer.rng_version import validate_rng_version
        try:
            validate_rng_version(values["rng_version"])
        except ValueError as exc:
            raise ProtocolError("bad-request", str(exc)) from exc
    selection = raw.get("boss_selection", [])
    if not isinstance(selection, list) or not all(isinstance(item, str) for item in selection):
        raise ProtocolError("bad-request", "enemizer.boss_selection must be a list of strings")
    # Player-facing presets own these policies; stale settings must not
    # silently reintroduce controls removed from the launcher. Boss shuffle is
    # Vanilla bosses unless the player chose bosses.
    values["preserve_locomotion"] = False
    pool = values["boss_pool"] if values["boss_pool"] in ("reviewed", "custom") else "reviewed"
    values["boss_pool"] = pool if values["enabled"] else None
    values["boss_selection"] = ()
    if values["boss_pool"] == "custom":
        from tools.bb_enemizer.boss_selection import normalize_selection
        try:
            values["boss_selection"] = normalize_selection(selection)
        except ValueError as exc:
            raise ProtocolError("bad-request", f"enemizer.boss_selection: {exc}") from exc
    return EnemizerOptions(**values)


def enemizer_options_record(options: Any) -> dict[str, Any]:
    record = asdict(options)
    # The selection is reported only for the custom pool, so existing records
    # keep their shape.
    selection = record.pop("boss_selection", ())
    if record.get("boss_pool") == "custom":
        record["boss_selection"] = list(selection)
    return record
