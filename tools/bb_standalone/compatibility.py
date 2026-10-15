"""Read-only standalone install identity, source layering, and release policy.

This module deliberately does not import the AP launcher: recognizing a title
here must never add it to the AP runtime allowlist. A source digest is evidence
of which file was inspected, not proof that a regional build is supported.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import stat
import struct
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Iterable, Mapping

from .catalog import catalog_sha256
from .schema import GAMEPARAM_PATH, PARAMDEF_PATH


INSPECTABLE_SERIALS = frozenset({"CUSA03173", "CUSA00900"})
APP_VERSION = "01.09"
PROFILE_REVISION = "bb-standalone-CUSA03173-01.09-r2"
# CUSA00900 1.09 was inspected against CUSA03173 1.09 on 2026-10-13: the
# gameparam/paramdef archives, every main-game and DLC map and event file and
# every AI script are byte-identical, and all 712 catalogued item and DLC award
# targets match. Only base-layer Chalice Dungeon (m29) files differ, which
# boss shuffle reads; boss shuffle is not a profile capability here.
REGIONAL_PROFILE_REVISIONS = {
    "CUSA03173": PROFILE_REVISION,
    "CUSA00900": "bb-standalone-CUSA00900-01.09-r1",
}
GAMEPLAY_TESTED_SERIALS = frozenset({"CUSA03173"})
PROFILE_CATALOG_SHA256 = "8cf1c60fbebc734dfcccd02d2d2fb98b8b5c386cc3a0d4722b9b9e9fc22486be"
PROFILE_DEPENDENCIES_SHA256 = "7e02871eecbee786ea30685d4692c68bbe5ba2369513f6e3422761d89743d513"
ALL_CAPABILITIES = frozenset({"items", "enemies", "expanded_coverage", "dlc"})
_PACKAGE_ROOT = Path(__file__).resolve().parents[2]
# Profile identity hashes these shipped data files in source and frozen builds.
# Only files the 1.0.1-rc.1 package already ships are listed, so the profile adds
# nothing to the distribution. Item awards are pinned by the catalog digest.
PROFILE_DEPENDENCIES = (
    "research/enemizer/enemy_tags.json",
    "research/enemizer/slot_policy.json",
    "research/enemizer/release_contracts.json",
    "research/enemizer/release_spawns.json",
    "research/enemizer/release_chara.json",
    "research/enemizer/release_wakeup.json",
)
# SHA-256 values recorded for the CUSA03173 inputs in the private research
# bundle (not shipped; see docs/INPUTS-BUNDLE.md).
# These compare two exact archives only; they do not prove all award/map/event
# contracts or establish a CUSA00900 release profile.
REFERENCE_HASHES = {
    GAMEPARAM_PATH: "581e28302a231a10ad333806dfc90f41425db4f9f146799dca625f8d83c760c3",
    PARAMDEF_PATH: "8a3f7ffed82c2c99903105ab151f51ad271017b291b37c721e10052e252b2296",
}
_TITLE_ID = re.compile(r"CUSA[0-9]{5}\Z")
_APP_VER = re.compile(r"[0-9]{2}\.[0-9]{2}\Z")


class CompatibilityError(ValueError):
    """Installation or standalone capability failed closed."""


def _is_link(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        junction = getattr(path, "is_junction", None)
        if junction is not None and junction():
            return True
        # Path.is_junction was introduced in 3.12. Windows Python 3.11
        # exposes reparse-point attributes through lstat instead.
        try:
            attributes = path.lstat().st_file_attributes
        except (FileNotFoundError, AttributeError):
            return False
        return bool(attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))
    except OSError as exc:
        raise CompatibilityError("could not inspect source path attributes") from exc


def _reject_links(path: Path) -> None:
    for part in (path, *path.parents):
        if _is_link(part):
            raise CompatibilityError("source path contains a symbolic link or junction")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as exc:
        raise CompatibilityError("could not read source file") from exc
    return digest.hexdigest()


def _relative(raw: str) -> PurePosixPath:
    if not isinstance(raw, str) or not raw or "\\" in raw or ":" in raw:
        raise CompatibilityError("source path must be a nonempty relative POSIX path")
    path = PurePosixPath(raw)
    if (path.is_absolute() or path.as_posix() != raw or
            any(part in ("", ".", "..") for part in raw.split("/"))):
        raise CompatibilityError(f"unsafe source path: {raw!r}")
    return path


def _inside_regular(root: Path, relative: PurePosixPath) -> Path:
    """Reject links at every level, including a link to an external source."""
    _reject_links(root)
    current = root
    for part in relative.parts:
        current = current / part
        if _is_link(current):
            raise CompatibilityError(f"source path contains a symbolic link or junction: {relative}")
    return current


def _read_sfo(path: Path) -> dict[str, str]:
    if _is_link(path) or not path.is_file():
        raise CompatibilityError("installation has no regular sce_sys/param.sfo")
    try:
        data = path.read_bytes()
        magic, _version, keys_at, values_at, count = struct.unpack_from("<4s4I", data)
        if magic != b"\0PSF" or count > 1024 or 20 + count * 16 > keys_at:
            raise ValueError("invalid header")
        if not 20 <= keys_at <= values_at <= len(data):
            raise ValueError("invalid table offsets")
        fields: dict[str, str] = {}
        for index in range(count):
            key_offset, kind, length, capacity, value_offset = struct.unpack_from(
                "<HHIII", data, 20 + 16 * index)
            key_start = keys_at + key_offset
            if key_start >= values_at:
                raise ValueError("key outside key table")
            key_end = data.index(b"\0", key_start, values_at)
            key = data[key_start:key_end].decode("utf-8")
            if not key or key in fields:
                raise ValueError("empty or duplicate key")
            if length > capacity or values_at + value_offset + length > len(data):
                raise ValueError("value outside value table")
            if kind in (0x0204, 0x0004):
                value = data[values_at + value_offset: values_at + value_offset + length]
                fields[key] = value.rstrip(b"\0").decode("utf-8")
        return fields
    except (OSError, struct.error, UnicodeError, ValueError) as exc:
        reason = "I/O error" if isinstance(exc, OSError) else str(exc)
        raise CompatibilityError(f"malformed PARAM.SFO: {reason}") from exc


def _identity(directory: Path) -> tuple[str, str]:
    fields = _read_sfo(_inside_regular(directory, PurePosixPath("sce_sys/param.sfo")))
    serial, version = fields.get("TITLE_ID"), fields.get("APP_VER")
    if not serial or not _TITLE_ID.fullmatch(serial):
        raise CompatibilityError("PARAM.SFO has missing or invalid TITLE_ID")
    if not version or not _APP_VER.fullmatch(version):
        raise CompatibilityError("PARAM.SFO has missing or invalid APP_VER")
    return serial, version


def _has_sfo(directory: Path) -> bool:
    return (directory / "sce_sys" / "param.sfo").exists()


def _base_candidates(root: Path) -> list[Path]:
    if root.name.casefold() == "dvdroot_ps4":
        root = root.parent
    if _has_sfo(root):
        return [root]
    if _has_sfo(root / "Image0"):
        return [root / "Image0"]
    if not root.is_dir():
        raise CompatibilityError("installation directory does not exist")
    found: list[Path] = []
    try:
        for child in root.iterdir():
            if not child.is_dir() or _is_link(child):
                continue
            lower = child.name.casefold()
            if lower.endswith(("-patch", "-update", "-mods", "-mods-user")):
                continue
            if _has_sfo(child):
                found.append(child)
            elif _has_sfo(child / "Image0"):
                found.append(child / "Image0")
    except OSError as exc:
        raise CompatibilityError("could not enumerate installation directory") from exc
    return sorted(found)


def _selected_installation(root: Path) -> tuple[Path, Path | None]:
    """Map an explicitly selected update to its owning base, never to itself."""
    if root.name.casefold() == "dvdroot_ps4":
        root = root.parent
    if any(part.name.casefold().endswith(("-mods", "-mods-user"))
           for part in (root, *root.parents)):
        raise CompatibilityError("an active mod overlay is not a game installation")
    selected_update: Path | None = None
    if root.name.casefold() == "image0" and root.parent.name.casefold().endswith(
            ("-patch", "-update", "-mods", "-mods-user")):
        owner = root.parent
        suffix = next(s for s in ("-mods-user", "-update", "-patch", "-mods")
                      if owner.name.casefold().endswith(s))
        if suffix.startswith("-mods"):
            raise CompatibilityError("an active mod overlay is not a game installation")
        selected_update = root
        root = owner.parent / owner.name[:-len(suffix)] / "Image0"
    elif root.name.casefold().endswith(("-patch", "-update", "-mods", "-mods-user")):
        suffix = next(s for s in ("-mods-user", "-update", "-patch", "-mods")
                      if root.name.casefold().endswith(s))
        if suffix.startswith("-mods"):
            raise CompatibilityError("an active mod overlay is not a game installation")
        selected_update = root / "Image0" if _has_sfo(root / "Image0") else root
        root = root.with_name(root.name[:-len(suffix)])
    if selected_update is not None and not _has_sfo(root) and not _has_sfo(root / "Image0"):
        raise CompatibilityError("selected update has no owning base installation")
    return root, selected_update


@dataclass(frozen=True)
class StandaloneInstall:
    root: Path
    base: Path
    patch: Path | None
    mods: Path
    serial: str
    app_version: str
    base_version: str

    def content_backends(self) -> list[tuple[str, Path]]:
        layers = [("patch", self.patch)] if self.patch is not None else []
        return [(name, path) for name, path in layers if path is not None] + [("base", self.base)]

    def resolve_file(self, relative: str, *, include_mods: bool = False) -> tuple[str, Path]:
        path = _relative(relative)
        # This resolver only supplies original game inputs, regardless of the
        # legacy launcher's optional include_mods argument.
        if include_mods:
            raise CompatibilityError("standalone source resolution may not include mods")
        for name, layer in self.content_backends():
            candidate = _inside_regular(layer, path)
            if candidate.is_file():
                return name, candidate
        raise CompatibilityError(f"source file is absent from base and update: {path}")

    def source_layers(self, paths: Iterable[str]) -> dict[str, dict[str, str]]:
        result: dict[str, dict[str, str]] = {}
        for raw in paths:
            relative = _relative(raw).as_posix()
            layer, source = self.resolve_file(relative)
            result[relative] = {"layer": layer, "sha256": _sha256(source)}
        return result

    def stage_source_directory(self, relative: str, destination: Path | str, *,
                               suffixes: tuple[str, ...] | None = None,
                               top_level_only: bool = False) -> dict[str, dict[str, str]]:
        """Merge source directory into a fresh staging tree; update wins.

        The caller owns the destination. Its contents must be empty so an old
        staging file cannot masquerade as a source file.
        """
        path = _relative(relative)
        output = Path(destination).expanduser().resolve()
        if output.exists() and (not output.is_dir() or any(output.iterdir())):
            raise CompatibilityError("source staging destination must be an empty directory")
        for _, layer in self.content_backends():
            if output == layer or layer in output.parents or output in layer.parents:
                raise CompatibilityError("source staging destination overlaps an installation layer")
        selected: dict[str, tuple[str, Path]] = {}
        case_names: dict[str, str] = {}
        for name, layer in reversed(self.content_backends()):
            directory = _inside_regular(layer, path)
            if not directory.exists():
                continue
            if not directory.is_dir():
                raise CompatibilityError(f"source is not a directory: {path}")
            for source in (directory.iterdir() if top_level_only else directory.rglob("*")):
                suffix = source.relative_to(directory)
                _inside_regular(directory, PurePosixPath(suffix.as_posix()))
                if source.is_file():
                    spelling = suffix.as_posix()
                    if suffixes is not None and not spelling.casefold().endswith(
                            tuple(s.casefold() for s in suffixes)):
                        continue
                    prior = case_names.setdefault(spelling.casefold(), spelling)
                    if prior != spelling:
                        raise CompatibilityError("source directory has a case-colliding file")
                    selected[spelling] = (name, source)
        if not selected:
            raise CompatibilityError(f"source directory has no matching files: {path}")
        output.mkdir(parents=True, exist_ok=True)
        result: dict[str, dict[str, str]] = {}
        for suffix, (name, source) in selected.items():
            target = output.joinpath(*PurePosixPath(suffix).parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            result[f"{path}/{suffix}"] = {"layer": name, "sha256": _sha256(source)}
        return result


def resolve_install(root: Path | str) -> StandaloneInstall:
    supplied = Path(root).expanduser()
    _reject_links(supplied.absolute())
    try:
        selection = supplied.resolve()
    except OSError as exc:
        raise CompatibilityError("could not resolve installation directory") from exc
    selection, selected_update = _selected_installation(selection)
    candidates = _base_candidates(selection)
    if not candidates:
        raise CompatibilityError("no game installation with sce_sys/param.sfo was found")
    if len(candidates) > 1:
        supported: list[Path] = []
        for candidate in candidates:
            try:
                candidate_serial, _ = _identity(candidate)
            except CompatibilityError:
                continue
            if candidate_serial in INSPECTABLE_SERIALS:
                supported.append(candidate)
        if len(supported) > 1:
            raise CompatibilityError("multiple supported game installations found; select one explicitly")
        if len(supported) == 1:
            candidates = supported
        else:
            raise CompatibilityError("no supported game installation was found")
    base = candidates[0]
    _reject_links(base)
    serial, base_version = _identity(base)
    if serial not in INSPECTABLE_SERIALS:
        raise CompatibilityError(f"unsupported TITLE_ID {serial}")
    parent = base.parent
    # An Image0 install may have an Image0-patch sibling or an enclosing
    # package-patch/Image0. Accept both forms but never two updates.
    patch_candidates = [parent / f"{base.name}{suffix}" for suffix in ("-patch", "-UPDATE")]
    if base.name == "Image0":
        patch_candidates += [base.parent.parent / f"{base.parent.name}{suffix}" / "Image0"
                             for suffix in ("-patch", "-UPDATE")]
    patches = [path for path in patch_candidates if path.exists() or path.is_symlink()]
    if len(patches) > 1:
        raise CompatibilityError("multiple update layers found; select a single matching update")
    patch = patches[0] if patches else None
    if selected_update is not None and patch != selected_update:
        raise CompatibilityError("selected update is not the matching installation update")
    if patch is not None:
        if _is_link(patch) or not patch.is_dir():
            raise CompatibilityError("update layer is not a regular directory")
        update_serial, version = _identity(patch)
        if update_serial != serial:
            raise CompatibilityError(f"update TITLE_ID {update_serial} conflicts with base {serial}")
    else:
        version = base_version
    if version != APP_VERSION:
        raise CompatibilityError(f"unsupported effective APP_VER {version}; requires {APP_VERSION}")
    return StandaloneInstall(parent, base, patch, parent / f"{base.name}-mods",
                             serial, version, base_version)


@dataclass(frozen=True)
class CompatibilityProfile:
    serial: str
    app_version: str
    revision: str
    catalog_sha256: str
    dependencies_sha256: str
    capabilities: frozenset[str]
    gameplay_tested: bool = True


def profile_dependencies_sha256() -> str:
    """Digest the exact shipped regional research dependencies, by name/hash."""
    manifest: dict[str, str] = {}
    for relative in PROFILE_DEPENDENCIES:
        path = _inside_regular(_PACKAGE_ROOT, _relative(relative))
        if not path.is_file():
            raise CompatibilityError(f"standalone profile dependency is missing: {relative}")
        if path.suffix.lower() in {".py", ".json", ".tsv"}:
            try:
                content = path.read_bytes().replace(b"\r\n", b"\n")
            except OSError as exc:
                raise CompatibilityError(f"standalone profile dependency is unreadable: {relative}") from exc
            manifest[relative] = hashlib.sha256(content).hexdigest()
        else:
            manifest[relative] = _sha256(path)
    return hashlib.sha256(json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def profile_for(serial: str, app_version: str) -> CompatibilityProfile | None:
    if app_version != APP_VERSION or serial not in REGIONAL_PROFILE_REVISIONS:
        return None
    catalog_digest = catalog_sha256()
    dependencies_digest = profile_dependencies_sha256()
    if (catalog_digest != PROFILE_CATALOG_SHA256 or
            dependencies_digest != PROFILE_DEPENDENCIES_SHA256):
        raise CompatibilityError("standalone profile data differs from pinned revision")
    return CompatibilityProfile(serial, app_version, REGIONAL_PROFILE_REVISIONS[serial],
                                catalog_digest, dependencies_digest,
                                ALL_CAPABILITIES,
                                gameplay_tested=serial in GAMEPLAY_TESTED_SERIALS)


def _requested(item_options: Any, enemy_options: Any) -> set[str]:
    needed = {"items"}
    if item_options is not None and (getattr(item_options, "include_dlc", False) or
                                     getattr(item_options, "include_dlc_gear", False)):
        needed.add("dlc")
    if enemy_options is not None and getattr(enemy_options, "enabled", False):
        needed.add("enemies")
        if getattr(enemy_options, "expanded_coverage", False):
            needed.add("expanded_coverage")
    return needed


def require_target(install: StandaloneInstall, item_options: Any = None,
                   enemy_options: Any = None) -> dict[str, Any]:
    profile = profile_for(install.serial, install.app_version)
    if profile is None:
        raise CompatibilityError(
            f"{install.serial} {install.app_version} is inspectable but has no validated "
            "standalone compatibility profile; native writes are unavailable")
    requested = _requested(item_options, enemy_options)
    unavailable = requested - profile.capabilities
    if unavailable:
        raise CompatibilityError(f"unavailable standalone capabilities: {', '.join(sorted(unavailable))}")
    return {"serial": install.serial, "app_version": install.app_version,
            "profile_revision": profile.revision,
            "catalog_sha256": profile.catalog_sha256,
            "dependencies_sha256": profile.dependencies_sha256,
            "capabilities": sorted(requested), "validation": "validated"}


def validate_target_metadata(target: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(target, Mapping):
        raise CompatibilityError("target metadata must be an object")
    serial, version = target.get("serial"), target.get("app_version")
    profile = profile_for(serial, version)
    if profile is None:
        raise CompatibilityError(f"{serial} {version} has no validated standalone profile")
    required_keys = {"serial", "app_version", "profile_revision", "catalog_sha256",
                     "dependencies_sha256",
                     "capabilities", "validation"}
    if set(target) not in (required_keys, required_keys | {"source_layers"}):
        raise CompatibilityError("target metadata has missing or unexpected fields")
    capabilities = target.get("capabilities")
    if (not isinstance(capabilities, list) or not capabilities or
            not all(isinstance(value, str) for value in capabilities) or
            len(set(capabilities)) != len(capabilities) or
            not set(capabilities) <= profile.capabilities):
        raise CompatibilityError("target capabilities are invalid for the profile")
    if "items" not in capabilities or ("expanded_coverage" in capabilities and "enemies" not in capabilities):
        raise CompatibilityError("target capability dependencies are invalid")
    if (target.get("profile_revision") != profile.revision or
            target.get("catalog_sha256") != profile.catalog_sha256 or
            target.get("dependencies_sha256") != profile.dependencies_sha256 or
            target.get("validation") != "validated"):
        raise CompatibilityError("target profile revision, catalog, dependencies, or validation differs from shipped profile")
    layers = target.get("source_layers", {})
    if not isinstance(layers, Mapping):
        raise CompatibilityError("target source_layers must be an object")
    for raw, record in layers.items():
        _relative(raw)
        if (not isinstance(record, Mapping) or set(record) != {"layer", "sha256"} or
                record.get("layer") not in ("base", "patch") or
                not isinstance(record.get("sha256"), str) or
                re.fullmatch(r"[0-9a-f]{64}", record["sha256"]) is None):
            raise CompatibilityError("target source layer provenance is invalid")
    return {key: target[key] for key in (
        "serial", "app_version", "profile_revision", "catalog_sha256", "dependencies_sha256",
        "capabilities", "validation")}


def validate_target_install(target: Mapping[str, Any], install: StandaloneInstall) -> None:
    normalized = validate_target_metadata(target)
    if (normalized["serial"], normalized["app_version"]) != (install.serial, install.app_version):
        raise CompatibilityError("selected installation identity differs from prepared target")
    for relative, record in target.get("source_layers", {}).items():
        layer, path = install.resolve_file(relative)
        if layer != record["layer"] or _sha256(path) != record["sha256"]:
            raise CompatibilityError(f"selected installation source changed: {relative}")


def _layer_files(install: StandaloneInstall, relative: str, suffix: str) -> list[str]:
    directory = _relative(relative)
    found: set[str] = set()
    for _, layer in install.content_backends():
        source = _inside_regular(layer, directory)
        if not source.is_dir():
            continue
        for path in source.rglob("*"):
            subpath = PurePosixPath(path.relative_to(layer).as_posix())
            _inside_regular(layer, subpath)
            if path.is_file() and path.name.endswith(suffix):
                found.add(subpath.as_posix())
    return sorted(found)


def inspect_install(root: Path | str, *, item_options: Any = None,
                    enemy_options: Any = None,
                    relative_paths: Iterable[str] | None = None) -> dict[str, Any]:
    """Return shareable facts without absolute paths or private game bytes."""
    report: dict[str, Any] = {"format": "bb-standalone-inspection-v1", "failures": []}
    try:
        install = resolve_install(root)
    except CompatibilityError as exc:
        # Resolver errors are intentionally path-free. Never serialize the
        # selected root or exception chains into a shareable report.
        report["failures"].append(str(exc))
        return report
    report["observed_identity"] = {
        "serial": install.serial, "base_app_version": install.base_version,
        "effective_app_version": install.app_version,
        "layout": "split" if install.patch is not None else "merged",
    }
    requested = _requested(item_options, enemy_options)
    report["selected_options"] = {
        "include_dlc": bool(getattr(item_options, "include_dlc", False)),
        "include_dlc_gear": bool(getattr(item_options, "include_dlc_gear", False)),
        "randomize_enemies": bool(getattr(enemy_options, "enabled", False)),
        "expanded_coverage": bool(getattr(enemy_options, "expanded_coverage", False)),
    }
    report["requested_capabilities"] = sorted(requested)
    paths = list(relative_paths) if relative_paths is not None else [GAMEPARAM_PATH, PARAMDEF_PATH]
    if relative_paths is None:
        # Static item awards include direct map placements and indirect event
        # routes. Hash the available files so regional comparison can proceed
        # without treating mere presence as semantic equivalence.
        for category, extension in (("dvdroot_ps4/map/MapStudio", ".msb.dcx"),
                                    ("dvdroot_ps4/event", ".emevd.dcx")):
            try:
                paths.extend(_layer_files(install, category, extension))
            except CompatibilityError as exc:
                report["failures"].append(f"source inventory {category}: {exc}")
        if "enemies" in requested:
            try:
                paths.extend(_layer_files(install, "dvdroot_ps4/script", ".luabnd.dcx"))
            except CompatibilityError as exc:
                report["failures"].append(f"source inventory dvdroot_ps4/script: {exc}")
    if "expanded_coverage" in requested:
        paths.append("dvdroot_ps4/event/m24_01_00_00.emevd.dcx")
    sources: dict[str, dict[str, str]] = {}
    for raw in paths:
        try:
            sources.update(install.source_layers([raw]))
        except CompatibilityError as exc:
            # A caller-supplied path may be absolute or personally identifying.
            # Only report the safe relative spelling; never echo unsafe input.
            try:
                safe = _relative(raw).as_posix()
            except CompatibilityError:
                safe = "(unsafe path)"
            report["failures"].append(f"source {safe}: {exc if safe != '(unsafe path)' else 'unsafe source path'}")
    report["sources"] = sources
    try:
        profile = profile_for(install.serial, install.app_version)
    except CompatibilityError as exc:
        report["failures"].append(str(exc))
        profile = None
    report["profile_comparison"] = {
        "profile_revision": profile.revision if profile else None,
        "catalog_sha256": profile.catalog_sha256 if profile else None,
        "dependencies_sha256": profile.dependencies_sha256 if profile else None,
        "supported_capabilities": sorted(profile.capabilities) if profile else [],
        "gameplay_tested": profile.gameplay_tested if profile else False,
        "reference": "CUSA03173 01.09 parambnd archives (private research inputs, not shipped)",
        "whole_file_hashes": {
            path: {"reference_sha256": expected,
                   "matches_reference": sources.get(path, {}).get("sha256") == expected}
            for path, expected in REFERENCE_HASHES.items()
        },
        "semantic_contract": "not established by whole-file hashes alone",
    }
    if profile is None:
        report["failures"].append(
            f"{install.serial} {install.app_version} has no validated standalone profile")
    else:
        missing = requested - profile.capabilities
        if missing:
            report["failures"].append(f"unavailable capabilities: {', '.join(sorted(missing))}")
    return report
