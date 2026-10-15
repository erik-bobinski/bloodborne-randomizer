"""Synthetic installation identity and source provenance regression tests."""

import hashlib
import struct
from pathlib import Path

import pytest

from tools.bb_standalone.compatibility import (
    CompatibilityError, inspect_install, profile_for, require_target,
    resolve_install, validate_target_install, validate_target_metadata,
)
from tools.bb_standalone.schema import GAMEPARAM_PATH, PARAMDEF_PATH
from tools.bb_standalone.generate import StandaloneOptions


def sfo(path: Path, fields: dict[str, str]) -> None:
    keys = bytearray()
    values = bytearray()
    entries = []
    for key, value in fields.items():
        key_at = len(keys)
        keys.extend(key.encode() + b"\0")
        data = value.encode() + b"\0"
        value_at = len(values)
        values.extend(data)
        entries.append(struct.pack("<HHIII", key_at, 0x0204, len(data), len(data), value_at))
    keys_at = 20 + 16 * len(entries)
    values_at = keys_at + len(keys)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(struct.pack("<4s4I", b"\0PSF", 0x101, keys_at, values_at,
                                 len(entries)) + b"".join(entries) + keys + values)


def install(root: Path, serial: str = "CUSA03173", *, split: bool = False,
            name: str = "unexpected-name") -> tuple[Path, Path | None]:
    base = root / name
    sfo(base / "sce_sys/param.sfo", {"TITLE_ID": serial,
                                     "APP_VER": "01.00" if split else "01.09"})
    patch = root / f"{name}-patch" if split else None
    if patch:
        sfo(patch / "sce_sys/param.sfo", {"TITLE_ID": serial, "APP_VER": "01.09"})
    return base, patch


