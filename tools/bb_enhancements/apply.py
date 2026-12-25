"""Run the enabled passes on an unpublished build and record exactly what they changed."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Callable, Mapping

from .effects import apply_effects
from .rules import Rules
from .shops import shuffle_shops

REPORT_NAME = "enhancements-report.json"
SPOILER_NAME = "shops-and-quests.json"
REPORT_FORMAT = "bb-standalone-enhancements-v1"
GAMEPARAM = "dvdroot_ps4/param/gameparam/gameparam.parambnd.dcx"


def _hashes(root: Path) -> dict[str, str]:
    folders = [root / "dvdroot_ps4/param", root / "dvdroot_ps4/sfx"]
    return {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for folder in folders for path in sorted(folder.rglob("*")) if path.is_file()}


def _write(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8")


def apply_enhancements(
    stage: Path, *, rules: Rules, seed: str, gameparam: Path,
    item_plan: Mapping[str, Any] | None, enemy_plan: Mapping[str, Any] | None,
    item_text: Path | None, sfx: Mapping[str, Path], characters: Mapping[str, Path],
    log: Callable[[str], None] = lambda _line: None,
) -> dict[str, Any]:
    before = _hashes(stage)
    report: dict[str, Any] = {"format": REPORT_FORMAT, "applied": True,
                              "rules": rules.record(), "shops": None, "effects": None}
    if item_plan is not None and rules.any_shuffle:
        if item_text is None:
            raise ValueError("shuffling shops requires the game's English item names")
        target = stage / GAMEPARAM
        packed, shuffled = shuffle_shops(
            gameparam=target.read_bytes(), original_gameparam=gameparam.read_bytes(),
            item_text=item_text.read_bytes(), plan=item_plan, seed=seed, rules=rules)
        target.write_bytes(packed)
        report["shops"] = shuffled["counts"]
        _write(stage / SPOILER_NAME, {"seed": seed, **shuffled})
        log("Shuffled {shop_rows} shop items, {quest_gifts} gifts and one-time drops, and {pickups} pickups; "
            "returned {armor_returned} pieces of armor".format(**shuffled["counts"]))
    if enemy_plan is not None and rules.effects != "off":
        report["effects"] = apply_effects(
            plan=enemy_plan, gameparam=gameparam.read_bytes(), sfx=sfx, characters=characters,
            stage=stage, rules=rules, log=log)
    after = _hashes(stage)
    report["files"] = [{"path": path, "sha256_before": before.get(path), "sha256": digest,
                        "size": (stage / path).stat().st_size}
                       for path, digest in sorted(after.items()) if before.get(path) != digest]
    _write(stage / REPORT_NAME, report)
    return report
