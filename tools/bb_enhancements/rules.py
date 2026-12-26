"""The player-adjustable rules, and their strict JSON form (``--rules FILE``)."""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any, Mapping

FORMAT = "bb-randomizer-rules-v1"
PRICE_MODES = ("souls", "item", "slot", "random")
# Models that stand in the world like enemies but are not enemies on their own: Queen Yharnam's
# quest and cutscene actors, the feelers a Celestial grows (a ball of hair without the Celestial),
# and the snake the Shadows of Yharnam summon (it waits underground).
PIECES = frozenset({"c3060", "c8070", "c2501", "c5033"})
_MODEL = re.compile(r"c\d{4}\Z")


def is_enemy(archetype: str) -> bool:
    """Whether ``model:npc:think:init``, a key of the tag table, can fight on its own."""
    model, _npc, think, _init = archetype.split(":")
    # Think ids 0 and 1 have no combat AI.
    return int(think) > 1 and model not in PIECES


@dataclass(frozen=True)
class Rules:
    # Shops and quest gifts
    shuffle_echo_shop: bool = True
    shuffle_insight_shop: bool = True
    shuffle_chalice_shops: bool = True    # the messengers and Patches in the Chalice Dungeons
    random_starting_weapons: bool = True  # what the messengers in the Hunter's Dream offer first
    usable_starting_weapons: bool = True  # only offer what the origin has the stats for
    random_starting_clothes: bool = True  # every origin wakes up in clothes of its own
    shuffle_quest_gifts: bool = True      # also what one-time enemies and hunters drop
    keep_basic_supplies: bool = True      # Blood Vials and Quicksilver Bullets stay for sale
    return_armor: bool = True             # put back the armor pickups the item plan drops
    extra_pickups: int = 90               # ordinary world pickups mixed into the pool
    shop_weapon_share: int = 75           # % chance an endless shop row prefers a weapon
    # souls: drawn by how late the slot opens; item: follows the item; slot: stays with the row
    price_mode: str = "souls"
    price_percent: int = 100
    # Enemies
    keep_snatcher: bool = True            # the Cathedral Ward Snatcher, a way into Yahar'gul
    winter_lantern_frenzy: bool = True    # as in the original game, wherever a Lantern ends up
    no_winter_lanterns: bool = False      # every one becomes another enemy
    excluded_models: tuple[str, ...] = () # never placed; their own spots go to other enemies
    max_size_up: int = 1
    max_size_down: int = 3
    preserve_locomotion: bool = False
    normalize_scaling: bool = True

    def __post_init__(self) -> None:
        for field in fields(self):
            value, default = getattr(self, field.name), field.default
            if type(value) is not type(default):
                raise ValueError(f"rule {field.name} must be {type(default).__name__}")
        for name, low, high in (("extra_pickups", 0, 300), ("shop_weapon_share", 0, 100),
                                ("price_percent", 1, 1000),
                                ("max_size_up", 0, 5), ("max_size_down", 0, 5)):
            if not low <= getattr(self, name) <= high:
                raise ValueError(f"rule {name} must be between {low} and {high}")
        if self.price_mode not in PRICE_MODES:
            raise ValueError(f"rule price_mode must be one of {', '.join(PRICE_MODES)}")
        models = self.excluded_models
        if (not all(isinstance(m, str) and _MODEL.fullmatch(m) for m in models)
                or list(models) != sorted(set(models))):
            raise ValueError("rule excluded_models must be sorted, unique model names like c3060")

    @property
    def any_shuffle(self) -> bool:
        return (self.shuffle_echo_shop or self.shuffle_insight_shop or self.shuffle_chalice_shops
                or self.shuffle_quest_gifts)

    @property
    def uses_item_names(self) -> bool:
        return self.any_shuffle or self.random_starting_weapons or self.random_starting_clothes

    def record(self) -> dict[str, Any]:
        return {**asdict(self), "excluded_models": list(self.excluded_models)}

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "Rules":
        known = {field.name for field in fields(cls)}
        unknown = sorted(set(value) - known)
        if unknown:
            raise ValueError("unknown rules: " + ", ".join(unknown))
        data = dict(value)
        if "excluded_models" in data:
            if not isinstance(data["excluded_models"], (list, tuple)):
                raise ValueError("rule excluded_models must be a list")
            data["excluded_models"] = tuple(sorted(set(data["excluded_models"])))
        return cls(**data)


def load_rules(path: Path) -> Rules:
    try:
        document = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as error:
        raise ValueError(f"cannot read the rules file: {error}") from error
    if not isinstance(document, dict) or document.get("format") != FORMAT:
        raise ValueError(f"the rules file must be a JSON object with format {FORMAT}")
    rules = document.get("rules")
    if set(document) - {"format", "rules"} or not isinstance(rules, dict):
        raise ValueError("the rules file must contain only format and rules")
    return Rules.from_mapping(rules)


def dump_rules(rules: Rules) -> str:
    return json.dumps({"format": FORMAT, "rules": rules.record()}, indent=2) + "\n"
