"""Archipelago adapter for the conservative Bloodborne vertical slice."""
from __future__ import annotations
import json
from pathlib import Path
from random import Random
from typing import Any, Iterable
from .data import (
    ALTERNATE_GAOL_ENTRANCE_NAMES,
    ALTERNATE_GAOL_LOCATION_KEYS,
    ALTERNATE_GAOL_REGIONS,
    ATTIRE_ITEM_KEYS,
    CONSUMABLE_ITEM_KEYS,
    DLC_ATTIRE_ITEM_KEYS,
    PHANTOM_ATTIRE_ITEM_KEYS,
    DLC_ENTRANCE_NAMES,
    DLC_ITEM_KEYS,
    DLC_LOCATION_KEYS,
    DLC_REGIONS,
    DLC_WEAPON_KEYS,
    HEMWICK_GATE_ENTRANCE_NAME,
    HEMWICK_GATE_ENTRANCE_RULE,
    HEMWICK_GATE_ITEM_KEYS,
    SLICE_ENTRANCES,
    SLICE_ITEM_KEYS,
    SLICE_LOCATION_KEYS,
    SLICE_POOL_SUPPRESSION_KEYS,
    SLICE_REGIONS,
    UNCANNY_ITEM_KEYS,
    UNCANNY_WEAPONS,
    MODEL,
    ONE_TIME_ENEMY_LOCATION_KEYS,
    QUESTLINE_LOCATION_KEYS,
)
from .model import ItemKind, Rule
from .resource_data import read_resource_text
from .runtime_bindings import (
    CONSUMABLE_STACK_CAPS,
    DELIVERY_FIXTURES,
    ITEM_BINDINGS,
    LOCATION_BINDINGS,
    MAX_GRANT_QUANTITY,
    validate_runtime_item_binding,
)
from .toast_placeholders import ToastPlacement, build_toast_placeholder_plan
from .enemy_drops import PLAN_FORMAT as ENEMY_DROP_PLAN_FORMAT
from .enemy_drops import build_enemy_drop_assignments
from .category8_awards import CATEGORY8_AWARDS

GAME = "Bloodborne"
WORLD_VERSION = json.loads(read_resource_text("archipelago.json"))["world_version"]
RUNTIME_BUILD = "bb-0.1.0-r10"
SUPPRESSION_MANIFEST_FORMAT = "bb-vanilla-suppression-build-v1"
SUPPRESSION_PLAN_SHA256 = "6d829c91e8c1937ba285b30f7520912750f6337fffcbe756b3d8f1efa877c9ba"
ID_BASE = 0xBB0000
ALL_NETWORK_LOCATIONS = tuple(
    location for location in MODEL.locations
    if location.key in SLICE_LOCATION_KEYS
)
# Historical/default manifest. Opt-in combat checks are published in the
# datapackage but excluded from the seed unless their option is enabled.
NETWORK_LOCATIONS = tuple(
    location for location in ALL_NETWORK_LOCATIONS
    if location.key not in ONE_TIME_ENEMY_LOCATION_KEYS
)
# Everything that can enter the pool: every non-event item has a permanent
# network id and a validated runtime binding. The Yharnam slice option below
# restricts which of them a seed actually places.
SHUFFLABLE_ITEMS = tuple(
    item for item in MODEL.items
    if item.kind is not ItemKind.EVENT
)
STARTING_TOOL_KEYS = frozenset({"blood_gem_workshop_tool", "rune_workshop_tool"})
# Uncanny variants are shufflable (permanent ids, validated bindings) but are
# opt-in: they enter a pool only through the `uncanny_weapons` option, so the
# default pool -- and every seed generated before #205 -- is unchanged.
FULL_POOL_ITEM_KEYS = frozenset(
    item.key for item in SHUFFLABLE_ITEMS
    if item.key not in UNCANNY_ITEM_KEYS
    and item.key not in STARTING_TOOL_KEYS
    and item.key not in ATTIRE_ITEM_KEYS
    and item.key not in PHANTOM_ATTIRE_ITEM_KEYS
    and item.key not in HEMWICK_GATE_ITEM_KEYS
)
POOL_SUPPRESSION_ITEM_KEYS = SLICE_POOL_SUPPRESSION_KEYS
EVENT_ITEMS = tuple(item for item in MODEL.items if item.kind is ItemKind.EVENT)
FILLER_ITEM_NAME = "Blood Vial"
STARTING_TOOL_KEYS = frozenset({"blood_gem_workshop_tool", "rune_workshop_tool"})
# The full base-game ending: return to the Dream after Wet Nurse, defeat
# Gehrman, then use any three of four shuffled cord pieces to expose Moon Presence.
# The client learns this from slot_data, so no client rebuild is required.
GOAL_LOCATION_KEY = "boss_moon_presence"
GOAL_LOCATION_KEYS = {
    0: "boss_mergos_wet_nurse",
    1: "boss_gehrman",
    2: "boss_moon_presence",
}

STARTING_WEAPON_ROWS = {
    "right_hand": (2000, 2001, 2002),
    "left_hand": (2010, 2011),
}

# What the vanilla Dream gift rows offer (ShopLineupParam 2000-2002 and
# 2010-2011 in CUSA03173 01.09): Saw Cleaver, Hunter Axe, Threaded Cane;
# Hunter Pistol, Hunter Blunderbuss. A randomized lineup that reproduces a
# hand's vanilla set is indistinguishable from the option being off, so the
# chooser draws again (playtest, 2026-09-03: a seed drew exactly the vanilla
# pistol and blunderbuss).
VANILLA_STARTING_WEAPONS = {
    "right_hand": frozenset({7_000_000, 5_000_000, 22_000_000}),
    "left_hand": frozenset({14_000_000, 6_000_000}),
}

# Left-hand bindings that are not firearms. They are real pool items, but the
# Dream's firearm gift rows should offer guns, not a torch or a shield.
NON_FIREARM_LEFT_HAND_KEYS = frozenset({"wooden_shield", "loch_shield", "hunters_torch"})

SHOP_GATE_IDS = tuple(range(12101000, 12101010))


def starting_weapon_candidates(include_dlc_gear: bool = True) -> dict[str, list[int]]:
    """The ids each Dream gift hand may draw from: non-Uncanny weapons of
    that hand, and for the left hand only firearms.

    review W11: the Dream gift is native parameter data, not an AP placement,
    so it used to draw from every weapon binding and ignore the DLC gear
    option entirely -- 185 of 200 sampled seeds handed a base-game-only run at
    least one Old Hunters weapon (Boom Hammer, Piercing Rifle, ...) at
    character creation, contradicting IncludeDLCGear's own promise. The gift
    now honours the same rule the pool applies to weapons in
    `_pool_item_keys`: DLC_WEAPON_KEYS is governed by `include_dlc_gear`
    alone, because DLC equipment is deliberately allowed in a base-game route
    when that option is on.
    """
    return {
        hand: sorted(
            binding.normalized_item_id
            for key, binding in ITEM_BINDINGS.items()
            if key not in UNCANNY_ITEM_KEYS and binding.feed_effect == f"{hand}_weapon"
            and binding.normalized_item_id is not None
            and (hand != "left_hand" or key not in NON_FIREARM_LEFT_HAND_KEYS)
            and (include_dlc_gear or key not in DLC_WEAPON_KEYS)
        )
        for hand in STARTING_WEAPON_ROWS
    }


