"""Give moved enemies the visual effects their new area does not load.

The game loads three shared effect banks everywhere and one bank per area (plus
one per sub-area in Cathedral Ward, Central Yharnam and Upper Cathedral Ward).
An enemy's projectile or animation effect usually exists only in its home
area's bank, so a moved enemy fires real but invisible projectiles.

For every ordinary swap this pass finds the effects the new enemy uses
(BehaviorParam -> Bullet chains, and effect ids in its animation events), takes
those its destination does not load, follows each effect's own references to
textures, models and child effects, and adds copies to the destination's bank.
Existing entries are never replaced or removed.
"""
from __future__ import annotations

import collections
import re
import struct
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from .formats import Bnd4, Dcx, Entry, param_rows

SFX_ROOT = "dvdroot_ps4/sfx"
SHARED = ("commoneffects", "dlceffects", "patcheffects")
BANK_NAME = re.compile(r"frpg_sfxbnd_(\w+)\.ffxbnd\.dcx\Z", re.IGNORECASE)
AREA_BANK = re.compile(r"m\d{2}(?:_\d{2})?\Z")
EFFECT = re.compile(r"f(\d+)\.fxr\Z")
RESOURCE = re.compile(r"s(\d+)(?:_[a-z])?\.(?:tpf|flver|anibnd)\Z")
# Smaller numbers in animation data are mostly animation ids and frame counts.
MIN_ANIMATION_EFFECT = 100_000
MIN_CHILD_EFFECT = 100_000
MIN_RESOURCE = 10
# Animation effects added to one area. Builds have needed at most 23 MB; with this limit a bank still
# fits the 96 MiB the game can unpack a file into (see PATCH in bb_standalone_app/library.py).
# Projectiles are always added.
ANIMATION_LIMIT = 40_000_000
WORKERS = 4


def effect_values(data: bytes) -> set[int]:
    """Every 32-bit value of an effect that is not a relocated pointer or a function slot."""
    if data[:4] != b"FXR\0":
        raise ValueError("expected an FXR effect")
    table, pointers, functions = struct.unpack_from("<iii", data, 16)
    slots = pointers + functions
    if table + 8 * slots != len(data):
        raise ValueError("unsupported FXR layout")
    skip = set(struct.unpack_from(f"<{slots}q", data, table))
    values, offset = set(), 48
    while offset + 4 <= table:
        if offset in skip:
            offset += 8
            continue
        values.add(struct.unpack_from("<i", data, offset)[0])
        offset += 4
    return values


class Bank:
    def __init__(self, raw: bytes) -> None:
        self.dcx = Dcx.read(raw)
        self.binder = Bnd4(self.dcx.data)
        self.effects: dict[int, Entry] = {}
        self.resources: dict[int, list[Entry]] = collections.defaultdict(list)
        self.names = {entry.name for entry in self.binder.entries}
        for entry in self.binder.entries:
            if match := EFFECT.match(entry.name):
                self.effects[int(match[1])] = entry
            elif match := RESOURCE.match(entry.name):
                self.resources[int(match[1])].append(entry)

    @property
    def size(self) -> int:
        return len(self.dcx.data)

    def add(self, entries: Iterable[Entry]) -> None:
        """Append copies, numbered after the bank's own entries of the same kind."""
        following: dict[int, int] = {}
        for entry in self.binder.entries:
            kind = entry.id // 100_000
            following[kind] = max(following.get(kind, 0), entry.id + 1)
        for entry in entries:
            if entry.name in self.names:
                raise ValueError(f"effect bank already contains {entry.name}")
            kind = entry.id // 100_000
            ident = following.get(kind, kind * 100_000)
            if ident // 100_000 != kind:
                raise ValueError("effect bank has no free entry ids")
            following[kind] = ident + 1
            self.names.add(entry.name)
            self.binder.entries.append(Entry(entry.flags, ident, entry.path, entry.data))


