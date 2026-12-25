from __future__ import annotations

import argparse
import json
from collections import defaultdict
from dataclasses import replace
from pathlib import Path

from .inventory import (
    apply_archetype_tag,
    classify_slot,
    inventory_summary,
    load_facts,
    load_slot_overrides,
    load_slots,
    load_tags,
)
from .model import EnemyTag, SlotPolicy
from .planner import EnemizerConfig, StressProfile, plan_swaps
from .rng_version import LEGACY_RNG_VERSION, RNG_VERSIONS, request_rng_version
from .scaling import load_params, load_scaling_params, plan_scaling
from .scripted_fallbacks import fallback_rows as scripted_fallback_rows
from .wakeup_fallback import event_for


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(
        description="Build a deterministic Bloodborne enemy swap manifest (no game files are written)."
    )
    result.add_argument("--inventory", default="research/mined/msb_enemies.tsv")
    seed = result.add_mutually_exclusive_group(required=True)
    seed.add_argument("--seed")
    seed.add_argument("--ap-request",
                      help="bb-seed-request-v1 (or legacy bb-enemizer-request-v1) emitted by the Bloodborne apworld")
    result.add_argument("--tags", default="research/enemizer/enemy_tags.json",
                        help="archetype-tag JSON (default: generated research catalog)")
    result.add_argument("--slot-policy", default="research/enemizer/slot_policy.json",
                        help="per-slot policy JSON (default: generated research catalog)")
    result.add_argument("--facts", default="research/enemizer/archetype_facts.json",
                        help="per-NpcParam name/echo/HP facts stamped into every swap "
                             "for the player-facing enemy report (default: generated table)")
    result.add_argument("--rng-version", choices=RNG_VERSIONS,
                        help="ordinary placement algorithm; standalone seed defaults to legacy-v1; "
                             "AP requests own their version (missing means legacy-v1)")
    result.add_argument("--output", required=True, help="manifest JSON path")
    # Retain the old affirmative flag for existing callers; tier mixing is
    # intrinsic to ordinary enemy planning, not a selectable policy.
    result.add_argument("--allow-tier-mixing", action="store_true", help=argparse.SUPPRESS)
    result.add_argument("--preserve-locomotion", action="store_true")
    result.add_argument("--max-size-up", type=int, choices=range(6), default=1)
    result.add_argument("--max-size-down", type=int, choices=range(6), default=3)
    result.add_argument("--no-winter-lanterns", action="store_true")
    result.add_argument("--exclude-model", action="append", default=[], metavar="MODEL",
                        help="never place this enemy model, such as c2560 (repeatable)")
    result.add_argument("--kinds-per-area", type=int, default=0, metavar="COUNT",
                        help="use at most about this many different models in one area "
                             "(default: no limit)")
    result.add_argument(
        "--release-file", action="append", default=[],
        help="bb-enemizer-release-v1 record emitted by build_enemizer_catalog.py "
             "--release-contracts/--release-script-spawns/--release-chara-bound/--release-wakeup-fallbacks "
             "(repeatable; tranches compose by union; default: conservative policy)",
    )
    result.add_argument(
        "--freed-spots", type=Path,
        help="bb-freed-spots-v1 list of placements whose scripts are adapted after the build",
    )
    result.add_argument(
        "--normalize-scaling", action="store_true",
        help="emit inferred static-scaling clones (experimental; off by default)",
    )
    result.add_argument("--bundle", default="research/bb_inputs.db")
    result.add_argument(
        "--scaling-params",
        help="slim NpcParam/SpEffectParam table for --normalize-scaling in place of "
             "--bundle (tools/build_standalone_enemy_data.py)",
    )
    boss_mode = result.add_mutually_exclusive_group()
    boss_mode.add_argument("--boss-canary", action="store_true", help="experimental BSB at Cleric; other enemies unchanged")
    boss_mode.add_argument("--boss-shuffle", action="store_true",
                        help="experimental generalized boss-for-boss swap plan across every "
                             "hand-verified SwapTemplate; unsupported bosses are listed with reasons")
    return result


def _stress_matched(stress: StressProfile, swap) -> bool:
    if stress.kind == "family":
        return swap.target.model_name == stress.argument
    if stress.kind == "locomotion":
        return swap.source_tag.get("locomotion") != swap.target_tag.get("locomotion")
    if stress.kind == "size-up":
        return any(note.startswith("size-up") for note in swap.warnings)
    if stress.kind == "size-down":
        return swap.source_tag.get("size_class") != swap.target_tag.get("size_class")
    if stress.kind == "tier-up":
        return swap.source_tag.get("tier") != swap.target_tag.get("tier")
    if stress.kind == "echoes":
        return swap.target_facts.get("echoes", 0) > swap.source_facts.get("echoes", 0)
    return False