def build_starting_weapon_choices(
    seed: str, include_dlc_gear: bool = True,
) -> dict[str, list[int]]:
    """Choose the native Dream gift lineup independently of the AP item pool.

    Deterministic per seed. A hand never reproduces its vanilla set: the draw
    is repeated from the same stream until it differs, so the randomized
    lineup is always visibly randomized. With `include_dlc_gear` off, no Old
    Hunters weapon can be offered (review W11).
    """
    candidates = starting_weapon_candidates(include_dlc_gear)
    random = Random(f"bloodborne-starting-weapons:{seed}")
    choices: dict[str, list[int]] = {}
    for hand, rows in STARTING_WEAPON_ROWS.items():
        while True:
            drawn = random.sample(candidates[hand], len(rows))
            if set(drawn) != VANILLA_STARTING_WEAPONS[hand]:
                break
        choices[hand] = drawn
    return choices


def build_weapon_requirement_families(include_uncanny: bool) -> list[int]:
    """Return player weapon variant roots whose four stat gates should be cleared."""
    return sorted(
        binding.normalized_item_id
        for key, binding in ITEM_BINDINGS.items()
        if binding.feed_effect in {"right_hand_weapon", "left_hand_weapon"}
        and binding.normalized_item_id is not None
        and (include_uncanny or key not in UNCANNY_ITEM_KEYS)
    )


def build_shop_gate_permutation(seed: str) -> dict[str, int]:
    """Assign each ordinary Bath stock group to exactly one shuffled badge gate."""
    shuffled = list(SHOP_GATE_IDS)
    Random(f"bloodborne-bath-shops:{seed}").shuffle(shuffled)
    return {str(stock_gate): unlock_gate
            for stock_gate, unlock_gate in zip(SHOP_GATE_IDS, shuffled)}


# bb-archipelago#207 wave 1. The filler top-up used to cycle a five-name list,
# which made every seed's flood log a wall of the same few names in the same
# order. Filler is now a weighted mix: the weights below are relative shares of
# the filler slots, allocated by largest remainder (so the composition is a
# function of the weights and the slot count, never of a draw) and then ordered
# by a Random seeded from the multiworld seed. Same seed, same pool; different
# seed, different arrangement. Blood Vial stays the heaviest share -- it is the
# item a Bloodborne run actually burns -- and remains FILLER_ITEM_NAME, which is
# what get_filler_item_name/create_filler hand back for unexpected top-ups.
FILLER_WEIGHTS: dict[str, int] = {
    "blood_vial": 6,
    "quicksilver_bullets": 4,
    "blood_stone_shards": 3,
    "twin_blood_stone_shards": 3,
    "blood_stone_chunks": 2,
    "pebbles": 2,
    "molotov_cocktails": 2,
    "throwing_knife": 2,
    "bone_marrow_ash": 2,
    "fire_paper": 2,
    "bolt_paper": 2,
    "poison_knife": 1,
    "antidote": 1,
    "sedatives": 1,
    "blue_elixir": 1,
    "beast_blood_pellet": 1,
    "lead_elixir": 1,
    "bold_hunters_mark": 2,
    "oil_urn": 1,
    "numbing_mist": 1,
    "pungent_blood_cocktail": 1,
    "shaman_bone_blade": 1,
    "madmans_knowledge": 1,
    "great_ones_wisdom": 1,
    "coldblood_dew": 1,
    "thick_coldblood": 1,
    "frenzied_coldblood": 1,
    "kin_coldblood": 1,
    "hunters_mark": 1,
    "delayed_molotov_cocktails": 1,
    "rope_molotov_cocktails": 1,
    "delayed_rope_molotov_cocktails": 1,
    "shining_coins": 1,
    "coldblood_dew_1": 1,
    "coldblood_dew_2": 1,
    "thick_coldblood_4": 1,
    "thick_coldblood_5": 1,
    "frenzied_coldblood_7": 1,
    "frenzied_coldblood_9": 1,
    "kin_coldblood_10": 1,
    "kin_coldblood_12": 1,
    "great_one_coldblood": 1,
    "old_great_one_coldblood": 1,
    "blood_of_arianna": 1,
    "blood_of_adella": 1,
    "iosefkas_blood_vial": 1,
    "blood_of_adeline": 1,
}
FILLER_WEIGHT_DEFAULT = 1

# Filler is shed from the lowest numbered tier first.  The ordering is about
# replacement value, not rarity: a single low-value echo packet is the first
# thing a new unique item should replace, while reinforcement materials are the
# last.  Unlisted combat/utility consumables deliberately land in tier 4.
FILLER_SHED_TIER: dict[str, int] = {
    "coldblood_dew": 0,
    "coldblood_dew_1": 0,
    "coldblood_dew_2": 0,
    "thick_coldblood_4": 0,
    "thick_coldblood_5": 0,
    "blood_vial": 1,
    "quicksilver_bullets": 1,
    "pebbles": 2,
    "throwing_knife": 2,
    "poison_knife": 2,
    "oil_urn": 2,
    "pungent_blood_cocktail": 2,
    "hunters_mark": 2,
    "shining_coins": 2,
    "thick_coldblood": 3,
    "frenzied_coldblood": 3,
    "kin_coldblood": 3,
    "frenzied_coldblood_7": 3,
    "frenzied_coldblood_9": 3,
    "kin_coldblood_10": 3,
    "kin_coldblood_12": 3,
    "great_one_coldblood": 3,
    "old_great_one_coldblood": 3,
    "madmans_knowledge": 3,
    "great_ones_wisdom": 3,
    "blood_stone_shards": 5,
    "twin_blood_stone_shards": 5,
    "blood_stone_chunks": 5,
}

# These are modest seed-wide floors, not guarantees when the whole filler
# budget is smaller than their sum.  In that case higher shed tiers win, so a
# tiny pool still favors upgrades and useful combat supplies.
FILLER_MINIMUMS: dict[str, int] = {
    "blood_vial": 8,
    "quicksilver_bullets": 6,
    "blood_stone_shards": 4,
    "twin_blood_stone_shards": 4,
    "blood_stone_chunks": 2,
    "molotov_cocktails": 2,
    "bone_marrow_ash": 2,
    "fire_paper": 2,
    "bolt_paper": 2,
    "antidote": 1,
    "sedatives": 1,
}


