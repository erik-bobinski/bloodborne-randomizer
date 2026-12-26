"""Run the enabled passes on an unpublished build and record exactly what they changed."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Callable, Mapping

from . import lanterns
from .arena_ground import apply_arena_ground
from .curtain import draw_curtains
from .effects import apply_effects
from .rules import Rules
from .shops import GOODS, item_names, shuffle_shops
from .spots import apply_spots, ready_to_move
from .starters import dress_origins, offer_weapons, open_menus
from .wanderers import give_drops

REPORT_NAME = "enhancements-report.json"
SPOILER_NAME = "shops-and-quests.json"
REPORT_FORMAT = "bb-standalone-enhancements-v1"
GAMEPARAM = "dvdroot_ps4/param/gameparam/gameparam.parambnd.dcx"


def _hashes(root: Path) -> dict[str, str]:
    folders = [root / "dvdroot_ps4" / name for name in ("param", "sfx", "chr", "event", "map")]
    return {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for folder in folders for path in sorted(folder.rglob("*")) if path.is_file()}


def _write(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8")


def apply_enhancements(
    stage: Path, *, rules: Rules, seed: str, gameparam: Path,
    item_plan: Mapping[str, Any] | None, enemy_plan: Mapping[str, Any] | None,
    item_text: Path | None, sfx: Mapping[str, Path], characters: Mapping[str, Path],
    spot_events: Mapping[str, Path], boss_plan: Mapping[str, Any] | None = None,
    log: Callable[[str], None] = lambda _line: None,
) -> dict[str, Any]:
    before, target = _hashes(stage), stage / GAMEPARAM
    report: dict[str, Any] = {"format": REPORT_FORMAT, "applied": True,
                              "rules": rules.record(), "shops": None, "effects": None,
                              "winter_lanterns": None, "spots": None, "arena_ground": None,
                              "wandering_nightmares": None, "curtains": None}
    spoilers: dict[str, Any] | None = None
    if item_plan is not None and rules.any_shuffle:
        if item_text is None:
            raise ValueError("shuffling shops requires the game's English item names")
        packed, shuffled = shuffle_shops(
            gameparam=target.read_bytes(), original_gameparam=gameparam.read_bytes(),
            item_text=item_text.read_bytes(), plan=item_plan, seed=seed, rules=rules)
        target.write_bytes(packed)
        report["shops"] = shuffled["counts"]
        spoilers = {"seed": seed, **shuffled}
        log("Shuffled {shop_rows} shop items, {quest_gifts} gifts and one-time drops, and {pickups} pickups; "
            "returned {armor_returned} pieces of armor".format(**shuffled["counts"]))
    offers = None
    if item_plan is not None and (rules.random_starting_weapons or rules.random_starting_clothes):
        if item_text is None:
            raise ValueError("a random start requires the game's English item names")
        dlc, text, start = bool(item_plan["options"]["include_dlc"]), item_text.read_bytes(), []
        if rules.random_starting_weapons:
            packed, offers, start = offer_weapons(
                target.read_bytes(), text, seed, dlc, rules.usable_starting_weapons)
            target.write_bytes(packed)
        if rules.random_starting_clothes:
            packed, clothes = dress_origins(target.read_bytes(), text, seed, dlc)
            target.write_bytes(packed)
            start = start + clothes
        spoilers = spoilers or {"seed": seed, "counts": {}, "placements": []}
        spoilers["placements"] = start + spoilers["placements"]
        log("Gave every origin a start of its own")
    if enemy_plan is not None:
        removed = rules.no_winter_lanterns
        if enemy_plan["options"]["no_winter_lanterns"] is not removed:
            raise ValueError("the enemy plan and the rules disagree about Winter Lanterns")
        frenzy = rules.winter_lantern_frenzy and not removed
        target.write_bytes(lanterns.patch_attacks(target.read_bytes(), frenzy))
        if frenzy:
            source = {name.lower(): path for name, path in characters.items()}["c2560.anibnd.dcx"]
            animations = stage / lanterns.ANIMATIONS
            animations.parent.mkdir(parents=True, exist_ok=True)
            animations.write_bytes(lanterns.patch_animations(source.read_bytes()))
        if removed:
            brain = stage / lanterns.BRAIN_MAP
            new_params, new_map = lanterns.give_stare_to_helper(target.read_bytes(), brain.read_bytes())
            target.write_bytes(new_params)
            brain.write_bytes(new_map)
        report["winter_lanterns"] = "removed" if removed else "frenzy" if frenzy else "calm"
        report["effects"] = apply_effects(
            plan=enemy_plan, gameparam=lanterns.patch_attacks(gameparam.read_bytes(), frenzy),
            sfx=sfx, characters=characters, stage=stage, log=log)
        # Adding bosses to the plan numbers the scaled copies anew.
        final = enemy_plan if boss_plan is None else boss_plan
        target.write_bytes(ready_to_move(target.read_bytes(), final["scaling"]))
        report["spots"] = apply_spots(stage, spot_events, enemy_plan)
        log("Adapted the scripts of {} enemy spots".format(
            sum(row["spots"] for row in report["spots"].values())))
        drops = give_drops(stage, target, enemy_plan, seed,
                           shuffled=item_plan is not None and rules.shuffle_quest_gifts)
        report["wandering_nightmares"] = len(drops)
        if spoilers is not None:
            names = item_names(item_text.read_bytes())
            spoilers["placements"] += [
                {"kind": "Enemy drop", "location": f"{drop['enemy']} ({drop['spot']})",
                 "item": names[GOODS, drop["item"]], "amount": drop["amount"],
                 "item_lots": drop["item_lots"]} for drop in drops]
    if spoilers is not None:
        _write(stage / SPOILER_NAME, spoilers)
    if boss_plan is not None:
        report["arena_ground"] = apply_arena_ground(stage, boss_plan)
        report["curtains"] = draw_curtains(stage, boss_plan)
    if offers is not None:
        open_menus(stage, spot_events, offers)
    after = _hashes(stage)
    report["files"] = [{"path": path, "sha256_before": before.get(path), "sha256": digest,
                        "size": (stage / path).stat().st_size}
                       for path, digest in sorted(after.items()) if before.get(path) != digest]
    _write(stage / REPORT_NAME, report)
    return report