def free_spots(path: Path, slots, policies, tags):
    """Open the listed spots, and return the archetypes that only leave them.

    What stood there joins the pool only if the list names it as a newcomer. The others are
    sleeping, scripted or item-carrying versions of enemies the pool already has.
    """
    document = json.loads(path.read_text(encoding="utf-8"))
    if document.get("format") != "bb-freed-spots-v1":
        raise SystemExit(f"invalid list of freed spots: {path}")
    spots, newcomers = document["spots"], set(document["newcomers"])
    copies = defaultdict(list)
    for slot in slots:
        if slot.logical_key in spots:
            copies[slot.logical_key].append(slot)
    residents = set()
    for group in copies.values():
        if all(policies[slot.key].randomize for slot in group):
            continue
        # Every state of one placement must share one policy.
        tag = tags.get(min(group, key=lambda slot: slot.key).archetype.key, EnemyTag())
        for slot in group:
            policies[slot.key] = SlotPolicy(
                True, "its script is adapted", size_class=tag.size_class, tier=tag.tier,
                locomotion=tag.locomotion, scaling_hp=tag.scaling_hp)
            residents.add(slot.archetype.key)
    known = {slot.archetype.key for slot in slots
             if slot.logical_key not in copies and policies[slot.key].randomize}
    for key in newcomers & tags.keys():
        tags[key] = replace(tags[key], target=True)
    return frozenset(residents - known - newcomers)


RELEASE_FORMAT = "bb-enemizer-release-v1"
RELEASE_TRANCHES = ("contracts", "spawns", "chara", "wakeup", "scripted")


def load_release_files(paths: list[str]) -> dict[str, set[str]]:
    """Merge bb-enemizer-release-v1 records into logical-key -> tranches."""
    merged: dict[str, set[str]] = {}
    for raw_path in paths:
        record = json.loads(Path(raw_path).read_text(encoding="utf-8"))
        if record.get("format") != RELEASE_FORMAT:
            raise SystemExit(f"invalid release record format: {raw_path}")
        tranche = record.get("tranche")
        if tranche not in RELEASE_TRANCHES:
            raise SystemExit(f"unknown release tranche in {raw_path}: {tranche!r}")
        releases = record.get("releases")
        if not isinstance(releases, dict) or not releases:
            raise SystemExit(f"release record has no releases: {raw_path}")
        for logical_key in releases:
            merged.setdefault(logical_key, set()).add(tranche)
    return merged