def _weighted_filler(
    candidates: list[tuple[str, str]], count: int, seed: str,
    *, envelope: int | None = None,
) -> list[str]:
    """Allocate `count` filler slots across `candidates` by weight, then order them.

    `candidates` is (key, name) in a fixed order, so the allocation is
    reproducible. Largest-remainder rather than a per-slot draw: the counts are
    exact and identical on every machine, and only the ARRANGEMENT depends on
    the seeded Random. A weightless key still gets a share (default 1) rather
    than silently vanishing from the mix.
    """
    if count <= 0 or not candidates:
        return []
    # Allocate the largest possible filler envelope, then shed its disposable
    # tail.  This is what makes adding one unique item remove exactly one item
    # from the earliest non-exhausted shed tier instead of proportionally
    # nibbling every useful supply category.
    envelope = count if envelope is None else max(count, envelope)
    weights = [FILLER_WEIGHTS.get(key, FILLER_WEIGHT_DEFAULT) for key, _ in candidates]
    total = sum(weights)
    quotas = [envelope * weight / total for weight in weights]
    allocation = [int(quota) for quota in quotas]
    remainder = envelope - sum(allocation)
    # Largest fractional part wins the leftover slots; ties break on candidate
    # order, so this is a pure function of (candidates, count).
    ranked = sorted(range(len(candidates)),
                    key=lambda index: (-(quotas[index] - allocation[index]), index))
    for index in ranked[:remainder]:
        allocation[index] += 1
    # Raise useful categories to their floors by transferring slots from the
    # most disposable categories.  Total size remains exactly the envelope.
    by_disposability = sorted(
        range(len(candidates)),
        key=lambda index: (FILLER_SHED_TIER.get(candidates[index][0], 4), index),
    )
    for index in reversed(by_disposability):
        wanted = min(FILLER_MINIMUMS.get(candidates[index][0], 0), envelope)
        while allocation[index] < wanted:
            donor = next((other for other in by_disposability
                          if other != index and allocation[other] > 0), None)
            if donor is None:
                break
            allocation[donor] -= 1
            allocation[index] += 1
    entries: list[tuple[int, int, str]] = []
    for index, ((key, name), share) in enumerate(zip(candidates, allocation)):
        floor = min(share, FILLER_MINIMUMS.get(key, 0))
        tier = FILLER_SHED_TIER.get(key, 4)
        entries.extend((100 + tier, index, name) for _ in range(floor))
        entries.extend((tier, index, name) for _ in range(share - floor))
    # Floors are a protected prefix; beyond them, higher tiers still outlive
    # lower ones. Candidate order is the stable tie-break within a tier.
    entries.sort(key=lambda entry: (-entry[0], entry[1]))
    names = [name for _, _, name in entries[:count]]
    Random(f"bloodborne-filler:{seed}").shuffle(names)
    return names


def build_item_pool_names(
    item_keys: Iterable[str], seed: str = "", capacity: int | None = None
) -> list[str]:
    """Build the varied-grant pool for the live slice's network locations.

    `item_keys` selects which validated items are placed once each; a weighted
    filler mix tops the pool up to the location count either way, so the seed
    size identity (pool == location count) holds in both `full_item_pool`
    modes. `seed` orders that mix and nothing else.

    Placement is three tiers, and the tiers are also the SHED ORDER when a seed
    has fewer locations than one-each items (bb-archipelago#207):

      1. progression -- never shed. A seed that cannot hold its own keys is a
         model error, not a pool to truncate, so it raises.
      2. useful one-each (weapons, the Augur) in data.py order.
      3. Uncanny variants (#205, option-gated) in data.py order.

    Uncanny sheds before base weapons, and each tier sheds from its tail: a
    variant is a second layout of a weapon the seed already has, so it is the
    cheapest thing to lose, and a base weapon the pool drops takes its variant
    with it only in the sense that the variant was already gone. Everything
    below the shed line is deterministic in data.py order, never draw-dependent.
    """
    selected = tuple(item for item in SHUFFLABLE_ITEMS if item.key in item_keys)
    progression = [item.name for item in selected if item.kind is ItemKind.PROGRESSION]
    useful = [item.name for item in selected
              if item.kind is ItemKind.USEFUL and item.key not in UNCANNY_ITEM_KEYS]
    uncanny = [item.name for item in selected if item.key in UNCANNY_ITEM_KEYS]
    # Option-off parity: opt-in combat checks must not silently grow callers
    # that use the historical default capacity rather than a world's active
    # location list. BloodborneWorld passes the active count explicitly.
    capacity = len(NETWORK_LOCATIONS) if capacity is None else capacity
    if len(progression) > capacity:
        raise ValueError(
            f"{len(progression)} progression items do not fit {capacity} locations; "
            "the pool cannot shed a key")
    names = list(progression)
    names.extend(useful[:max(0, capacity - len(names))])
    names.extend(uncanny[:max(0, capacity - len(names))])
    filler_candidates = [("blood_vial", FILLER_ITEM_NAME)]
    filler_candidates.extend(
        (item.key, item.name) for item in selected if item.kind is ItemKind.FILLER)
    filler_count = capacity - len(names)
    # Progression defines the maximum possible filler envelope. Useful and
    # optional unique items consume its disposable end in explicit tier order.
    filler_envelope = capacity - len(progression)
    names.extend(_weighted_filler(
        filler_candidates, filler_count, seed, envelope=filler_envelope))
    return names


class IdRegistryError(RuntimeError):
    """A key has no assigned network id, or the registry is malformed."""


def _load_id_registry(text: str) -> dict[str, dict[str, int]]:
    """Read the append-only key -> network id registry.

    Network ids are a permanent contract: they travel in multidata and in the
    datapackage, so a key's id must never change once released. Deriving them
    from tuple order made every id a function of position, so inserting one row
    in data.py silently renumbered everything after it. They are now looked up.
    """
    registry: dict[str, dict[str, int]] = {"item": {}, "location": {}}
    seen: dict[int, str] = {}
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.startswith("kind\t"):
            continue
        try:
            kind, key, raw = line.split("\t")
            value = int(raw, 16)
        except ValueError as exc:
            raise IdRegistryError(f"ids.tsv:{number}: malformed row: {line!r}") from exc
        if kind not in registry:
            raise IdRegistryError(f"ids.tsv:{number}: unknown kind {kind!r}")
        if key in registry[kind]:
            raise IdRegistryError(f"ids.tsv:{number}: duplicate {kind} key {key!r}")
        if value in seen:
            raise IdRegistryError(f"ids.tsv:{number}: id 0x{value:X} already used by {seen[value]!r}")
        seen[value] = key
        registry[kind][key] = value
    return registry


ID_REGISTRY = _load_id_registry(read_resource_text("ids.tsv"))


def _assigned(kind: str, key: str) -> int:
    try:
        return ID_REGISTRY[kind][key]
    except KeyError:
        raise IdRegistryError(
            f"no network id assigned for {kind} {key!r}. Add a row to "
            f"worlds/bloodborne/ids.tsv; never reuse an id and never change an existing one."
        ) from None


ITEM_ID_BY_KEY = {item.key: _assigned("item", item.key) for item in SHUFFLABLE_ITEMS}
ITEM_NAME_TO_ID = {item.name: ITEM_ID_BY_KEY[item.key] for item in SHUFFLABLE_ITEMS}
ITEM_NAME_TO_ID[FILLER_ITEM_NAME] = _assigned("item", "blood_vial")
# Stable network ids exist for the full reviewed manifest (ids.tsv is
# append-only), including rows the bounded slice does not seed. Only slice
# locations enter the datapackage's name->id map.
LOCATION_ID_BY_KEY = {loc.key: _assigned("location", loc.key) for loc in MODEL.locations}
LOCATION_NAME_TO_ID = {
    loc.name: LOCATION_ID_BY_KEY[loc.key] for loc in ALL_NETWORK_LOCATIONS
}


