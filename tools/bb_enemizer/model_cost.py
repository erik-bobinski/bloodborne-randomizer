"""Nonrestrictive census of model references and local archive bytes.

Archive sizes describe files on disk, never GPU allocations or a load limit.
No game data, model-size table, or implementation from bbhost is used here.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from .inventory import load_slots
from .model import Slot, canonical_map

DEFAULT_INVENTORY = "research/enemizer/standalone_enemy_inventory.tsv"
ARCHIVES = {"character": "chrbnd", "animation": "anibnd"}


def archive_records(models: set[str], roots: list[Path], asset_map: dict) -> dict:
    """Resolve exact filenames with ordered overlay precedence.

    Shared archives require an explicit, caller-sourced alias. A filename that
    resembles another model is not evidence that the game shares that asset.
    """
    result = {}
    for model in sorted(models):
        records = {}
        for kind, suffix in ARCHIVES.items():
            filename = asset_map.get(model, {}).get(kind, f"{model}.{suffix}.dcx")
            if not re.fullmatch(rf"c\d{{4}}\.{suffix}\.dcx", filename):
                records[kind] = {"file": filename, "status": "unknown", "bytes": None,
                                 "reason": "not a character archive filename"}
                continue
            found = next((root / filename for root in roots if (root / filename).is_file()), None)
            records[kind] = {
                "file": filename, "alias": filename != f"{model}.{suffix}.dcx",
                "status": "available" if found else ("missing" if roots else "unknown"),
                "path": str(found.resolve()) if found else None,
                "bytes": found.stat().st_size if found else None,
            }
        result[model] = records
    return result


def _totals(models: set[str], archives: dict) -> dict:
    files = {}
    unresolved = []
    for model in sorted(models):
        for kind, record in archives[model].items():
            if record["status"] == "available":
                # Shared archive aliases and repeated models count once.
                files[record["path"]] = record["bytes"]
            else:
                unresolved.append({"model": model, "kind": kind, "status": record["status"]})
    known = sum(files.values())
    return {"distinct_files": len(files), "known_bytes": known,
            "complete_bytes": None if unresolved else known, "unresolved": unresolved}


def model_cost_report(slots: list[Slot], plan: dict[str, Any], *,
                      roots: list[Path] | None = None, asset_map: dict | None = None) -> dict:
    """Account for every physical inventory slot, including untouched Parts.

    Map states are separate rows; each area is their set union, not a claim that
    those states or all their Parts are resident at the same time. This census
    does not inspect unused MSB Model entries or assets loaded outside Parts.
    """
    if not slots:
        raise ValueError("model-cost audit requires a nonempty inventory")
    for root in roots or []:
        if not root.is_dir():
            raise ValueError(f"archive root is not a directory: {root}")
    by_key = {slot.key: slot for slot in slots}
    if len(by_key) != len(slots):
        raise ValueError("inventory has duplicate physical slot keys")
    targets = {}
    for swap in plan["swaps"]:
        for key in swap["destination_keys"]:
            if key not in by_key:
                raise ValueError(f"plan destination absent from inventory: {key}")
            if key in targets:
                raise ValueError(f"duplicate plan destination: {key}")
            source = swap.get("destination_sources", {}).get(key)
            if source and source["model_name"] != by_key[key].archetype.model_name:
                raise ValueError(f"plan/inventory source model mismatch: {key}")
            targets[key] = swap["target"]["model_name"]
    maps = defaultdict(lambda: {"replacement": set(), "retained": set(), "vanilla": set(),
                                "added": set(), "physical_slots": 0, "replaced_slots": 0,
                                "added_slots": 0})
    for slot in slots:
        row = maps[slot.map_name]
        row["physical_slots"] += 1
        row["vanilla"].add(slot.archetype.model_name)
        if slot.key in targets:
            row["replacement"].add(targets[slot.key])
            row["replaced_slots"] += 1
        else:
            row["retained"].add(slot.archetype.model_name)
    additions = set()
    for addition in plan.get("boss_actor_additions", []):
        map_name = addition["destination_map"].removesuffix(".dcx").removesuffix(".msb")
        key = f"{map_name}:{addition['destination_part']}"
        if key in by_key or key in additions:
            raise ValueError(f"added actor destination collides with existing Part: {key}")
        # These are explicit static added Parts, so their models are included
        # even though the vanilla input inventory cannot contain their names.
        additions.add(key)
        row = maps[map_name]
        row["added"].add(addition["source_archetype"]["model_name"])
        row["physical_slots"] += 1
        row["added_slots"] += 1
    areas = defaultdict(lambda: {"replacement": set(), "retained": set(), "vanilla": set(),
                                 "added": set(), "physical_slots": 0, "replaced_slots": 0,
                                 "added_slots": 0, "map_states": []})
    for name, row in sorted(maps.items()):
        area = areas[canonical_map(name)]
        area["map_states"].append(name)
        for field in ("replacement", "retained", "vanilla", "added"):
            area[field].update(row[field])
        for field in ("physical_slots", "replaced_slots", "added_slots"):
            area[field] += row[field]
    models = set().union(*(row["replacement"] | row["vanilla"] | row["added"] for row in maps.values()))
    archives = archive_records(models, roots or [], asset_map or {})

    def serialize(name, row):
        loaded = row["replacement"] | row["retained"] | row["added"]
        return {"map": name, "physical_slots": row["physical_slots"],
                "replaced_slots": row["replaced_slots"],
                "retained_slots": row["physical_slots"] - row["replaced_slots"] - row["added_slots"],
                "added_slots": row["added_slots"],
                "added_models": sorted(row["added"]), "distinct_added_models": len(row["added"]),
                "map_states": row.get("map_states", [name]),
                "replacement_models": sorted(row["replacement"]),
                "distinct_replacement_models": len(row["replacement"]),
                "retained_models": sorted(row["retained"]),
                "distinct_retained_models": len(row["retained"]),
                "referenced_models": sorted(loaded), "distinct_models": len(loaded),
                "vanilla_models": sorted(row["vanilla"]),
                "distinct_vanilla_models": len(row["vanilla"]),
                "archive_cost": _totals(loaded, archives),
                "vanilla_archive_cost": _totals(row["vanilla"], archives)}

    return {"format": "bb-enemizer-model-cost-v1", "seed": plan.get("seed"),
            "rng_version": plan.get("rng_version"), "stress": plan.get("stress"),
            "metric": "on-disk character and animation archive bytes; proxy only, not VRAM",
            "scope": "inventory and explicit added Part references; area rows union states, not simultaneous residency",
            "limitations": ["excludes runtime texture allocations, decompression, effects and other dependencies",
                            "excludes unused MSB Model entries and runtime-spawned actors absent from inventory",
                            "archive totals are partial unless complete_bytes is non-null"],
            "restrictions_added": False, "archive_roots": [str(p.resolve()) for p in roots or []],
            "archives": archives,
            "maps": [serialize(name, row) for name, row in sorted(maps.items())],
            "areas": [serialize(name, row) for name, row in sorted(areas.items())]}


def read_plan(path: Path) -> tuple[dict, Path]:
    document = json.loads(path.read_text(encoding="utf-8"))
    if "swaps" in document:
        return document, path
    # Launcher seed-manifest.json stores a relative name and digest beside it.
    record = document.get("enemizer", {}).get("plan")
    if not record:
        raise ValueError("input has neither a swap list nor a retained enemizer plan")
    retained = (path.parent / record["name"]).resolve()
    if not retained.is_relative_to(path.parent.resolve()):
        raise ValueError("retained plan must be inside the seed build")
    content = retained.read_bytes()
    if hashlib.sha256(content).hexdigest() != record["sha256"]:
        raise ValueError("retained enemizer plan hash differs from seed manifest")
    return json.loads(content), retained


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True,
                        help="swap plan or launcher seed-manifest.json with retained plan")
    parser.add_argument("--inventory", default=DEFAULT_INVENTORY)
    parser.add_argument("--chr", type=Path, action="append", default=[],
                        help="local chr directory; repeat in highest-to-lowest overlay precedence")
    parser.add_argument("--asset-map", type=Path,
                        help='JSON model -> {"animation": "cXXXX.anibnd.dcx"} for evidenced sharing')
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    plan, retained = read_plan(args.plan)
    aliases = json.loads(args.asset_map.read_text()) if args.asset_map else {}
    report = model_cost_report(load_slots(args.inventory), plan, roots=args.chr, asset_map=aliases)
    report["inputs"] = {"plan": str(retained.resolve()),
                        "plan_sha256": hashlib.sha256(retained.read_bytes()).hexdigest(),
                        "inventory_sha256": hashlib.sha256(Path(args.inventory).read_bytes()).hexdigest(),
                        "asset_map_sha256": hashlib.sha256(args.asset_map.read_bytes()).hexdigest()
                        if args.asset_map else None}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"model-cost audit: {len(report['areas'])} areas; {len(report['maps'])} map states; {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
