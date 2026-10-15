"""Write tests/fixtures/tracker-logic-cases.json, the tracker's parity fixture.

docs/SPEC-in-game-tracker.md, section 9. The Python reference evaluator
(`worlds.bloodborne.logic_graph.evaluate_tracker_logic`) produces each case's
expected answer. The clients repo's Rust evaluator consumes the same file, so
the two languages cannot drift on a reached region, an in-logic check or a
"needs" label.

    python tools/build_tracker_logic_cases.py          # rewrite the fixture
    python tools/build_tracker_logic_cases.py --check  # fail on any diff
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

FIXTURE = ROOT / "tests" / "fixtures" / "tracker-logic-cases.json"
FORMAT = "bb-tracker-logic-cases-v1"
SPHERE_SEED = "tracker-logic-fixture"


def _tables() -> dict[str, dict]:
    from worlds.bloodborne.logic_graph import GraphProfile, active_graph, tracker_logic

    return {
        # Every AP graph option on: DLC, alternate gaol, Hemwick gate, one-time enemies.
        "ap-all": tracker_logic(active_graph(GraphProfile(
            include_dlc=True, alternate_gaol=True, hemwick_gate=True,
            one_time_enemy_checks=True))),
        # A standalone plan's graph: no Hemwick gate, password granted natively.
        "standalone-dlc": tracker_logic(active_graph(GraphProfile(
            include_dlc=True, native_password=True)), standalone=True),
    }


def _location_id(key: str) -> str:
    from worlds.bloodborne import LOCATION_ID_BY_KEY

    return str(LOCATION_ID_BY_KEY[key])


def _named_cases() -> list[dict]:
    cord_123 = ["third_umbilical_cord_1", "third_umbilical_cord_2", "third_umbilical_cord_3"]
    return [
        {"name": "fresh character", "table": "ap-all", "held": [], "checked": []},
        {"name": "standalone fresh character", "table": "standalone-dlc", "held": [], "checked": []},
        {"name": "Gascoigne dead, no Oedon Tomb Key", "table": "ap-all",
         "held": [], "checked": [_location_id("boss_father_gascoigne")]},
        {"name": "Oedon Tomb Key, Gascoigne alive", "table": "ap-all",
         "held": ["oedon_tomb_key"], "checked": []},
        {"name": "Cathedral Ward open, Hemwick gated", "table": "ap-all",
         "held": ["oedon_tomb_key"], "checked": [_location_id("boss_father_gascoigne")]},
        {"name": "Cathedral Ward open, Hemwick Access held", "table": "ap-all",
         "held": ["oedon_tomb_key", "hemwick_access"],
         "checked": [_location_id("boss_father_gascoigne")]},
        {"name": "Cathedral Ward open, Hemwick ungated (standalone)", "table": "standalone-dlc",
         "held": ["oedon_tomb_key"], "checked": [_location_id("boss_father_gascoigne")]},
        {"name": "AP: Amelia dead does not grant the password", "table": "ap-all",
         "held": ["oedon_tomb_key"],
         "checked": [_location_id("boss_father_gascoigne"), _location_id("boss_vicar_amelia")]},
        {"name": "standalone: Amelia dead grants the password", "table": "standalone-dlc",
         "held": ["oedon_tomb_key"],
         "checked": [_location_id("boss_father_gascoigne"), _location_id("boss_vicar_amelia")]},
        {"name": "Moon Presence: Gehrman dead and two cords", "table": "ap-all",
         "held": cord_123[:2], "checked": [_location_id("boss_gehrman")]},
        {"name": "Moon Presence: Gehrman dead and three cords", "table": "ap-all",
         "held": cord_123, "checked": [_location_id("boss_gehrman")]},
        {"name": "Moon Presence: alternate three cords", "table": "ap-all",
         "held": ["third_umbilical_cord_2", "third_umbilical_cord_3", "third_umbilical_cord_4"],
         "checked": [_location_id("boss_gehrman")]},
        {"name": "DLC grasp: Eye of a Blood-drunk Hunter without the password", "table": "ap-all",
         "held": ["oedon_tomb_key", "eye_of_blood_drunk_hunter"],
         "checked": [_location_id("boss_father_gascoigne")]},
        {"name": "DLC grasp: password and Eye", "table": "ap-all",
         "held": ["oedon_tomb_key", "eye_of_blood_drunk_hunter", "forbidden_woods_password"],
         "checked": [_location_id("boss_father_gascoigne")]},
    ]


def _sphere_cases(tables: dict[str, dict]) -> list[dict]:
    """Play a standalone plan sphere by sphere: check everything in logic,
    receive what the plan put there, repeat until nothing new opens."""
    from tools.bb_standalone import StandaloneOptions, generate_plan
    from tools.bb_standalone.schema import GAMEPARAM_PATH, PARAMDEF_PATH
    from worlds.bloodborne.logic_graph import evaluate_tracker_logic

    plan = generate_plan(SPHERE_SEED, {GAMEPARAM_PATH: "0" * 64, PARAMDEF_PATH: "0" * 64},
                         StandaloneOptions(include_dlc=True))
    table = tables["standalone-dlc"]
    if plan["tracker_logic"] != table:
        raise SystemExit("the plan's tracker_logic is not the standalone-dlc table")
    holds = {_location_id(row["location_key"]): row["item_key"] for row in plan["placements"]}
    held: list[str] = []
    checked: list[str] = []
    cases = []
    for sphere in range(64):
        cases.append({"name": f"standalone sphere {sphere}", "table": "standalone-dlc",
                      "held": sorted(held), "checked": sorted(checked, key=int)})
        result = evaluate_tracker_logic(table, held=held, checked=checked)
        opened = result["in_logic"] + result["quest"]
        if not opened:
            return cases
        checked.extend(opened)
        held.extend(holds[location_id] for location_id in opened if location_id in holds)
    raise SystemExit("sphere replay did not settle")


def build() -> dict:
    from worlds.bloodborne.logic_graph import evaluate_tracker_logic

    tables = _tables()
    cases = _named_cases() + _sphere_cases(tables)
    for case in cases:
        case["expect"] = evaluate_tracker_logic(
            tables[case["table"]], held=case["held"], checked=case["checked"])
    return {"format": FORMAT, "tables": tables, "cases": cases}


def _compact(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _object(items: list[tuple[str, str]]) -> list[str]:
    """Already-rendered members, one per line."""
    return ["{", *(f"{_compact(key)}:{value}," for key, value in items[:-1]),
            *(f"{_compact(key)}:{value}" for key, value in items[-1:]), "}"]


def render(document: dict) -> str:
    # One table field, location row or case per line: reviewable diffs
    # without the half-megabyte an id-per-line indent costs.
    tables = []
    for name, table in sorted(document["tables"].items()):
        fields = []
        for field, value in sorted(table.items()):
            if field == "locations":
                rows = sorted(value.items(), key=lambda item: int(item[0]))
                value = "\n".join(_object([(key, _compact(row)) for key, row in rows]))
            else:
                value = _compact(value)
            fields.append((field, value))
        tables.append((name, "\n".join(_object(fields))))
    cases = "[\n" + ",\n".join(_compact(case) for case in document["cases"]) + "\n]"
    top = [("cases", cases), ("format", _compact(document["format"])),
           ("tables", "\n".join(_object(tables)))]
    return "\n".join(_object(top)) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="fail if the fixture is stale")
    args = parser.parse_args(argv)
    text = render(build())
    if args.check:
        current = FIXTURE.read_text(encoding="utf-8") if FIXTURE.exists() else ""
        if current != text:
            print(f"{FIXTURE.relative_to(ROOT)} is stale; run tools/build_tracker_logic_cases.py")
            return 1
        return 0
    FIXTURE.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {FIXTURE.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
