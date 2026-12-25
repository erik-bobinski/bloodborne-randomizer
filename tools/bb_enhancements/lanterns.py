"""Make the frenzy near a Winter Lantern belong to the Lantern.

A Lantern's own attacks cause frenzy, but being near one does so through an invisible helper
(c2561). An event script in the Lantern's home map moves the helper onto its head every
second, and once the helper notices the player it fires homing, line-of-sight shots. After a
shuffle, Lanterns elsewhere have no helper, while the helpers left behind follow whatever took
the Lantern's place, such as a rat that causes frenzy.

The Lantern can fire such shots itself: the game ships an animation (10003029, for the
Brain of Mensis scene) in which it does, from the same point on its head. This pass adds the
helper's shot to the Lantern's ordinary animations and gives the helpers a harmless one. One
hit adds frenzy for nine seconds and hits don't add up, so the speed matches the original.
"""
from __future__ import annotations

import struct

from .formats import Bnd4, Dcx, Entry, param_rows

ANIMATIONS = "dvdroot_ps4/chr/c2560.anibnd.dcx"
FISHING_HAMLET_EVENTS = "dvdroot_ps4/event/m36_00_00_00.emevd.dcx"
HEAD_POINT = 100
# BehaviorParam rows as (row, variation, attack number, shot).
LANTERN_ATTACK = (225600695, 25600, 695, 256695)    # points at a shot that does not exist
HELPER_ATTACK = (225610100, 25610, 100, 256100)     # the frenzy shot
HARMLESS_SHOT = 1160                                # no damage, effect or follow-up
FIRE_SHOT = 2                                       # animation event type
SHOT_INTERVAL, SHOT_LENGTH = 0.2, 1 / 30             # the helper's own rhythm
# Standing, walking, turning and attacking. Hit reactions and deaths are left alone.
LIVING = (0, 10, 200, 201, 202, 203, 500, 602, 603, 604, 605, *range(3000, 3011))


def patch_attacks(gameparam: bytes, frenzy: bool) -> bytes:
    archive = Dcx.read(gameparam)
    data, binder = bytearray(archive.data), Bnd4(archive.data)
    rows = param_rows(binder, bytes(data), "BehaviorParam.param", 32)
    shots = param_rows(binder, bytes(data), "Bullet.param", 160)
    if HARMLESS_SHOT not in shots or HELPER_ATTACK[3] not in shots or LANTERN_ATTACK[3] in shots:
        raise ValueError("Winter Lantern shots differ from the supported game version")
    for (row, variation, number, shot), new in (
            (LANTERN_ATTACK, HELPER_ATTACK[3] if frenzy else LANTERN_ATTACK[3]),
            (HELPER_ATTACK, HARMLESS_SHOT)):
        offset = rows.get(row)
        if offset is None or struct.unpack_from("<iixBxxi", data, offset) != (
                variation, number, 1, shot):
            raise ValueError("Winter Lantern attacks differ from the supported game version")
        struct.pack_into("<i", data, offset + 12, new)
    return archive.pack(bytes(data))


def add_shots(tae: bytes) -> bytes:
    """Add the head shot to every living animation of the Lantern's event file."""
    if tae[:4] != b"TAE " or struct.unpack_from("<i", tae, 12)[0] != len(tae):
        raise ValueError("unsupported animation event file")
    out = bytearray(tae)
    count, table = struct.unpack_from("<iq", tae, 0x54)
    records = dict(struct.unpack_from("<qq", tae, table + 16 * index) for index in range(count))
    if not set(LIVING) <= set(records):
        raise ValueError("Winter Lantern animations differ from the supported game version")

    def append(block: bytes) -> int:
        out.extend(bytes(-len(out) % 16))
        out.extend(block)
        return len(out) - len(block)
    for animation in LIVING:
        record = records[animation]
        events, groups, times, _file = struct.unpack_from("<4q", tae, record)
        event_count, group_count, time_count, _pad = struct.unpack_from("<4i", tae, record + 32)
        length = max(struct.unpack_from(f"<{time_count}f", tae, times))
        starts = [index * SHOT_INTERVAL for index in range(int((length - SHOT_LENGTH) / SHOT_INTERVAL) + 1)]
        clock = append(tae[times:times + 4 * time_count] + b"".join(
            struct.pack("<ff", start, start + SHOT_LENGTH) for start in starts))
        shots = []
        for index in range(len(starts)):
            data = append(bytes(32))
            struct.pack_into("<qqiiii", out, data, FIRE_SHOT, data + 16, HEAD_POINT, 0,
                             LANTERN_ATTACK[2], 0)
            when = clock + 4 * time_count + 8 * index
            shots.append(struct.pack("<qqq", when, when + 4, data))
        moved = append(tae[events:events + 24 * event_count] + b"".join(shots))
        # Groups name events by their place in the table, which has just moved.
        for index in range(group_count):
            size, values = struct.unpack_from("<qq", tae, groups + 32 * index)
            for position in range(size):
                old = struct.unpack_from("<i", tae, values + 4 * position)[0]
                struct.pack_into("<i", out, values + 4 * position, old - events + moved)
        kind = append(struct.pack("<4i", FIRE_SHOT, 0, 0, 0))
        members = append(struct.pack(f"<{len(shots)}i", *(
            moved + 24 * (event_count + index) for index in range(len(shots)))))
        grouped = append(tae[groups:groups + 32 * group_count]
                         + struct.pack("<4q", len(shots), members, kind, 0))
        struct.pack_into("<3q", out, record, moved, grouped, clock)
        struct.pack_into("<3i", out, record + 32, event_count + len(shots), group_count + 1,
                         time_count + 2 * len(starts))
    out.extend(bytes(-len(out) % 16))
    struct.pack_into("<i", out, 12, len(out))
    return bytes(out)


def patch_animations(raw: bytes) -> bytes:
    archive = Dcx.read(raw)
    binder = Bnd4(archive.data)
    events = [index for index, entry in enumerate(binder.entries) if entry.name == "c2560.tae"]
    if len(events) != 1:
        raise ValueError("the Winter Lantern has no animation event file")
    entry = binder.entries[events[0]]
    binder.entries[events[0]] = Entry(entry.flags, entry.id, entry.path,
                                      memoryview(add_shots(bytes(entry.data))))
    return archive.pack(binder.pack(), 6)


def release_fishing_hamlet_lanterns(raw: bytes) -> bytes:
    """Stop the script that turns two placements back into Winter Lanterns.

    Event 13605540 gives them a Lantern's parameters mid-game, which would break whatever
    replaced them. The two starts that name them become a harmless repeat of what event
    13605600 already does; the same event's other starts belong to other enemies.
    """
    archive = Dcx.read(raw)
    data = bytearray(archive.data)
    if data[:4] != b"EVD\0":
        raise ValueError("unsupported event script")
    header = struct.unpack_from("<18q", data, 16)
    instructions, start, arguments = header[2], header[3], header[13]
    changed = 0
    for index in range(instructions):
        record = start + 32 * index
        bank, ident, size, offset = struct.unpack_from("<iiqi", data, record)
        if (bank, ident) == (2000, 0) and size >= 12 and struct.unpack_from(
                "<ii", data, arguments + offset + 4) in ((13605540, 3600500), (13605540, 3600501)):
            struct.pack_into("<iiq", data, record, 2004, 10, 8)         # SetCharacterGravity
            struct.pack_into("<ii", data, arguments + offset, 3600510 + changed, 0)
            changed += 1
    if changed != 2:
        raise ValueError("Fishing Hamlet's Winter Lantern script differs from the supported version")
    return archive.pack(bytes(data))
