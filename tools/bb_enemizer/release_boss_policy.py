"""Standalone release restrictions, independent of experimental adapter coverage."""
from __future__ import annotations

# XL and above fixed-map body sizes, plus oversized chalice/DLC bodies. BSB is
# size L and remains eligible for the small Micolash combat room.
MICOLASH_OVERSIZED_DONORS = frozenset({
    "amygdala", "cleric-beast", "ebrietas", "darkbeast-paarl",
    "loran-darkbeast", "vicar-amelia", "watchdog-of-the-old-lords",
    "bloodletting-beast", "headless-bloodletting-beast", "undead-giant",
    "ludwig", "laurence", "the-one-reborn", "moon-presence", "rom",
    "mergos-wet-nurse",
})

# User withdrew all One Reborn donor placements after its latest BSB runtime
# failure (2026-10-07), superseding earlier BSB/Paarl smoke PASS reports.
# Reviewed one-to-one matching also leaves its native arena unchanged (20
# pairs). The good roster already omits this donor and keeps its receiving
# arena, so good matching remains 21 families/arenas.

def release_route_allowed(arena: str, donor: str) -> bool:
    return ("gehrman" not in (arena, donor)
            and not (arena == "micolash" and donor in MICOLASH_OVERSIZED_DONORS)
            and donor != "the-one-reborn")

def release_graph(graph):
    return {arena: tuple(donor for donor in donors if release_route_allowed(arena, donor))
            for arena, donors in graph.items() if arena not in {"gehrman", "the-one-reborn"}}