def wakeup_fallbacks(swaps, slots, release: dict[str, set[str]]) -> list[dict]:
    """Return pinned EMEVD fallbacks only for wakeup placements that swapped."""
    swapped = {swap.logical_key for swap in swaps}
    entities: dict[str, set[int]] = {}
    for slot in slots:
        if slot.logical_key in swapped and "wakeup" in release.get(slot.logical_key, set()):
            entities.setdefault(slot.logical_key, set()).add(slot.entity_id)
    records = []
    for logical_key in sorted(entities):
        ids = entities[logical_key] - {-1}
        if len(ids) != 1:
            raise ValueError(f"wakeup fallback requires one pinned entity ID: {logical_key}")
        records.append({
            "logical_key": logical_key,
            "entity_id": ids.pop(),
            "map": "m24_01_00_00",
            "event_id": event_for(logical_key),
        })
    return records


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if args.ap_request:
        request = json.loads(Path(args.ap_request).read_text(encoding="utf-8"))
        if request.get("format") not in ("bb-seed-request-v1", "bb-enemizer-request-v1"):
            raise SystemExit("invalid AP seed request format")
        # Whether enemies are randomized is a launch-time decision
        # (bb-archipelago#150): the request seeds the planner, it does not
        # authorize it. Legacy requests still carry an `enemizer` flag; it is
        # deliberately ignored.
        args.seed = str(request["enemizer_seed"])
        try:
            version = request_rng_version(request)
        except ValueError as exc:
            raise SystemExit(str(exc))
        if args.rng_version is not None and args.rng_version != version:
            raise SystemExit("--rng-version conflicts with the AP request RNG version")
        args.rng_version = version
    args.rng_version = args.rng_version or LEGACY_RNG_VERSION
    try:
        stress = StressProfile.parse(args.seed)
    except ValueError as exc:
        raise SystemExit(str(exc))
    slots = load_slots(args.inventory)
    if args.boss_canary:
        from .boss_canary import plan_canary
        npcs, effects = (load_scaling_params(Path(args.scaling_params))
                         if args.scaling_params else load_params(Path(args.bundle)))
        payload = plan_canary(slots, npcs, effects)
        payload['seed'] = args.seed
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(payload, indent=2) + '\n', encoding='utf-8')
        print(f"experimental boss canary: 1 swap, 3 map states, output={output}")
        return 0
    if args.boss_shuffle:
        import sys
        from .boss_shuffle import plan_boss_shuffle

        repo_root = Path(__file__).resolve().parents[2]
        sys.path.insert(0, str(repo_root))
        from tools.build_boss_catalog import build as build_catalog

        npcs, effects = load_params(Path(args.bundle))
        catalog = build_catalog(Path(args.bundle))
        payload = plan_boss_shuffle(args.seed, slots, npcs, effects, catalog)
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(
            f"experimental boss shuffle: {payload['swap_count']} swap(s) planned "
            f"({', '.join(payload['templates_planned']) or 'none'}), "
            f"{payload['covered_boss_count']} boss(es) covered, "
            f"{payload['unsupported_count']} boss(es) unsupported, "
            f"writer={payload['writer_status']}, output={output}"
        )
        for failure in payload["template_failures"]:
            print(f"  planning failed: {failure['template']}: {failure['reason']}")
        for item in payload["unsupported_bosses"]:
            print(f"  unsupported: {item['key']} ({', '.join(item['ap_locations']) or 'no AP binding'}): {item['reason']}")
        return 2 if payload["status"] == "failed" else 0
    facts = load_facts(args.facts if Path(args.facts).is_file() else None)
    tags_path = args.tags if Path(args.tags).is_file() else None
    policy_path = args.slot_policy if Path(args.slot_policy).is_file() else None
    tags = load_tags(tags_path)
    overrides = load_slot_overrides(policy_path)
    release = load_release_files(args.release_file)
    if args.no_winter_lanterns:
        # Release only reviewed normal Winter Lantern placements, never their
        # protected scripted helper. All other slots keep the selected preset.
        lanterns = {s.logical_key for s in slots if s.archetype.model_name == "c2560"}
        curated = load_release_files([str(Path(args.slot_policy).parent / f"release_{t}.json")
                                     for t in ("contracts", "chara")])
        for key in ("m36_00_00_00:c2560_0000", "m36_00_00_00:c2560_0001"):
            # AI switches are removed by the pinned Winter Lantern event adapter.
            if key in lanterns:
                release.setdefault(key, set()).add("contracts")
        for key in lanterns & curated.keys():
            release.setdefault(key, set()).update(curated[key])
    policies = {
        slot.key: apply_archetype_tag(
            classify_slot(slot, overrides, release), tags.get(slot.archetype.key)
        )
        for slot in slots
    }
    residents = (free_spots(args.freed_spots, slots, policies, tags)
                 if args.freed_spots is not None else frozenset())
    config = EnemizerConfig(
        seed=args.seed,
        max_size_up=args.max_size_up,
        max_size_down=args.max_size_down,
        preserve_locomotion=args.preserve_locomotion,
        no_winter_lanterns=args.no_winter_lanterns,
        rng_version=args.rng_version,
        excluded_models=frozenset(args.exclude_model),
        resident_archetypes=residents,
        kinds_per_area=args.kinds_per_area,
    )
    swaps, rejections = plan_swaps(slots, policies, tags, config, facts)
    if args.no_winter_lanterns:
        normal_lanterns = {s.logical_key for s in slots
                           if s.archetype.model_name == "c2560"
                           and s.archetype.npc_param_id in (256000, 256600, 256900)}
        missing = normal_lanterns - {swap.logical_key for swap in swaps}
        if missing:
            raise ValueError("No Winter Lanterns could not replace: " + ", ".join(sorted(missing)))
    scaling, scaling_skips = [], []
    if args.normalize_scaling:
        npcs, effects = (load_scaling_params(Path(args.scaling_params))
                         if args.scaling_params else load_params(Path(args.bundle)))
        scaling, scaling_skips = plan_scaling(swaps, slots, npcs, effects)
    payload = {
        "format": "bb-enemizer-plan-v2",
        "seed": args.seed,
        "rng_version": args.rng_version,
        "dry_run": True,
        "inventory": inventory_summary(slots, policies),
        "options": {
            "allow_tier_mixing": True,
            "preserve_locomotion": bool(args.preserve_locomotion),
            "no_winter_lanterns": bool(args.no_winter_lanterns),
            "release_tranches": sorted({tranche for tranches in release.values()
                                        for tranche in tranches}),
        },
        "stress": None if stress is None else {
            **stress.json(),
            # How many swaps actually embody the profile, so a tester can see
            # at a glance that e.g. a family was never compatible in the focus.
            "matched": sum(1 for swap in swaps if _stress_matched(stress, swap)),
        },
        "swap_count": len(swaps),
        "rejection_count": len(rejections),
        "swaps": [swap.json() for swap in swaps],
        "wakeup_fallbacks": wakeup_fallbacks(swaps, slots, release),
        "rejections": rejections,
        "scaling": {
            "enabled": bool(args.normalize_scaling),
            "mechanism": "inferred_static_npc_clone_sp_effect",
            "change_count": len(scaling),
            "skip_count": len(scaling_skips),
            "changes": [change.json() for change in scaling],
            "skips": scaling_skips,
        },
    }
    # Boss-pool only: the reviewed boss builder applies these at the JS level
    # and removes them from the combined plan it publishes.
    scripted = scripted_fallback_rows(swaps, slots, release)
    if scripted:
        payload["scripted_fallbacks"] = scripted
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(
        f"slots={len(slots)} logical={payload['inventory']['logical_slots']} "
        f"swaps={len(swaps)} protected_or_rejected={len(rejections)} output={output}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
