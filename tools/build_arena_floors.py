#!/usr/bin/env python3
"""Measure where one can stand in every boss arena.

Development tool. For each arena it samples the game's own walkable-floor meshes inside the area
that arena's boss music plays in, and writes ``tools/bb_enhancements/arena_floors.json``: points two
meters apart, with their height. ``arena_ground.py`` uses them to put a moved boss's helpers on
ground the player can reach.

    python tools/build_arena_floors.py --game-root <CUSA03173> --inventory <enemy-inventory.tsv>
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.bb_enemizer.boss_activation import ACTIVATION_POLICIES
from tools.bb_enhancements.formats import Bnd4, Dcx

OUTPUT = ROOT / "tools" / "bb_enhancements" / "arena_floors.json"
STEP = 2.0
# A floor this far above or below the boss belongs to another storey.
STOREY = 12.0
REACH = 45.0                # meters around the boss worth keeping
Point = tuple[float, float, float]


def havok_floor(data: bytes) -> list[list[Point]]:
    """The polygons of a Havok 2014 navigation mesh."""
    if data[:4] != b"\x57\xe0\xe0\x57":
        raise ValueError("unsupported walkable-floor file")
    count, first = struct.unpack_from("<i", data, 20)[0], 64 + struct.unpack_from("<H", data, 62)[0]
    sections = {}
    for index in range(count):
        at = first + 64 * index
        start, *rest = struct.unpack_from("<6i", data, at + 20)
        sections[data[at:at + 19].split(b"\0")[0]] = index, start, [start + size for size in rest]
    own, start, (local, distant, classes, end, _exports) = sections[b"__data__"]
    names = sections[b"__classnames__"][1]
    leads = {}
    for at in range(local, distant - 7, 8):
        source, target = struct.unpack_from("<ii", data, at)
        if source >= 0:
            leads[source] = target
    for at in range(distant, classes - 11, 12):
        source, section, target = struct.unpack_from("<iii", data, at)
        if source >= 0 and section == own:
            leads[source] = target
    mesh = None
    for at in range(classes, end - 11, 12):
        source, _section, name = struct.unpack_from("<iii", data, at)
        if source >= 0 and data.startswith(b"hkaiNavMesh\0", names + name):
            mesh = source
    if mesh is None:
        return []

    def array(offset: int) -> tuple[int, int]:
        return start + leads.get(offset, 0), struct.unpack_from("<i", data, start + offset + 8)[0]
    faces, face_count = array(mesh + 16)
    edges, _edge_count = array(mesh + 32)
    corners, _corner_count = array(mesh + 48)
    polygons = []
    for index in range(face_count):
        edge, _user, size = struct.unpack_from("<iih", data, faces + 16 * index)
        polygons.append([struct.unpack_from("<3f", data, corners + 16 * struct.unpack_from(
            "<i", data, edges + 20 * (edge + side))[0]) for side in range(size)])
    return polygons


def _text(data: bytes, offset: int) -> str:
    end = offset
    while data[end:end + 2] != b"\0\0":
        end += 2
    return data[offset:end].decode("utf-16le")


def map_sections(data: bytes) -> dict[str, list[int]]:
    sections, at = {}, struct.unpack_from("<i", data, 8)[0]
    while at:
        _version, count, name = struct.unpack_from("<iiq", data, at)
        *offsets, following = struct.unpack_from(f"<{count}q", data, at + 16)
        sections[_text(data, name)], at = offsets, following
    return sections


def area(data: bytes, entity: int):
    """A test for being inside one box, cylinder or sphere of a map."""
    for offset in map_sections(data)["POINT_PARAM_ST"]:
        shape = struct.unpack_from("<i", data, offset + 16)[0]
        x, y, z, _rx, turn, _rz = struct.unpack_from("<6f", data, offset + 20)
        links = struct.unpack_from("<4q", data, offset + 48)
        if not links[3] or struct.unpack_from("<i", data, offset + links[3])[0] != entity:
            continue
        size = struct.unpack_from("<3f", data, offset + links[2])
        sine, cosine = math.sin(math.radians(turn)), math.cos(math.radians(turn))

        def inside(px: float, pz: float) -> bool:
            dx, dz = px - x, pz - z
            if shape == 5:          # width, depth, height
                return (abs(dx * cosine - dz * sine) <= size[0] / 2
                        and abs(dx * sine + dz * cosine) <= size[1] / 2)
            return math.hypot(dx, dz) <= size[0]
        return inside, (shape, (x, y, z), size, turn)
    raise ValueError(f"no area {entity}")


def map_offset(data: bytes) -> Point:
    """Where the whole map sits; its walkable floors are stored without it."""
    for offset in map_sections(data)["EVENT_PARAM_ST"]:
        if struct.unpack_from("<i", data, offset + 12)[0] == 9:
            x, y, z, turn = struct.unpack_from(
                "<4f", data, offset + struct.unpack_from("<q", data, offset + 32)[0])
            if turn:
                raise ValueError("turned maps are not supported")
            return x, y, z
    return 0.0, 0.0, 0.0


def heights(polygon: list[Point], x: float, z: float) -> float | None:
    """The height of ``polygon`` at (x, z), or None outside it."""
    a = polygon[0]
    for b, c in zip(polygon[1:], polygon[2:]):
        size = (b[2] - c[2]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[2] - c[2])
        if abs(size) < 1e-6:
            continue
        u = ((b[2] - c[2]) * (x - c[0]) + (c[0] - b[0]) * (z - c[2])) / size
        v = ((c[2] - a[2]) * (x - c[0]) + (a[0] - c[0]) * (z - c[2])) / size
        if u >= -1e-6 and v >= -1e-6 and u + v <= 1 + 1e-6:
            return u * a[1] + v * b[1] + (1 - u - v) * c[1]
    return None


def placements(data: bytes) -> dict[int, tuple[Point, float]]:
    """Walkable-floor file number -> where the map puts it, and how far it turns it."""
    if data[:4] != b"NVMA":
        raise ValueError("unsupported floor placement file")
    _index, _version, size, count = struct.unpack_from("<4i", data, 16)
    places = {}
    for index in range(count):
        offset = 32 + size // count * index
        x, y, z, _one, pitch, turn, roll = struct.unpack_from("<7f", data, offset)
        if max(abs(pitch), abs(roll)) > 1e-3:
            raise ValueError("tilted floors are not supported")
        places[struct.unpack_from("<i", data, offset + 52)[0]] = (x, y, z), turn
    return places


def placed(point: Point, move: Point, turn: float, base: Point) -> Point:
    x, y, z = point
    sine, cosine = math.sin(turn), math.cos(turn)
    return (x * cosine + z * sine + move[0] + base[0], y + move[1] + base[1],
            z * cosine - x * sine + move[2] + base[2])


def measure(game: Path, map_name: str, entity: int, boss: Point) -> tuple[list[Point], tuple]:
    data = Dcx.read((game / f"map/MapStudio/{map_name}.msb.dcx").read_bytes()).data
    inside, shape = area(data, entity)
    archive = Bnd4(Dcx.read((game / f"map/{map_name}/{map_name}.nvmhktbnd.dcx").read_bytes()).data)
    base = map_offset(data)
    places = placements(Dcx.read((game / f"map/{map_name}/{map_name}.nva.dcx").read_bytes()).data)
    found: dict[tuple[int, int], float] = {}
    for entry in archive.entries:
        place = places.get(int(entry.name.split(".")[0].rsplit("_", 1)[1]))
        if place is None:
            continue
        for polygon in havok_floor(bytes(entry.data)):
            polygon = [placed(point, *place, base) for point in polygon]
            low_x, high_x = min(p[0] for p in polygon), max(p[0] for p in polygon)
            low_z, high_z = min(p[2] for p in polygon), max(p[2] for p in polygon)
            if (high_x < boss[0] - 90 or low_x > boss[0] + 90
                    or high_z < boss[2] - 90 or low_z > boss[2] + 90):
                continue
            for column in range(math.ceil(low_x / STEP), math.floor(high_x / STEP) + 1):
                for row in range(math.ceil(low_z / STEP), math.floor(high_z / STEP) + 1):
                    x, z = column * STEP, row * STEP
                    height = heights(polygon, x, z)
                    if height is None or abs(height - boss[1]) > STOREY or not inside(x, z):
                        continue
                    known = found.get((column, row))
                    if known is None or abs(height - boss[1]) < abs(known - boss[1]):
                        found[column, row] = height
    # Keep the ground that joins up with the spot nearest the boss.
    start = min(found, key=lambda cell: math.dist(
        (cell[0] * STEP, found[cell], cell[1] * STEP), boss))
    reached, queue = {start}, [start]
    while queue:
        column, row = queue.pop()
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                other = column + dx, row + dz
                if (other in found and other not in reached
                        and abs(found[other] - found[column, row]) <= STEP):
                    reached.add(other)
                    queue.append(other)
    return [(column * STEP, round(found[column, row], 2), row * STEP)
            for column, row in sorted(reached)], shape


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game-root", type=Path, required=True)
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    places = {}
    with args.inventory.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            places.setdefault(int(row["part_entity_id"]),
                              (float(row["x"]), float(row["y"]), float(row["z"])))
    floors = {}
    for arena, policy in sorted(ACTIVATION_POLICIES.items()):
        entity = int(re.search(r"InArea\(10000, (\d+)\)", policy.predicate)[1])
        boss = places[policy.actor]
        points, (shape, center, size, _turn) = measure(
            args.game_root / "dvdroot_ps4", policy.event_file.split(".")[0], entity, boss)
        points = [p for p in points if math.hypot(p[0] - boss[0], p[2] - boss[2]) <= REACH]
        floors[arena] = {"map": policy.event_file[:9], "boss": boss, "area": entity,
                         "floor": points}
        nearest = min(points, key=lambda p: math.hypot(p[0] - boss[0], p[2] - boss[2]))
        reach = max(math.hypot(p[0] - boss[0], p[2] - boss[2]) for p in points)
        print(f"{arena:20} points {len(points):4} height {min(p[1] for p in points):.1f}.."
              f"{max(p[1] for p in points):.1f} boss {boss[1]:.1f} above floor "
              f"{boss[1] - nearest[1]:+.2f} ({math.hypot(nearest[0] - boss[0], nearest[2] - boss[2]):.1f} m) "
              f"reach {reach:.0f} m shape {shape} {[round(s) for s in size]}")
    args.output.write_text(json.dumps(
        {"format": "bb-arena-floors-v1", "step": STEP, "arenas": floors},
        separators=(",", ":")) + "\n", encoding="utf-8", newline="\n")
    print(args.output.stat().st_size, "bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