def source(root: Path, relative: str, data: bytes) -> None:
    path = root.joinpath(*relative.split("/"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def test_real_sfo_identity_and_direct_forms(tmp_path: Path) -> None:
    base, _ = install(tmp_path, "CUSA00900", name="other")
    for selected in (base, base / "dvdroot_ps4", base / "DVDROOT_PS4", tmp_path):
        observed = resolve_install(selected)
        assert observed.serial == "CUSA00900"
        assert observed.mods == tmp_path / "other-mods"
    profile = profile_for("CUSA00900", "01.09")
    assert profile is not None and profile.revision == "bb-standalone-CUSA00900-01.09-r1"
    assert profile.gameplay_tested is False
    assert profile_for("CUSA00207", "01.09") is None
    assert profile_for("CUSA00900", "01.00") is None
    assert require_target(resolve_install(base))["serial"] == "CUSA00900"
    report = inspect_install(base)
    assert report["observed_identity"]["serial"] == "CUSA00900"
    assert report["profile_comparison"]["gameplay_tested"] is False
    assert not any("no validated" in failure for failure in report["failures"]), report["failures"]
    assert str(tmp_path) not in str(report)


def test_patch_precedence_fallback_and_stage(tmp_path: Path) -> None:
    base, patch = install(tmp_path, split=True)
    assert patch is not None
    source(base, GAMEPARAM_PATH, b"base")
    source(patch, GAMEPARAM_PATH, b"update")
    source(base, PARAMDEF_PATH, b"fallback")
    source(base, "dvdroot_ps4/map/MapStudio/a.msb.dcx", b"a-base")
    source(patch, "dvdroot_ps4/map/MapStudio/a.msb.dcx", b"a-update")
    source(base, "dvdroot_ps4/map/MapStudio/b.msb.dcx", b"b")
    source(base, "dvdroot_ps4/map/MapStudio/readme.txt", b"ignore")
    observed = resolve_install(base)
    assert observed.resolve_file(GAMEPARAM_PATH)[0] == "patch"
    assert observed.resolve_file(PARAMDEF_PATH)[0] == "base"
    layers = observed.source_layers([GAMEPARAM_PATH, PARAMDEF_PATH])
    assert layers[GAMEPARAM_PATH] == {"layer": "patch", "sha256": hashlib.sha256(b"update").hexdigest()}
    assert layers[PARAMDEF_PATH]["layer"] == "base"
    staged = observed.stage_source_directory("dvdroot_ps4/map/MapStudio", tmp_path / "stage",
                                             suffixes=(".msb.dcx",), top_level_only=True)
    assert (tmp_path / "stage/a.msb.dcx").read_bytes() == b"a-update"
    assert (tmp_path / "stage/b.msb.dcx").read_bytes() == b"b"
    assert not (tmp_path / "stage/readme.txt").exists()
    assert staged["dvdroot_ps4/map/MapStudio/a.msb.dcx"]["layer"] == "patch"


def test_direct_update_selection_normalizes_to_base(tmp_path: Path) -> None:
    base, patch = install(tmp_path, split=True)
    assert patch is not None
    source(base, GAMEPARAM_PATH, b"base fallback")
    source(patch, PARAMDEF_PATH, b"update precedence")
    for selected in (patch, patch / "dvdroot_ps4"):
        observed = resolve_install(selected)
        assert observed.base == base
        assert observed.patch == patch
        assert observed.mods == tmp_path / "unexpected-name-mods"
        assert observed.resolve_file(GAMEPARAM_PATH)[0] == "base"
        assert observed.resolve_file(PARAMDEF_PATH)[0] == "patch"


def test_direct_image0_update_selection_normalizes_to_base(tmp_path: Path) -> None:
    base = tmp_path / "game" / "Image0"
    update = tmp_path / "game-UPDATE" / "Image0"
    sfo(base / "sce_sys/param.sfo", {"TITLE_ID": "CUSA03173", "APP_VER": "01.00"})
    sfo(update / "sce_sys/param.sfo", {"TITLE_ID": "CUSA03173", "APP_VER": "01.09"})
    source(base, GAMEPARAM_PATH, b"base fallback")
    observed = resolve_install(update)
    assert observed.base == base
    assert observed.patch == update
    assert observed.resolve_file(GAMEPARAM_PATH)[0] == "base"
    sibling_update = tmp_path / "game" / "Image0-patch"
    update.rename(sibling_update)
    observed = resolve_install(sibling_update)
    assert observed.base == base
    assert observed.patch == sibling_update


def test_direct_mod_overlay_cannot_be_a_source(tmp_path: Path) -> None:
    base, _ = install(tmp_path)
    mods = tmp_path / "unexpected-name-mods"
    sfo(mods / "sce_sys/param.sfo", {"TITLE_ID": "CUSA03173", "APP_VER": "01.09"})
    source(mods, GAMEPARAM_PATH, b"active overlay")
    for selected in (mods, mods / "dvdroot_ps4"):
        with pytest.raises(CompatibilityError, match="active mod overlay"):
            resolve_install(selected)
    nested = mods / "preset"
    sfo(nested / "sce_sys/param.sfo", {"TITLE_ID": "CUSA03173", "APP_VER": "01.09"})
    with pytest.raises(CompatibilityError, match="active mod overlay"):
        resolve_install(nested)
    assert resolve_install(base).base == base


def test_direct_orphan_update_is_rejected(tmp_path: Path) -> None:
    update = tmp_path / "missing-patch"
    sfo(update / "sce_sys/param.sfo", {"TITLE_ID": "CUSA03173", "APP_VER": "01.09"})
    with pytest.raises(CompatibilityError, match="owning base"):
        resolve_install(update)


def test_conflicting_and_missing_update_metadata_fail(tmp_path: Path) -> None:
    base, patch = install(tmp_path, split=True)
    assert patch is not None
    sfo(patch / "sce_sys/param.sfo", {"TITLE_ID": "CUSA00900", "APP_VER": "01.09"})
    with pytest.raises(CompatibilityError, match="conflicts"):
        resolve_install(base)
    (patch / "sce_sys/param.sfo").unlink()
    with pytest.raises(CompatibilityError, match="param.sfo"):
        resolve_install(base)
    sfo(patch / "sce_sys/param.sfo", {"TITLE_ID": "CUSA03173", "APP_VER": "01.09"})
    sfo(tmp_path / "unexpected-name-UPDATE/sce_sys/param.sfo",
        {"TITLE_ID": "CUSA03173", "APP_VER": "01.09"})
    with pytest.raises(CompatibilityError, match="multiple update"):
        resolve_install(base)


def test_ambiguous_parent_and_versions(tmp_path: Path) -> None:
    first, _ = install(tmp_path, name="one")
    install(tmp_path, name="two")
    with pytest.raises(CompatibilityError, match="multiple supported game installations"):
        resolve_install(tmp_path)
    sfo(first / "sce_sys/param.sfo", {"TITLE_ID": "CUSA03173", "APP_VER": "01.08"})
    with pytest.raises(CompatibilityError, match="APP_VER"):
        resolve_install(first)


def test_image0_and_unrelated_title_in_parent(tmp_path: Path) -> None:
    base = tmp_path / "game" / "Image0"
    update = tmp_path / "game-patch" / "Image0"
    sfo(base / "sce_sys/param.sfo", {"TITLE_ID": "CUSA03173", "APP_VER": "01.00"})
    sfo(update / "sce_sys/param.sfo", {"TITLE_ID": "CUSA03173", "APP_VER": "01.09"})
    source(update, GAMEPARAM_PATH, b"patched")
    sfo(tmp_path / "unrelated/sce_sys/param.sfo",
        {"TITLE_ID": "CUSA99999", "APP_VER": "01.09"})
    observed = resolve_install(tmp_path)
    assert observed.base == base
    assert observed.patch == update
    assert observed.resolve_file(GAMEPARAM_PATH)[0] == "patch"


def test_target_metadata_and_install_recheck(tmp_path: Path) -> None:
    base, _ = install(tmp_path)
    source(base, GAMEPARAM_PATH, b"source")
    observed = resolve_install(base)
    target = require_target(observed)
    target["source_layers"] = observed.source_layers([GAMEPARAM_PATH])
    assert validate_target_metadata(target)["serial"] == "CUSA03173"
    validate_target_install(target, observed)
    source(base, GAMEPARAM_PATH, b"changed")
    with pytest.raises(CompatibilityError, match="source changed"):
        validate_target_install(target, observed)
    target["catalog_sha256"] = "0" * 64
    with pytest.raises(CompatibilityError, match="profile revision"):
        validate_target_metadata(target)


def test_no_mods_or_unsafe_paths(tmp_path: Path) -> None:
    base, _ = install(tmp_path)
    source(tmp_path / "unexpected-name-mods", GAMEPARAM_PATH, b"mod")
    observed = resolve_install(base)
    with pytest.raises(CompatibilityError, match="absent"):
        observed.resolve_file(GAMEPARAM_PATH)
    with pytest.raises(CompatibilityError, match="may not include mods"):
        observed.resolve_file(GAMEPARAM_PATH, include_mods=True)
    with pytest.raises(CompatibilityError, match="unsafe"):
        observed.resolve_file("../secret")


def test_missing_metadata_unknown_serial_and_bad_sfo(tmp_path: Path) -> None:
    base = tmp_path / "game"
    sfo(base / "sce_sys/param.sfo", {"TITLE_ID": "CUSA03173"})
    with pytest.raises(CompatibilityError, match="APP_VER"):
        resolve_install(base)
    sfo(base / "sce_sys/param.sfo", {"TITLE_ID": "CUSA99999", "APP_VER": "01.09"})
    with pytest.raises(CompatibilityError, match="unsupported TITLE_ID"):
        resolve_install(base)
    (base / "sce_sys/param.sfo").write_bytes(b"broken")
    report = inspect_install(base)
    assert "malformed PARAM.SFO" in report["failures"][0]
    assert str(tmp_path) not in str(report)


def test_dlc_free_options_and_capability_tamper(tmp_path: Path) -> None:
    base, _ = install(tmp_path)
    observed = resolve_install(base)
    target = require_target(observed, StandaloneOptions(include_dlc_gear=False))
    assert target["capabilities"] == ["items"]
    target["capabilities"] = ["items", "expanded_coverage"]
    with pytest.raises(CompatibilityError, match="dependencies"):
        validate_target_metadata(target)
    target["capabilities"] = ["items"]
    target["unreviewed"] = True
    with pytest.raises(CompatibilityError, match="unexpected"):
        validate_target_metadata(target)


def test_profile_revision_fails_closed_on_dependency_drift(monkeypatch: pytest.MonkeyPatch) -> None:
    import tools.bb_standalone.compatibility as compatibility
    monkeypatch.setattr(compatibility, "profile_dependencies_sha256", lambda: "0" * 64)
    with pytest.raises(CompatibilityError, match="pinned revision"):
        compatibility.profile_for("CUSA03173", "01.09")


def test_source_symlink_is_rejected(tmp_path: Path) -> None:
    base, _ = install(tmp_path)
    outside = tmp_path / "outside.bin"
    outside.write_bytes(b"private")
    path = base.joinpath(*GAMEPARAM_PATH.split("/"))
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation unavailable")
    with pytest.raises(CompatibilityError, match="symbolic link"):
        resolve_install(base).resolve_file(GAMEPARAM_PATH)