def consumable_delivery_quantity(key: str, base_quantity: int, bonus: int) -> int:
    """Return the quantity a delivery of `key` carries under a flat `+bonus`.

    bb-archipelago#295. The bonus applies only to keys listed in the reviewed
    `CONSUMABLE_ITEM_KEYS` classification -- an unlisted or unreviewed key
    fails closed and keeps its authored quantity. The result is clamped to the
    good's own held-stack cap and to the grant contract's ceiling, so the seed
    never publishes a descriptor the client would refuse; a base quantity that
    already sits at or above the cap is never lowered.
    """
    if bonus <= 0 or key not in CONSUMABLE_ITEM_KEYS:
        return base_quantity
    cap = min(CONSUMABLE_STACK_CAPS[key], MAX_GRANT_QUANTITY)
    return max(base_quantity, min(base_quantity + bonus, cap))


def build_runtime_slot_data(
    item_keys: Iterable[str] | None = None,
    goal_location_key: str = GOAL_LOCATION_KEY,
    location_keys: Iterable[str] | None = None,
    consumable_quantity_bonus: int = 0,
) -> dict[str, Any]:
    """Return the address-free world/client contract for this seed.

    `item_keys` is the pool actually placed (the full validated pool by
    default, matching the option's default; the Yharnam slice set when the
    option is off). The client only ever receives bindings for items the
    seed can grant.

    AP ids are serialized as object keys because JSON has no integer-keyed
    objects.  The client validates and converts them back to signed 64-bit ids.
    """
    active_keys = FULL_POOL_ITEM_KEYS if item_keys is None else frozenset(item_keys)
    active_location_keys = (
        frozenset(location.key for location in NETWORK_LOCATIONS)
        if location_keys is None else frozenset(location_keys)
    )
    locations_by_key = {
        location.key: location for location in ALL_NETWORK_LOCATIONS
        if location.key in active_location_keys
    }
    items_by_key = {item.key: item for item in SHUFFLABLE_ITEMS if item.key in active_keys}
    active_item_bindings = {
        key: ITEM_BINDINGS[key] for key in items_by_key
    }
    active_location_bindings = {
        key: LOCATION_BINDINGS[key] for key in locations_by_key
    }
    quantities = {
        key: consumable_delivery_quantity(
            key, items_by_key[key].quantity, consumable_quantity_bonus)
        for key in active_item_bindings
    }
    for key, binding in active_item_bindings.items():
        validate_runtime_item_binding(key, binding, quantities[key])
    locations = {
        str(LOCATION_ID_BY_KEY[key]): {
            "event_flag": binding.event_flag,
            "vanilla_award_suppressed": locations_by_key[key].vanilla_award_suppressed,
        }
        for key, binding in active_location_bindings.items()
    }
    items = {
        str(ITEM_ID_BY_KEY[key]): {
            "normalized_item_id": binding.normalized_item_id,
            "raw_descriptor": binding.raw_descriptor,
            "item_category": binding.item_category,
            "descriptor_evidence": binding.descriptor_evidence,
            "quantity": quantities[key],
            "reinforcement_level": binding.reinforcement_level,
            "feed_effect": binding.feed_effect,
            "award_lot_id": binding.award_lot_id,
            "gemgen_id": binding.gemgen_id,
            "award_ack_flag": binding.award_ack_flag,
        }
        for key, binding in active_item_bindings.items()
    }
    items[str(ITEM_NAME_TO_ID[FILLER_ITEM_NAME])] = {
        "normalized_item_id": 0x400003E8,
        "raw_descriptor": 0xB00003E8,
        "item_category": 4,
        "descriptor_evidence": "goods_formula_observed",
        # The filler item is the Blood Vial, an eligible consumable, so it
        # takes the same flat bonus every other placed Vial-class item does.
        "quantity": consumable_delivery_quantity(
            "blood_vial", 1, consumable_quantity_bonus),
        "reinforcement_level": None,
        "feed_effect": "not_equippable",
    }
    suppression_required = any(
        row["vanilla_award_suppressed"] for row in locations.values()
    )
    return {
        "runtime_locations": locations,
        "runtime_items": items,
        "suppression": {
            "required": suppression_required,
            "manifest_format": SUPPRESSION_MANIFEST_FORMAT,
            "plan_sha256": SUPPRESSION_PLAN_SHA256,
        },
        "goal_location": LOCATION_ID_BY_KEY[goal_location_key],
        # Keep the singular field for clients predating the restored two-item
        # sustain bundle.  New clients prefer the list and grant both entries.
        "sustain_item": sustain_item_bindings()[1],
        "sustain_items": sustain_item_bindings(),
    }


def sustain_item_bindings() -> list[dict[str, Any]]:
    """The vial-and-bullet bundle the client grants after every check.

    The client used to hardcode this descriptor and shipped the wrong goods
    id (1100, the Antidote) for a day; publishing it here makes
    `runtime_bindings.py` the only source. Quantity is fixed at one.
    """
    return [
        {
            "normalized_item_id": binding.normalized_item_id,
            "raw_descriptor": binding.raw_descriptor,
            "item_category": binding.item_category,
            "descriptor_evidence": binding.descriptor_evidence,
            "quantity": 1,
        }
        for binding in (DELIVERY_FIXTURES["blood_vial"], ITEM_BINDINGS["quicksilver_bullets"])
    ]

try:
    from BaseClasses import (
        Item as APItem, ItemClassification, Location as APLocation, Region, Tutorial,
    )
    from Options import Choice, DefaultOnToggle, PerGameCommonOptions, Range, Toggle
    from worlds.AutoWorld import WebWorld, World
    from worlds.Files import APPlayerContainer
except ImportError:
    __all__ = ["MODEL"]
