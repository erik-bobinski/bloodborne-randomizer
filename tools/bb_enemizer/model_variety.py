"""Separate deterministic audit maximizing replacement families per area.

The existing stress:family planner supplies compatibility witnesses. Maximum
bipartite matching assigns each family a different logical slot wherever
possible; remaining slots use a compatible witnessed family. Ordinary seed
planning, its random stream, and its manifests are not changed.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path

from .cli import load_release_files, wakeup_fallbacks
from .inventory import (apply_archetype_tag, classify_slot, inventory_summary,
                        load_facts, load_slot_overrides, load_slots, load_tags)
from .model import canonical_map
from .model_cost import DEFAULT_INVENTORY
from .planner import EnemizerConfig, plan_swaps
from .scripted_fallbacks import fallback_rows


def maximum_family_assignment(candidates: dict[str, dict]) -> dict[str, str]:
    """Maximum-cardinality slot/family matching, with deterministic tie order."""
    family_slots = defaultdict(list)
    for key in sorted(candidates):
        for family in sorted(candidates[key]):
            family_slots[family].append(key)
    assigned = {}

    def augment(family, seen):
        for key in family_slots[family]:
            if key in seen:
                continue
            seen.add(key)
            previous = assigned.get(key)
            if previous is None or augment(previous, seen):
                assigned[key] = family
                return True
        return False

    for family in sorted(family_slots):
        augment(family, set())
    return assigned


def plan_model_variety(slots, policies, tags, config, facts=None, *, focus=""):
    # Families witnessed in inventory are tried through the planner itself;
    # protected donors, policy mismatches, bans, locomotion and size rules all
    # remain owned by plan_swaps. Never reproduce those filters here.
    candidates = defaultdict(dict)
    for family in sorted({s.archetype.model_name for s in slots}):
        if not family.startswith("c"):
            continue
        seed = f"stress:family={family}" + (f":{focus}" if focus else "")
        witnesses, _ = plan_swaps(slots, policies, tags, replace(config, seed=seed), facts)
        for swap in witnesses:
            if swap.target.model_name == family:
                candidates[swap.logical_key][family] = swap
    areas = defaultdict(dict)
    for key, witnesses in sorted(candidates.items()):
        areas[canonical_map(key.split(":", 1)[0])][key] = witnesses
    swaps, objectives = [], []
    for area, witnesses in sorted(areas.items()):
        assigned = maximum_family_assignment(witnesses)
        optimum = len(assigned)
        counts = Counter(assigned.values())
        # Assign remaining slots without losing any matched family witness.
        for key in sorted(witnesses):
            if key not in assigned:
                family = min(witnesses[key], key=lambda f: (counts[f], f))
                assigned[key] = family
                counts[family] += 1
            swaps.append(witnesses[key][assigned[key]])
        objectives.append({"area": area, "compatible_families": len(set().union(
            *(set(w) for w in witnesses.values()))), "eligible_logical_slots": len(witnesses),
            "maximum_distinct_replacement_families": optimum,
            "achieved_distinct_replacement_families": len(set(assigned.values()))})
    # Rejection/retention accounting comes from an ordinary planner pass under
    # the same config; focus is an explicit audit choice, not a placement ban.
    ordinary, rejections = plan_swaps(slots, policies, tags,
                                     replace(config, seed="model-variety-audit-v1"), facts)
    selected = {swap.logical_key for swap in swaps}
    rejections += [{"logical_key": swap.logical_key, "reason": f"outside audit focus {focus}"}
                   for swap in ordinary if swap.logical_key not in selected]
    return sorted(swaps, key=lambda s: s.logical_key), sorted(
        rejections, key=lambda r: r["logical_key"]), objectives


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", default=DEFAULT_INVENTORY)
    parser.add_argument("--tags", default="research/enemizer/enemy_tags.json")
    parser.add_argument("--slot-policy", default="research/enemizer/slot_policy.json")
    parser.add_argument("--facts", default="research/enemizer/archetype_facts.json")
    parser.add_argument("--release-file", action="append", default=[])
    parser.add_argument("--preserve-locomotion", action="store_true")
    parser.add_argument("--focus", default="", help="map prefix, e.g. m24_01; other areas stay vanilla")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.focus and not (args.focus.startswith("m") and args.focus[1:].replace("_", "").isdigit()):
        parser.error("--focus must be a map prefix such as m24_01")
    slots = load_slots(args.inventory)
    tags = load_tags(args.tags)
    overrides = load_slot_overrides(args.slot_policy)
    facts = load_facts(args.facts)
    release = load_release_files(args.release_file)
    policies = {s.key: apply_archetype_tag(classify_slot(s, overrides, release),
                                          tags.get(s.archetype.key)) for s in slots}
    config = EnemizerConfig("model-variety-audit-v1", preserve_locomotion=args.preserve_locomotion)
    swaps, rejections, objectives = plan_model_variety(slots, policies, tags, config, facts, focus=args.focus)
    payload = {"format": "bb-enemizer-plan-v2", "seed": "model-variety-audit-v1", "dry_run": True,
               "rng_version": "legacy-v1",
               "inventory": inventory_summary(slots, policies),
               "options": {"allow_tier_mixing": True, "preserve_locomotion": args.preserve_locomotion,
                           "no_winter_lanterns": False,
                           "release_tranches": sorted({t for ts in release.values() for t in ts})},
               "stress": {"kind": "model-variety-audit", "focus": args.focus,
                          "description": "maximum distinct compatible replacement families per canonical area",
                          "objective": "replacement families, not total referenced models or archive bytes",
                          "algorithm": "maximum bipartite matching over existing planner witnesses",
                          "areas": objectives},
               "swap_count": len(swaps), "rejection_count": len(rejections),
               "swaps": [swap.json() for swap in swaps], "rejections": rejections,
               "wakeup_fallbacks": wakeup_fallbacks(swaps, slots, release),
               "scaling": {"enabled": False, "mechanism": "inferred_static_npc_clone_sp_effect",
                           "change_count": 0, "skip_count": 0, "changes": [], "skips": []}}
    scripted = fallback_rows(swaps, slots, release)
    if scripted:
        payload["scripted_fallbacks"] = scripted
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"model-variety audit: {len(swaps)} swaps; {len(objectives)} areas; {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
