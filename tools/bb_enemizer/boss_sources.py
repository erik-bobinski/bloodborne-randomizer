"""Shared installed-source requirements for every native boss frontend."""
from pathlib import Path
from typing import Callable

from .chalice_source_profiles import source_map_candidates

CHALICE_DONOR_SERIALS = frozenset({'CUSA03173', 'CUSA00900'})


def chalice_requirements() -> tuple[list[str], list[str]]:
    """Shared combat events and canonical donor maps for native boss builds.

    Native routes consume the shared m29 handlers, not each dungeon's
    constructor. Regional donor-map alternatives are resolved separately.
    """
    from tools.bb_enemizer.chalice_recipes import chalice_recipes, source_manifest

    donors = sorted({donor for _arena, donor in chalice_recipes()})
    events = ["m29.emevd.dcx"]
    maps = sorted({f"{name[:-2]}00/{name}.msb.dcx"
                   for name in (source_manifest(donor)["source_map"] for donor in donors)})
    return events, maps


def resolve_chalice_maps(find_file: Callable[[str], Path | None]) -> tuple[dict[str, Path], list[str]]:
    """Resolve canonical sources first, retaining each actual installed path.

    ``find_file`` accepts a path relative to MapStudio and returns the effective
    original file, or None. Missing results name the canonical requirement.
    Actor provenance is independently verified by the native boss engine.
    """
    sources, missing = {}, []
    for relative in chalice_requirements()[1]:
        for candidate in source_map_candidates(relative):
            found = find_file(candidate)
            if found is not None:
                sources[candidate] = found
                break
        else:
            missing.append(relative)
    return sources, missing