else:
    from dataclasses import dataclass

    class AutoUpgrade(Toggle):
        """Raise received weapons to the player's validated reinforcement target."""
        display_name = "Auto Upgrade Received Weapons"
        default = 0

    class AutoEquip(Toggle):
        """Equip received gear in deterministic Archipelago feed order."""
        display_name = "Auto Equip Received Gear"
        default = 0

    class DeathLink(Toggle):
        """Receive linked deaths from other players.

        On its own this is the receive half only, which is what the display
        name still says: your own deaths are not broadcast unless you also turn
        on DeathLink Send, which is experimental and off by default.
        """
        display_name = "DeathLink (Receive Only)"
        default = 0

    class DeathLinkSend(Toggle):
        """EXPERIMENTAL: also broadcast YOUR deaths to other players.

        Only partly validated live. Bloodborne has no death event flag, so the
        client infers a death from the player's HP reaching zero -- the same
        memory cell an incoming DeathLink already writes through. On
        2026-09-08 an ordinary player death was observed producing that edge
        and reaching the multiworld, so the basic path works. What is still
        unconfirmed is the other half: that nothing *else* produces the edge.
        Cutscene and fake-death deaths, quit-to-title, and loading screens have
        not been ruled out, so expect deaths reported for something that was
        not one; first-death grace and the amnesty cycle are likewise
        unobserved.
        Requires DeathLink; on its own this does nothing. Read
        docs/DEATHLINK-SEND-PROBE.md before turning it on.
        """
        display_name = "DeathLink Send (Experimental, Unvalidated)"
        default = 0

    class DeathLinkFirstDeathGrace(Toggle):
        """Forgive your very first death of the run outright.

        The first qualifying local death is not sent and does not count
        against DeathLink Amnesty, so your amnesty cadence starts fresh at your
        second death. Spent once per slot and remembered across reconnects and
        relaunches; incoming DeathLinks never consume it. Like DeathLink
        Amnesty, this only matters when DeathLink Send is on -- with sending
        off, nothing is ever broadcast and there is nothing to forgive.

        The grace itself has not been observed live. The 2026-09-08 playtest
        confirmed only that an ordinary death is detected and sent; no session
        has yet watched a first death be forgiven or the amnesty cycle turn.
        """
        display_name = "DeathLink First Death Grace"
        default = 0

    class DeathLinkAmnesty(Range):
        """Forgive this many qualifying local deaths before sending DeathLink.

        The counter resets after a DeathLink is sent. Incoming DeathLinks do
        not consume amnesty. This seed-owned setting only matters when
        DeathLink Send is on: with sending off nothing is ever broadcast, so
        there is nothing to forgive.
        """
        display_name = "DeathLink Amnesty (Local Deaths Forgiven per Cycle)"
        range_start = 0
        range_end = 255
        default = 0

    class FullItemPool(Toggle):
        """Place every validated item in the Yharnam slice, not only the slice items.

        The playable area is unchanged either way: the reduced pool still
        carries every key that gates a seeded region, so every seeded check
        stays reachable. Turning this off only shrinks the variety of what
        you find, not where you can go."""
        display_name = "Full Item Pool"
        default = 1

    class UncannyWeapons(Toggle):
        """Add the Uncanny variant of every weapon in your item pool.

        Uncanny weapons are normally locked behind Chalice dungeons. They are
        the same weapon with a different blood-gem slot layout, so a second
        find is a real build choice rather than a duplicate. They replace
        filler (Blood Vials and the like), never checks, so the seed keeps
        exactly as many items as it has locations."""
        display_name = "Uncanny Weapon Variants"
        default = 0

    class RandomizeArmor(Toggle):
        """Add each reviewed attire piece once to the general item pool.

        Armor replaces filler and does not create additional checks. This is
        opt-in while most category-1 delivery rows remain inferred; Old
        Hunters attire additionally requires the DLC option.
        """
        display_name = "Randomize Armor"
        default = 0

    class RandomizeStartingWeapons(Toggle):
        """Randomize the independent weapon and firearm choices in Hunter's Dream."""
        display_name = "Randomize Starting Weapons"
        default = 1

    class RemoveWeaponRequirements(Toggle):
        """Remove stat requirements from player weapons while preserving scaling."""
        display_name = "Remove Weapon Requirements"
        default = 1

    class RandomizeShops(Toggle):
        """Shuffle which hunter badge unlocks each ordinary Bath stock group.

        Prices, stock contents, NG-cycle copies, Insight shops, and Chalice
        shops are unchanged. This is opt-in because it deliberately changes
        familiar Bloodborne shop progression.
        """
        display_name = "Randomize Bath Messenger Shops"
        default = 0

    class RandomizeEnemyDrops(Choice):
        """Rewrite what ordinary enemies drop, without adding any checks.

        Balanced rebuilds every eligible enemy loot table from the safe
        repeatable consumable pool, reusing a vanilla drop-chance and quantity
        cadence so farm rates stay in vanilla range. Enemies whose vanilla
        table is empty can gain a drop, and some tables go empty, so the
        overall drop density stays near vanilla. Dropsanity does the same from
        a wider pool: consumables plus repeatable upgrade materials, Coldblood
        echo packets, and the blood-gem recipes vanilla enemies already drop.

        Enemy kills never become Archipelago checks. Equipment, Caryll runes,
        keys, badges, Blood Rock, and every acquisition-flagged one-time reward
        are excluded in both modes, and no vanilla loot table is edited.

        Live coverage so far is one observation: on 2026-09-08 a dropsanity
        seed dropped a rewritten item (a Delayed Rope Molotov, which only
        exists in the rewritten pool) from the first enemy killed. Balanced
        mode, blood gems and upgrade materials actually dropping, a second
        rewritten archetype, and an excluded flagged reward staying vanilla
        have all still to be seen in a game.
        """
        display_name = "Randomize Enemy Consumable Drops"
        option_off = 0
        option_balanced = 1
        option_dropsanity = 2
        default = 0

    class Goal(Choice):
        """Choose which of Bloodborne's three endings completes the seed.

        Submit to Gehrman ends after Mergo's Wet Nurse; refusing his offer
        requires defeating Gehrman; Moon Presence additionally requires any
        three of the four shuffled Third Umbilical Cords.
        """
        display_name = "Goal"
        option_submit_to_gehrman = 0
        option_refuse_gehrman = 1
        option_moon_presence = 2
        default = 2

        _display_labels = {
            0: "Submit to Gehrman (Mergo's Wet Nurse)",
            1: "Refuse Gehrman (Gehrman)",
            2: "Moon Presence (Three Umbilical Cords)",
        }

        @classmethod
        def get_option_name(cls, value: int) -> str:
            """Explain the completion trigger without changing YAML keys."""
            return cls._display_labels[value]

    class IncludeDLC(Toggle):
        """Include The Old Hunters regions, checks, and progression items."""
        display_name = "Include The Old Hunters DLC"
        default = 0

    class IncludeDLCGear(DefaultOnToggle):
        """Allow Old Hunters weapons and attire in the pool.

        This is independent of DLC world access: DLC gear can be received and
        used in a base-game route. Disable it to restrict equipment to the base
        game even when The Old Hunters locations are enabled.
        """
        display_name = "Include The Old Hunters Gear"

    class AlternateHypogeanGaolRoutes(Toggle):
        """Enable Snatcher abduction, Darkbeast Paarl, and the rear Old Yharnam gate.

        This intentionally permits nonstandard progression after the Blood
        Moon. It is off by default. Early abduction still requires defeating
        Blood-starved Beast and uses an authored Snatcher that enemy
        randomization is required to preserve.
        """
        display_name = "Alternate Hypogean Gaol Routes"
        default = 0

    class OneTimeEnemyChecks(Toggle):
        """Add checks for reviewed non-respawning hunters and unique enemies.

        Only encounters with a unique, durable, save-backed completion witness
        are eligible. Quest NPCs and composite fights remain excluded until
        their alternate outcomes can be represented safely.
        """
        display_name = "One-Time Hunter and Unique-Enemy Checks"
        default = 0

    class QuestlinesHoldProgression(Toggle):
        """Allow NPC questline badge awards to hold progression items.

        Off by default: the Crow Hunter Badge, Powder Keg Hunter Badge, Wheel
        Hunter Badge, and Vileblood Cainhurst Badge awards (Eileen, Djura,
        Alfred, and the Annalise oath) may still receive useful and filler
        items, just never a progression-classified one. This keeps a
        questline's completion from gating access to another player's
        progression behind an NPC quest that can be missed, failed, or
        killed off. Enable it to restore unrestricted placement on these
        checks.
        """
        display_name = "Questlines Can Hold Progression Items"
        default = 0

    class HemwickAccessGate(Toggle):
        """Put Hemwick Charnel Lane behind a shuffled Hemwick Access item.

        Off by default: the road to Hemwick opens as it does in the vanilla
        game once you reach the Grand Cathedral plaza, and no gate item is
        placed. Enable it to close the Cathedral Ward-Hemwick boundary fog
        until Hemwick Access is received, which puts Hemwick and the
        downstream Cainhurst checks behind an explicit Archipelago
        progression item. Turning it on adds one item to the pool and asks
        the launcher to build the Hemwick and Cathedral fog-gate event
        overlays; leaving it off produces the same build as before the
        option existed.
        """
        display_name = "Hemwick Access Gate"
        default = 0

    class ConsumableQuantityBonus(Range):
        """Add this many extra copies to every consumable item you find.

        A flat bonus, not a multiplier: at 2, a Blood Vial x1 arrives as 3 and
        Quicksilver Bullets x3 arrive as 5. Item names keep their authored
        base quantity ("Quicksilver Bullets x3" is a stable network name), and
        the bonus is applied when the seed hands the item over.

        Only the reviewed spendable consumables are eligible -- vials,
        bullets, cures, pellets, throwables, papers, and Coldblood. Weapons,
        attire, keys, badges, runes, blood gems, umbilical cords,
        one-per-game goods, and reinforcement materials are never affected. A
        bonused stack is capped by the good's own held-stack limit, so a Lead
        Elixir never exceeds 3 whatever this is set to.

        The one Vial and one Bullet the client grants after each check are a
        separate pickup-sustain award and are NOT changed by this option.
        This is seed-owned placement metadata, so changing it needs a new
        seed.
        """
        display_name = "Consumable Quantity Bonus"
        range_start = 0
        range_end = 20
        default = 0

    @dataclass
    class BloodborneOptions(PerGameCommonOptions):
        auto_upgrade: AutoUpgrade
        auto_equip: AutoEquip
        death_link: DeathLink
        death_link_send: DeathLinkSend
        death_link_first_death_grace: DeathLinkFirstDeathGrace
        death_link_amnesty: DeathLinkAmnesty
        full_item_pool: FullItemPool
        uncanny_weapons: UncannyWeapons
        randomize_armor: RandomizeArmor
        randomize_starting_weapons: RandomizeStartingWeapons
        remove_weapon_requirements: RemoveWeaponRequirements
        randomize_shops: RandomizeShops
        randomize_enemy_drops: RandomizeEnemyDrops
        goal: Goal
        include_dlc: IncludeDLC
        include_dlc_gear: IncludeDLCGear
        alternate_hypogean_gaol_routes: AlternateHypogeanGaolRoutes
        one_time_enemy_checks: OneTimeEnemyChecks
        questlines_hold_progression: QuestlinesHoldProgression
        hemwick_access_gate: HemwickAccessGate
        consumable_quantity_bonus: ConsumableQuantityBonus

    class BloodborneItem(APItem):
        game = GAME

    class BloodborneLocation(APLocation):
        game = GAME

    def _questline_item_rule(item) -> bool:
        """Accept useful/filler items on a questline award, reject progression."""
        return not item.advancement

    def _rule(rule: Rule, player: int):
        clauses = tuple(tuple(key for key in clause) for clause in rule.any_of)
        names = {item.key: item.name for item in MODEL.items}
        return lambda state: any(all(state.has(names[key], player) for key in clause) for clause in clauses)

    class BloodborneWeb(WebWorld):
        """The WebHost's view of this world.

        `docs/items_en.md` and `docs/locations_en.md` have linked each other and
        a setup page as `/tutorial/Bloodborne/...` since they were written, but
        with no WebWorld those links were 404s: Archipelago serves a doc only
        when a Tutorial entry names it. These three entries are what make the
        pages the docs already point at exist, and they give the apworld its own
        copy of the setup guide the site hosts at /bb/.
        """
        theme = "dirt"
        tutorials = [
            Tutorial(
                "Multiworld Setup Guide",
                "A guide to setting up Bloodborne for Archipelago multiworld games.",
                "English", "setup_en.md", "setup/en", ["4laric"],
            ),
            Tutorial(
                "Items", "The items this world shuffles, and how they are delivered.",
                "English", "items_en.md", "items/en", ["4laric"],
            ),
            Tutorial(
                "Locations", "Every check this world publishes, by region.",
                "English", "locations_en.md", "locations/en", ["4laric"],
            ),
        ]

    class BloodborneContainer(APPlayerContainer):
        """Wraps the bb-seed-request-v1 JSON as a real AP player container.

        Without this, generate_output's plain .bbseed.json write is invisible to
        WebHostLib.is_ap_player_container (worlds/Files.py) -- it checks for a
        zip with an archipelago.json manifest naming game+player, not a bare
        file on disk -- so the room page always said "No file to download for
        this game" regardless of which server hosted the room.
        """
        game: str = GAME
        patch_file_ending = ".bbseed"

        def __init__(self, request: dict[str, Any], out_base: str, output_directory: str,
                     player: int, player_name: str) -> None:
            self.request = request
            container_path = str(Path(output_directory) / f"{out_base}{self.patch_file_ending}")
            super().__init__(container_path, player, player_name)

        def write_contents(self, opened_zipfile) -> None:
            opened_zipfile.writestr(
                "seed.bbseed.json", json.dumps(self.request, indent=2) + "\n",
            )
            super().write_contents(opened_zipfile)

    class BloodborneWorld(World):
        game = GAME
        options_dataclass = BloodborneOptions
        options: BloodborneOptions
        item_name_to_id = ITEM_NAME_TO_ID
        location_name_to_id = LOCATION_NAME_TO_ID
        origin_region_name = "Menu"
        web = BloodborneWeb()

        def get_filler_item_name(self) -> str:
            """Archipelago's default picks a RANDOM name from item_name_to_id, and
            create_item classifies everything but the filler as progression — so
            without this the world hands out progression-classified keys as filler."""
            return FILLER_ITEM_NAME

        def create_item(self, name: str) -> BloodborneItem:
            if name == FILLER_ITEM_NAME:
                classification = ItemClassification.filler
            else:
                item = next(item for item in SHUFFLABLE_ITEMS if item.name == name)
                classification = {
                    ItemKind.PROGRESSION: ItemClassification.progression,
                    ItemKind.USEFUL: ItemClassification.useful,
                    ItemKind.FILLER: ItemClassification.filler,
                    ItemKind.TRAP: ItemClassification.trap,
                }[item.kind]
            return BloodborneItem(name, classification, ITEM_NAME_TO_ID[name], self.player)

        def create_regions(self) -> None:
            active_regions = set(SLICE_REGIONS)
            if self._alternate_gaol_enabled():
                active_regions |= ALTERNATE_GAOL_REGIONS
            if not self.options.include_dlc:
                active_regions -= DLC_REGIONS
            regions = {
                name: Region(name, self.player, self.multiworld)
                for name in (*SLICE_REGIONS, *sorted(ALTERNATE_GAOL_REGIONS))
                if name in active_regions
            }
            self.multiworld.regions.extend(regions.values())
            questlines_hold_progression = self._questlines_hold_progression_enabled()
            for data in self._active_locations():
                location = BloodborneLocation(self.player, data.name, LOCATION_ID_BY_KEY[data.key], regions[data.region])
                location.access_rule = _rule(data.rule, self.player)
                if not questlines_hold_progression and data.key in QUESTLINE_LOCATION_KEYS:
                    # Off by default: a questline badge award can be missed,
                    # failed, or the NPC killed off, so progression must not
                    # rely on reaching one. Useful/filler stay unrestricted.
                    location.item_rule = _questline_item_rule
                regions[data.region].locations.append(location)
                if data.locked_item:
                    # Boss defeated-events live on their own address-less
                    # event locations, mirroring the boss check's rule: the
                    # real check keeps a pool item, the event location feeds
                    # generation logic (Cathedral Ward behind Gascoigne).
                    event = next(item for item in EVENT_ITEMS if item.key == data.locked_item)
                    event_location = BloodborneLocation(self.player, event.name, None, regions[data.region])
                    event_location.access_rule = location.access_rule
                    event_location.place_locked_item(
                        BloodborneItem(event.name, ItemClassification.progression, None, self.player))
                    regions[data.region].locations.append(event_location)
            hemwick_gate = self._hemwick_access_gate_enabled()
            for data in SLICE_ENTRANCES:
                if data.name in DLC_ENTRANCE_NAMES and not self.options.include_dlc:
                    continue
                entrance = regions[data.source].create_exit(data.name)
                if data.name == HEMWICK_GATE_ENTRANCE_NAME and hemwick_gate:
                    # `data.py` authors the vanilla entrance and states the
                    # gated shape separately; the option decides which one
                    # applies, the way the alternate gaol routes decide which
                    # authored entrances exist at all.
                    entrance.access_rule = _rule(
                        HEMWICK_GATE_ENTRANCE_RULE, self.player)
                else:
                    entrance.access_rule = _rule(data.rule, self.player)
                entrance.connect(regions[data.target])
            if self._alternate_gaol_enabled():
                for data in MODEL.entrances:
                    if data.name not in ALTERNATE_GAOL_ENTRANCE_NAMES:
                        continue
                    entrance = regions[data.source].create_exit(data.name)
                    entrance.access_rule = _rule(data.rule, self.player)
                    entrance.connect(regions[data.target])

        def create_items(self) -> None:
            for key in sorted(STARTING_TOOL_KEYS):
                item = next(item for item in SHUFFLABLE_ITEMS if item.key == key)
                self.multiworld.push_precollected(self.create_item(item.name))
            self.multiworld.itempool.extend(
                self.create_item(name)
                for name in build_item_pool_names(
                    self._pool_item_keys(), f"{self.multiworld.seed_name}:{self.player}",
                    capacity=len(self._active_locations()),
                )
            )

        def _active_locations(self):
            return tuple(
                location for location in ALL_NETWORK_LOCATIONS
                if self.options.include_dlc or location.key not in DLC_LOCATION_KEYS
                if (self._alternate_gaol_enabled()
                    or location.key not in ALTERNATE_GAOL_LOCATION_KEYS)
                if (self._one_time_enemy_checks_enabled()
                    or location.key not in ONE_TIME_ENEMY_LOCATION_KEYS)
            )

        def _alternate_gaol_enabled(self) -> bool:
            # getattr keeps small unit-test world doubles and old generated
            # option objects fail-closed during the transition to this option.
            return bool(getattr(self.options, "alternate_hypogean_gaol_routes", False))

        def _one_time_enemy_checks_enabled(self) -> bool:
            # Fail closed for old generated option objects and small test doubles.
            return bool(getattr(self.options, "one_time_enemy_checks", False))

        def _hemwick_access_gate_enabled(self) -> bool:
            # Fail closed (no gate) for old generated option objects and small
            # test doubles: the default build has no Hemwick gate at all, so
            # a world that cannot answer must not ask the launcher to patch
            # events it will not know how to witness.
            return bool(getattr(self.options, "hemwick_access_gate", False))

        def _questlines_hold_progression_enabled(self) -> bool:
            # Fail closed (restrict) for old generated option objects and
            # small test doubles: default behaviour keeps progression off
            # questline awards.
            return bool(getattr(self.options, "questlines_hold_progression", False))

        def _consumable_quantity_bonus(self) -> int:
            # Fail closed (no bonus) for old generated option objects and
            # small test doubles, and never let a negative value through.
            return max(0, int(getattr(self.options, "consumable_quantity_bonus", 0)))

        def _pool_item_keys(self) -> frozenset[str]:
            base = FULL_POOL_ITEM_KEYS if self.options.full_item_pool else SLICE_ITEM_KEYS
            if self._hemwick_access_gate_enabled():
                # Opt-in, like the Uncanny variants: with the gate off the
                # road to Hemwick is unconditional, so the access item gates
                # nothing and must not consume a location slot.
                base |= HEMWICK_GATE_ITEM_KEYS
            if not self.options.include_dlc:
                # World access owns DLC progression and DLC-only consumables;
                # equipment has its own default-on pool policy below.
                base -= DLC_ITEM_KEYS - DLC_WEAPON_KEYS
            include_dlc_gear = bool(getattr(self.options, "include_dlc_gear", True))
            if not include_dlc_gear:
                base -= DLC_WEAPON_KEYS
            if bool(getattr(self.options, "randomize_armor", False)):
                armor = ATTIRE_ITEM_KEYS
                if not include_dlc_gear:
                    armor -= DLC_ATTIRE_ITEM_KEYS
                base |= armor
            if not self.options.uncanny_weapons:
                return base
            # One Uncanny variant per weapon this pool already places. A
            # weapon the pool does not carry gets no variant, so the option
            # never introduces an item whose base the seed cannot grant.
            return base | frozenset(
                uncanny for base_key, uncanny in UNCANNY_WEAPONS.items() if base_key in base
            )

        def set_rules(self) -> None:
            # Runtime completion is still authoritative: the client sends
            # CLIENT_GOAL when the debounced goal location flag is reported.
            # But the route to the Blood-starved Beast is no longer free --
            # Cathedral Ward, and therefore Old Yharnam, is behind the shuffled
            # Oedon Tomb Key. Leaving this unconditional would let fill bury the
            # key behind itself in a multiworld and call the seed complete.
            goal_name = next(location.name for location in ALL_NETWORK_LOCATIONS
                             if location.key == self._goal_location_key())
            self.multiworld.completion_condition[self.player] = (
                lambda state: state.can_reach_location(goal_name, self.player))

        def _goal_location_key(self) -> str:
            return GOAL_LOCATION_KEYS[int(self.options.goal)]

        def fill_slot_data(self) -> dict[str, Any]:
            seed = f"{self.multiworld.seed_name}:{self.player}"
            starting_weapons = (
                build_starting_weapon_choices(
                    seed, bool(getattr(self.options, "include_dlc_gear", True)))
                if self.options.randomize_starting_weapons else None
            )
            requirement_families = (
                build_weapon_requirement_families(bool(self.options.uncanny_weapons))
                if self.options.remove_weapon_requirements else None
            )
            shop_gate_permutation = (
                build_shop_gate_permutation(seed)
                if self.options.randomize_shops else None
            )
            enemy_drop_option = getattr(self.options, "randomize_enemy_drops", 0)
            enemy_drop_enabled = bool(enemy_drop_option)
            enemy_drop_mode = (
                "dropsanity" if int(enemy_drop_option) == 2 else "balanced"
            ) if enemy_drop_enabled else None
            enemy_drop_assignments = (
                build_enemy_drop_assignments(seed, enemy_drop_mode)
                if enemy_drop_enabled else None
            )
            from .insight_armor import build_insight_armor_suppression
            return {
                "insight_armor_suppression": build_insight_armor_suppression(self._pool_item_keys()),
                "version": 4,
                "world_version": WORLD_VERSION,
                "runtime_build": RUNTIME_BUILD,
                "auto_upgrade": bool(self.options.auto_upgrade),
                "auto_equip": bool(self.options.auto_equip),
                "death_link": bool(self.options.death_link),
                # bb-archipelago#78 / #383. Both default off, so a default
                # roll's slot data is what it always was plus two `false`s.
                "death_link_send": bool(self.options.death_link_send),
                "death_link_first_death_grace": bool(
                    self.options.death_link_first_death_grace
                ),
                "death_link_amnesty": int(self.options.death_link_amnesty),
                "full_item_pool": bool(self.options.full_item_pool),
                "randomize_armor": bool(getattr(self.options, "randomize_armor", False)),
                "randomize_starting_weapons": bool(self.options.randomize_starting_weapons),
                "starting_weapons": starting_weapons,
                "remove_weapon_requirements": bool(self.options.remove_weapon_requirements),
                "randomize_shops": bool(self.options.randomize_shops),
                "shop_gate_permutation": shop_gate_permutation,
                "randomize_enemy_drops": enemy_drop_enabled,
                "enemy_drop_mode": enemy_drop_mode,
                "enemy_drop_assignments": enemy_drop_assignments,
                # Marker the native writer branches on. Its absence means the
                # v1 whole-table permutation an older launcher already has in
                # flight; see docs/ENEMY-DROP-RANDOMIZATION.md.
                "enemy_drop_plan_format": (
                    ENEMY_DROP_PLAN_FORMAT if enemy_drop_enabled else None),
                "goal": self.options.goal.current_key,
                "include_dlc": bool(self.options.include_dlc),
                "include_dlc_gear": bool(getattr(self.options, "include_dlc_gear", True)),
                "alternate_hypogean_gaol_routes": bool(
                    self._alternate_gaol_enabled()),
                "one_time_enemy_checks": self._one_time_enemy_checks_enabled(),
                # `None` is the launcher's own "no gate" shape: it is what
                # skips the Hemwick event overlay entirely and keeps the
                # Cathedral event owning [12400760, 12401803, 12405710]. A
                # dict with `enabled: False` would be a second way to say the
                # same thing that every reader would have to learn.
                "hemwick_gate": ({
                    "enabled": True,
                    "access_flag": 12201898,
                    "cathedral_object": 2401995,
                    "cathedral_sfx": 2403995,
                    "hemwick_object": 2201999,
                    "hemwick_sfx": 2203999,
                } if self._hemwick_access_gate_enabled() else None),
                "hemwick_access_gate": self._hemwick_access_gate_enabled(),
                "questlines_hold_progression": self._questlines_hold_progression_enabled(),
                "consumable_quantity_bonus": self._consumable_quantity_bonus(),
                "weapon_requirement_families": requirement_families,
                "enemizer_seed": seed,
                "enemizer_rng_version": "slot-v2",
                "toast_placeholders": self._toast_placeholder_plan(),
                "category8_awards": {
                    str(ITEM_ID_BY_KEY[row.item_key]): {
                        "item_key": row.item_key,
                        "token_goods_id": row.token_goods_id,
                        "item_lot_id": row.item_lot_id,
                        "gemgen_id": row.gemgen_id,
                        "ack_flag": row.ack_flag,
                        "source_lot_id": row.source_lot_id,
                    }
                    for row in CATEGORY8_AWARDS
                    if row.item_key in self._pool_item_keys()
                },
                **build_runtime_slot_data(
                    self._pool_item_keys() | STARTING_TOOL_KEYS,
                    self._goal_location_key(),
                    (location.key for location in self._active_locations()),
                    self._consumable_quantity_bonus(),
                ),
            }

        def _toast_placeholder_plan(self) -> dict[str, Any]:
            placements = []
            important_mask = ItemClassification.progression | ItemClassification.useful
            for data in self._active_locations():
                binding = LOCATION_BINDINGS[data.key]
                if binding.item_lot_id is None:
                    continue
                placed = self.multiworld.get_location(data.name, self.player).item
                if placed is None:
                    continue
                placements.append(ToastPlacement(
                    location_key=data.key,
                    location_id=LOCATION_ID_BY_KEY[data.key],
                    item_lot_id=binding.item_lot_id,
                    item_name=placed.name,
                    recipient=self.multiworld.player_name[placed.player],
                    important=bool(placed.classification & important_mask),
                ))
            return build_toast_placeholder_plan(placements)

        def generate_output(self, output_directory: str) -> None:
            # The request file is the seed's identity document for the
            # launcher -- slot, player, world/runtime builds, and the
            # suppression plan hash all come from it -- so it is emitted for
            # every slot (#149). Whether
            # enemies are actually randomized is a launch-time decision;
            # `enemizer_seed` is one field of the identity, not its reason
            # to exist.
            request = {"format": "bb-seed-request-v1", **self.fill_slot_data(), "player": self.player,
                       "player_name": self.player_name}
            out_base = self.multiworld.get_out_file_name_base(self.player)
            path = Path(output_directory) / f"{out_base}.bbseed.json"
            path.write_text(json.dumps(request, indent=2) + "\n", encoding="utf-8")
            container = BloodborneContainer(
                request, out_base, output_directory, self.player, self.player_name,
            )
            container.write()

    __all__ = ["MODEL", "BloodborneWorld"]

    try:
        from worlds.LauncherComponents import Component, Type, components
        def _launch_client(*args: str) -> None:
            from .client import launch
            launch(*args)
        components.append(Component("Bloodborne Client", game_name=GAME, func=_launch_client,
                                    component_type=Type.CLIENT, supports_uri=True))
    except ImportError:
        pass
