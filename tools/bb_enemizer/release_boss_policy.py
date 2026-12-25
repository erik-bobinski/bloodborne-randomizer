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

def release_route_allowed(arena: str, donor: str) -> bool:
    return not (arena == "micolash" and donor in MICOLASH_OVERSIZED_DONORS)


def release_graph(graph):
    return {arena: tuple(donor for donor in donors if release_route_allowed(arena, donor))
            for arena, donors in graph.items()}