def load_banks(files: Mapping[str, Path]) -> dict[str, Bank]:
    names = {}
    for name, path in files.items():
        match = BANK_NAME.match(name)
        if match:
            names[match[1].lower()] = path
    missing = [name for name in SHARED[:1] if name not in names]
    if missing or not any(AREA_BANK.match(name) for name in names):
        raise ValueError("the game's effect banks (sfx folder) are incomplete")
    with ThreadPoolExecutor(WORKERS) as pool:
        return dict(zip(names, pool.map(lambda path: Bank(path.read_bytes()), names.values())))


class EnemyEffects:
    """Which effects an enemy archetype can show."""

    def __init__(self, gameparam: bytes, characters: Mapping[str, Path], known: set[int]) -> None:
        self.data = data = Dcx.read(gameparam).data
        binder = Bnd4(data)
        self.npcs = param_rows(binder, data, "NpcParam.param", 388)
        self.bullets = param_rows(binder, data, "Bullet.param", 160)
        self.behaviors: dict[int, list[int]] = collections.defaultdict(list)
        for offset in param_rows(binder, data, "BehaviorParam.param", 32).values():
            variation = struct.unpack_from("<i", data, offset)[0]
            if data[offset + 9] == 1:  # refType: bullet
                self.behaviors[variation].append(struct.unpack_from("<i", data, offset + 12)[0])
        self.characters = {name.lower(): path for name, path in characters.items()}
        self.known = known
        self._animation: dict[str, frozenset[int]] = {}

    def projectiles(self, npc: int) -> set[int]:
        found: set[int] = set()
        if npc not in self.npcs:
            raise ValueError(f"enemy plan names an unknown NpcParam {npc}")
        variation = struct.unpack_from("<i", self.data, self.npcs[npc])[0]
        for bullet in self.behaviors.get(variation, ()):
            seen: set[int] = set()
            while bullet in self.bullets and bullet not in seen:
                seen.add(bullet)
                offset = self.bullets[bullet]
                found.update(struct.unpack_from("<iii", self.data, offset + 4))
                bullet = struct.unpack_from("<i", self.data, offset + 104)[0]
        return found & self.known

    def _read_animation(self, model: str) -> frozenset[int]:
        path = self.characters.get(f"{model}.anibnd.dcx")
        if path is None:
            return frozenset()
        found: set[int] = set()
        for entry in Bnd4(Dcx.read(path.read_bytes()).data).entries:
            if entry.name.endswith(".tae"):
                values = struct.unpack_from(f"<{len(entry.data) // 4}i", entry.data)
                found.update(value for value in values
                             if value >= MIN_ANIMATION_EFFECT and value in self.known)
        return frozenset(found)

    def prepare(self, models: Iterable[str]) -> None:
        wanted = sorted(set(models) - set(self._animation))
        with ThreadPoolExecutor(WORKERS) as pool:
            self._animation.update(zip(wanted, pool.map(self._read_animation, wanted)))

    def animation(self, model: str) -> frozenset[int]:
        return self._animation[model]


def _loaded(banks: Mapping[str, Bank], area: str) -> list[str]:
    """The banks the game has loaded in a map such as ``m24_01``."""
    names = [name for name in (*SHARED, area[:3]) if name in banks]
    if area in banks and banks[area].binder.entries:
        names.append(area)
    return names


def _closure(banks: Mapping[str, Bank], source: str, effect: int, have: list[str],
             taken: Mapping[str, Entry]) -> dict[str, Entry]:
    """An effect and everything it references that the destination lacks."""
    added: dict[str, Entry] = {}
    home, pending = banks[source], [effect]
    while pending:
        current = pending.pop()
        entry = home.effects.get(current)
        if (entry is None or entry.name in added or entry.name in taken
                or any(current in banks[name].effects for name in have)):
            continue
        added[entry.name] = entry
        for value in effect_values(bytes(entry.data)):
            if value >= MIN_CHILD_EFFECT and value in home.effects:
                pending.append(value)
            if value >= MIN_RESOURCE and value in home.resources:
                for resource in home.resources[value]:
                    if resource.name not in taken and not any(
                            resource.name in banks[name].names for name in have):
                        added[resource.name] = resource
    return added


