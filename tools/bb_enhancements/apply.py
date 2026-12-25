"""Run the enabled passes on an unpublished build and record exactly what they changed."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Callable, Mapping

from . import lanterns
from .effects import apply_effects
from .rules import Rules
from .shops import shuffle_shops

REPORT_NAME = "enhancements-report.json"
SPOILER_NAME = "shops-and-quests.json"
REPORT_FORMAT = "bb-standalone-enhancements-v1"
GAMEPARAM = "dvdroot_ps4/param/gameparam/gameparam.parambnd.dcx"


def _hashes(root: Path) -> dict[str, str]:
    folders = [root / "dvdroot_ps4" / name for name in ("param", "sfx", "chr", "event")]
    return {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for folder in folders for path in sorted(folder.rglob("*")) if path.is_file()}


def _write(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8")


def apply_enhancements(
    stage: Path, *, rules: Rules, seed: str, gameparam: Path,
    item_plan: Mapping[str, Any] | None, enemy_plan: Mapping[str, Any] | None,
    item_text: Path | None, sfx: Mapping[str, Path], characters: Mapping[str, Path],
    lantern_event: Path | None = None, log: Callable[[str], None] = lambda _line: None,
) -> dict[str, Any]:
    """``lantern_event`` is Fishing Hamlet's original script, unless the boss writer edits it."""
    before, target = _hashes(stage), stage / GAMEPARAM
    report: dict[str, Any] = {"format": REPORT_FORMAT, "applied": True,
                              "rules": rules.record(), "shops": None, "effects": None,
                              "winter_lanterns": None}
    if item_plan is not None and rules.any_shuffle:
        if item_text is None:
            raise ValueError("shuffling shops requires the game's English item names")
        packed, shuffled = shuffle_shops(
            gameparam=target.read_bytes(), original_gameparam=gameparam.read_bytes(),
            item_text=item_text.read_bytes(), plan=item_plan, seed=seed, rules=rules)
        target.write_bytes(packed)
        report["shops"] = shuffled["counts"]
        _write(stage / SPOILER_NAME, {"seed": seed, **shuffled})
        log("Shuffled {shop_rows} shop items, {quest_gifts} gifts and one-time drops, and {pickups} pickups; "
            "returned {armor_returned} pieces of armor".format(**shuffled["counts"]))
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
        if removed and lantern_event is not None:
            event = stage / lanterns.FISHING_HAMLET_EVENTS
            event.parent.mkdir(parents=True, exist_ok=True)
            event.write_bytes(lanterns.release_fishing_hamlet_lanterns(lantern_event.read_bytes()))
        report["winter_lanterns"] = "removed" if removed else "frenzy" if frenzy else "calm"
        report["effects"] = apply_effects(
            plan=enemy_plan, gameparam=lanterns.patch_attacks(gameparam.read_bytes(), frenzy),
            sfx=sfx, characters=characters, stage=stage, log=log)
    after = _hashes(stage)
    report["files"] = [{"path": path, "sha256_before": before.get(path), "sha256": digest,
                        "size": (stage / path).stat().st_size}
                       for path, digest in sorted(after.items()) if before.get(path) != digest]
    _write(stage / REPORT_NAME, report)
    return report
