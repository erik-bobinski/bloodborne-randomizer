"""Put the helpers a moved boss brings along on ground the player can reach.

The boss builder copies a boss's helpers, and the points they appear at, to the same distance and
height from the boss as in its own arena. Arenas differ, though. The Living Failures' arena is a
mound, so on a flat floor the three other bodies end up buried and never join in; Rom teleports 43
meters away, which is off the Cleric Beast's bridge. This pass moves each of them to the nearest
spot of the new arena's own floor, as measured by ``tools/build_arena_floors.py``.

A moved fight also waits until the player is inside the area the arena's music plays in. In two
arenas that area starts slightly above the lowest floor, where the fight would never begin, so it
is lowered.
"""
from __future__ import annotations

import json
import math
import struct
from collections import defaultdict
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .formats import Dcx

FLOORS_FILE = Path(__file__).with_name("arena_floors.json")
MAP_ROOT = "dvdroot_ps4/map/MapStudio"
PARTS, POINTS = "PARTS_PARAM_ST", "POINT_PARAM_ST"
PART_PLACE, POINT_PLACE = 0x28, 0x14
# Further above or below than this, a helper waits out of sight on purpose.
OFFSTAGE = 13.0
SAME = 0.5              # part of the boss itself
CLOSE = 1.5             # floor this near sideways counts as being underneath
MARGIN = 0.5            # how far an arena's area should reach below its floor
LIFT = 0.1              # stand just above the floor, as the game's own bosses do
APART = 2.0             # helpers that had to move keep this distance from each other
# Areas a script watches, not spots something appears at.
WATCHED = ("bounds", "home", "magic", "wake")
Point = tuple[float, float, float]


def _text(data: bytes, offset: int) -> str:
    end = offset
    while data[end:end + 2] != b"\0\0":
        end += 2
    return data[offset:end].decode("utf-16le")


def _entries(data: bytes, section: str) -> list[int]:
    if data[:4] != b"MSB ":
        raise ValueError("unsupported map file")
    at = struct.unpack_from("<i", data, 8)[0]
    while at:
        _version, count, name = struct.unpack_from("<iiq", data, at)
        *entries, at = struct.unpack_from(f"<{count}q", data, at + 16)
        if _text(data, name) == section:
            return entries
    raise ValueError(f"map file has no {section}")


def named_places(data: bytes) -> dict[str, dict[str, int]]:
    """Section -> name -> file offset of the entry's position."""
    return {section: {
        _text(data, entry + struct.unpack_from("<q", data, entry + label)[0]): entry + place
        for entry in _entries(data, section)}
        for section, label, place in ((PARTS, 8, PART_PLACE), (POINTS, 0, POINT_PLACE))}


def areas(data: bytes) -> dict[int, int]:
    """Entity ID -> file offset of the area's position."""
    found = {}
    for entry in _entries(data, POINTS):
        link = struct.unpack_from("<q", data, entry + 0x48)[0]
        if link:
            found[struct.unpack_from("<i", data, entry + link)[0]] = entry + POINT_PLACE
    return found


def _sideways(a: Point, b: Point) -> float:
    return math.hypot(a[0] - b[0], a[2] - b[2])


def ground(spot: Point, boss: Point, floor: list[Point], taken: list[Point]) -> Point | None:
    """Where ``spot`` belongs on ``floor``, or None if it should stay as it is."""
    if abs(spot[1] - boss[1]) > OFFSTAGE or math.dist(spot, boss) < SAME:
        return None
    nearest = min(floor, key=lambda point: _sideways(point, spot))
    if _sideways(nearest, spot) <= CLOSE:
        height = nearest[1] + LIFT
        if abs(height - spot[1]) <= LIFT:
            return None
        return spot[0], height, spot[2]
    free = [point for point in floor if all(_sideways(point, other) >= APART for other in taken)]
    point = min(free or floor, key=lambda point: _sideways(point, spot))
    taken.append(point)
    return point[0], point[1] + LIFT, point[2]


def load_floors(path: Path = FLOORS_FILE) -> dict[str, dict[str, Any]]:
    document = json.loads(path.read_text(encoding="utf-8"))
    if document.get("format") != "bb-arena-floors-v1":
        raise ValueError("unsupported arena floor data")
    return document["arenas"]


def apply_arena_ground(stage: Path, plan: Mapping[str, Any]) -> dict[str, int]:
    """Move the plan's added helpers in the built maps; returns arena -> how many moved."""
    arenas = load_floors()
    moved: dict[str, int] = defaultdict(int)
    for path in sorted((stage / MAP_ROOT).glob("*.msb.dcx")):
        here = {key: value for key, value in arenas.items() if value["map"] == path.name[:9]}
        archive = Dcx.read(path.read_bytes())
        data, places = bytearray(archive.data), areas(archive.data)
        for arena, value in here.items():
            offset = places[value["area"]] + 4
            wanted = min(point[1] for point in value["floor"]) - MARGIN
            if struct.unpack_from("<f", data, offset)[0] > wanted + MARGIN:
                struct.pack_into("<f", data, offset, wanted)
                moved[arena] += 1
        if bytes(data) != archive.data:
            path.write_bytes(archive.pack(bytes(data)))
    added: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
    for field, section, key in (("boss_actor_additions", PARTS, "destination_part"),
                                ("boss_region_additions", POINTS, "destination_region")):
        for row in plan.get(field, []):
            name = row[key]
            if section == POINTS and name.split("_r0")[0].endswith(WATCHED):
                continue
            map_name = row["destination_map"].split(".")[0]
            added[map_name].append((row["destination_anchor_part"], section, name))
    for map_name, rows in sorted(added.items()):
        path = stage / MAP_ROOT / f"{map_name}.msb.dcx"
        archive = Dcx.read(path.read_bytes())
        data = bytearray(archive.data)
        places = named_places(archive.data)
        taken: dict[str, list[Point]] = defaultdict(list)
        for anchor, section, name in rows:
            boss = struct.unpack_from("<3f", data, places[PARTS][anchor])
            arena = next((key for key, value in arenas.items()
                          if value["map"] == map_name[:9]
                          and math.dist(value["boss"], boss) < 3), None)
            if arena is None:
                raise ValueError(f"{map_name}: no arena floor for {anchor}")
            offset = places[section][name]
            spot = ground(struct.unpack_from("<3f", data, offset), boss,
                          arenas[arena]["floor"], taken[arena])
            if spot is not None:
                struct.pack_into("<3f", data, offset, *spot)
                moved[arena] += 1
        if bytes(data) != archive.data:
            path.write_bytes(archive.pack(bytes(data)))
    return dict(sorted(moved.items()))