def apply_effects(
    *, plan: Mapping[str, Any], gameparam: bytes, sfx: Mapping[str, Path],
    characters: Mapping[str, Path], stage: Path,
    log: Callable[[str], None] = lambda _line: None,
) -> dict[str, Any]:
    """Write the enlarged area banks into ``stage`` and describe them."""
    # A boss build has already written some banks; extend those, not the originals.
    files = dict(sfx)
    for path in sorted((stage / SFX_ROOT).glob("*.ffxbnd.dcx")):
        files[path.name] = path
    originals = load_banks(sfx)
    banks = dict(originals)
    for name, path in files.items():
        if sfx.get(name) != path:
            banks[BANK_NAME.match(name)[1].lower()] = Bank(path.read_bytes())
    known = {effect for bank in originals.values() for effect in bank.effects}
    enemies = EnemyEffects(gameparam, characters, known)

    placements: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for swap in plan["swaps"]:
        target = swap["target"]
        for key in swap["destination_keys"]:
            placements[key.split(":", 1)[0][:6]][
                (target["model_name"], int(target["npc_param_id"]))] += 1
    enemies.prepare(model for area in placements.values() for model, _npc in area)

    additions: dict[str, dict[str, Entry]] = collections.defaultdict(dict)
    report, skipped = [], 0
    for area in sorted(placements):
        have = _loaded(banks, area)
        target_bank = have[-1]
        if not AREA_BANK.match(target_bank):
            raise ValueError(f"no effect bank serves map {area}")
        wanted: dict[int, list] = {}
        for (model, npc), count in sorted(placements[area].items()):
            projectiles = enemies.projectiles(npc)
            everything = projectiles | enemies.animation(model)
            missing = {effect for effect in everything
                       if not any(effect in banks[name].effects for name in have)}
            if not missing:
                continue
            # The enemy's home bank is the one holding most of what it uses.
            home = max(sorted(originals), key=lambda name: len(
                everything & originals[name].effects.keys()))
            for effect in missing:
                source = home if effect in originals[home].effects else max(
                    sorted(name for name in originals if effect in originals[name].effects),
                    key=lambda name: len(missing & originals[name].effects.keys()))
                row = wanted.setdefault(effect, [False, 0, source])
                row[0] = row[0] or effect in projectiles
                row[1] += count
        taken = additions[target_bank]
        animation_bytes = 0
        order = sorted(wanted.items(), key=lambda item: (not item[1][0], -item[1][1], item[0]))
        copied = collections.Counter()
        for effect, (projectile, _count, source) in order:
            found = _closure(originals, source, effect, have, taken)
            size = sum(len(entry.data) for entry in found.values())
            if not projectile:
                if animation_bytes + size > ANIMATION_LIMIT:
                    skipped += 1
                    continue
                animation_bytes += size
            taken.update(found)
            copied["projectile" if projectile else "animation"] += 1
        report.append({"map": area, "bank": target_bank,
                       "projectile_effects": copied["projectile"],
                       "animation_effects": copied["animation"]})

    def write(name: str) -> dict[str, Any]:
        entries = additions[name]
        bank = banks[name]
        before = bank.size
        # Shared banks may gain an entry in one area and an area bank in another.
        bank.add(entry for entry in sorted(entries.values(), key=lambda e: (e.id // 100_000, e.name))
                 if entry.name not in bank.names)
        data = bank.binder.pack()
        relative = f"{SFX_ROOT}/frpg_sfxbnd_{name}.ffxbnd.dcx"
        path = stage / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(bank.dcx.pack(data, 6))
        return {"path": relative, "entries_added": len(entries),
                "bytes_before": before, "bytes_after": len(data)}

    changed = sorted(name for name, entries in additions.items() if entries)
    with ThreadPoolExecutor(WORKERS) as pool:
        written = list(pool.map(write, changed))
    log(f"Added enemy effects to {len(written)} areas"
        + (f"; {skipped} minor animation effects did not fit" if skipped else ""))
    return {"maps": report, "banks": written, "animation_effects_left_out": skipped}
