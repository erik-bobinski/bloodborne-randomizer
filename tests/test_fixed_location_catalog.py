from __future__ import annotations

import csv
import unittest
from pathlib import Path

from worlds.bloodborne import (
    LOCATION_ID_BY_KEY,
    SUPPRESSION_MANIFEST_FORMAT,
    SUPPRESSION_PLAN_SHA256,
    build_runtime_slot_data,
)
from worlds.bloodborne.fixed_locations import FIXED_LOCATIONS
from worlds.bloodborne.fixed_locations import VANILLA_ONLY_CARYLL_RUNE_PARAMS


ROOT = Path(__file__).resolve().parents[1]


def rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


# Hunter's Nightmare pairs a numbered retail corpse with a "TGS" corpse at the
# same MSB coordinates in nine places. They are not the NG-cycle replacement
# class that review finding W5 removed -- their event names carry no
# replacement suffix and their awards differ -- so removing them would be a
# guess, not a fix. They are listed here so the collision test stays a real
# guard: a new pair has to be added deliberately, with a reason, rather than
# slipping in silently. Whether the TGS lots ever fire in a retail first cycle
# is an open research question; see review finding W5.
KNOWN_SHARED_CORPSES = frozenset({
    frozenset({"fixed_hunters_nightmare_lot_3400420", "fixed_hunters_nightmare_lot_3401130"}),
    frozenset({"fixed_hunters_nightmare_lot_3400430", "fixed_hunters_nightmare_lot_3401010"}),
    frozenset({"fixed_hunters_nightmare_lot_3400440", "fixed_hunters_nightmare_lot_3401020"}),
    frozenset({"fixed_hunters_nightmare_lot_3400450", "fixed_hunters_nightmare_lot_3401080"}),
    frozenset({"fixed_hunters_nightmare_lot_3400460", "fixed_hunters_nightmare_lot_3401100"}),
    frozenset({"fixed_hunters_nightmare_lot_3400470", "fixed_hunters_nightmare_lot_3401110"}),
    frozenset({"fixed_hunters_nightmare_lot_3400480", "fixed_hunters_nightmare_lot_3401060"}),
    frozenset({"fixed_hunters_nightmare_lot_3400490", "fixed_hunters_nightmare_lot_3401070"}),
    frozenset({"fixed_hunters_nightmare_lot_3400500", "fixed_hunters_nightmare_lot_3401050"}),
})


class FixedLocationCatalogTests(unittest.TestCase):
    def test_fixed_caryll_runes_are_named_seeded_and_suppressed(self):
        from tools.build_fixed_location_slice import VANILLA_ONLY_CARYLL_RUNE_PARAMS as BUILDER_RUNES
        from worlds.bloodborne import NETWORK_LOCATIONS

        self.assertEqual(VANILLA_ONLY_CARYLL_RUNE_PARAMS, BUILDER_RUNES)
        runes = [
            row for row in FIXED_LOCATIONS
            if row.item_category == 8
            and row.item_id in VANILLA_ONLY_CARYLL_RUNE_PARAMS
        ]
        self.assertEqual(22, len(runes))
        self.assertEqual(
            VANILLA_ONLY_CARYLL_RUNE_PARAMS,
            {row.item_id for row in runes},
        )
        seeded = {location.key for location in NETWORK_LOCATIONS}
        for rune in runes:
            with self.subTest(param=rune.item_id, location=rune.key):
                self.assertNotIn("Blood Gem", rune.name)
                self.assertTrue(rune.vanilla_award_suppressed)
                self.assertIn(rune.key, seeded)

    def test_genuine_category_eight_gems_remain_seeded_checks(self):
        from worlds.bloodborne import NETWORK_LOCATIONS

        genuine_gems = [
            row for row in FIXED_LOCATIONS
            if row.item_category == 8
            and row.item_id not in VANILLA_ONLY_CARYLL_RUNE_PARAMS
        ]
        self.assertEqual(36, len(genuine_gems))
        seeded = {location.key for location in NETWORK_LOCATIONS}
        for gem in genuine_gems:
            with self.subTest(param=gem.item_id, location=gem.key):
                self.assertIn(gem.key, seeded)
                self.assertTrue(gem.vanilla_award_suppressed)

    def test_selected_rows_are_exact_catalog_rows_with_item_evidence(self):
        catalog = {
            int(row["location_flag"]): row
            for row in rows(ROOT / "research/catalog/fixed_location_catalog.tsv")
        }
        items = rows(ROOT / "research/catalog/fixed_location_items.tsv")
        event_refs = rows(ROOT / "research/joined/fixed_location_event_refs.tsv")

        from tools.build_fixed_location_slice import SLICE_MAPS

        seen_maps = set()
        for selected in FIXED_LOCATIONS:
            source = catalog[selected.event_flag]
            self.assertIn(source["canonical_map"], SLICE_MAPS)
            seen_maps.add(source["canonical_map"])
            self.assertIn(str(selected.item_lot_id), source["item_lot_ids"].split(";"))
            self.assertEqual(selected.classification, source["classification"])
            self.assertEqual(selected.source_ref, source["map_variants"])
            self.assertTrue(any(
                row["location_flag"] == str(selected.event_flag)
                and row["item_lot_id"] == str(selected.item_lot_id)
                and row["category"] == str(selected.item_category)
                and row["item_param_id"] == str(selected.item_id)
                for row in items
            ))
            self.assertTrue(any(
                row["acquisition_flag"] == str(selected.event_flag)
                and row["item_lot_id"] == str(selected.item_lot_id)
                for row in event_refs
            ))
        # Witness: the loop above covered every slice map, not just the first.
        self.assertEqual(seen_maps, set(SLICE_MAPS))

    def test_canary_is_the_live_validated_bullet_lot(self):
        canary = next(
            row for row in FIXED_LOCATIONS
            if row.key == "fixed_iosefka_courtyard_bullets"
        )
        self.assertEqual(2410800, canary.item_lot_id)
        self.assertEqual(52410800, canary.event_flag)
        self.assertTrue(canary.vanilla_award_suppressed)

    def test_every_seeded_map_contributes_checks(self):
        from collections import Counter
        counts = Counter(row.region for row in FIXED_LOCATIONS)
        self.assertEqual(counts["Cathedral Ward"], 61)   # 59 m24_00 + the two Oedon strip rows
        self.assertEqual(counts["Old Yharnam"], 54)
        self.assertEqual(counts["Central Yharnam"], 47)
        self.assertEqual(counts["Iosefka's Clinic"], 2)
        self.assertEqual(counts["Hemwick Charnel Lane"], 32)
        self.assertEqual(counts["Castle Cainhurst"], 26)
        self.assertEqual(counts["Upper Cathedral Ward"], 19)

    def test_manifest_is_the_complete_first_cycle_map_slice(self):
        from tools.build_fixed_location_slice import (
            EXCLUDED_FLAGS,
            REPLACEMENT_FLAGS,
            build_rows,
        )

        # Base game, queue-jumped Frontier, and all three DLC maps.
        self.assertEqual(627, len(FIXED_LOCATIONS))
        self.assertEqual(
            [row.__dict__ for row in FIXED_LOCATIONS],
            [
                {
                    "key": row["key"],
                    "name": row["name"],
                    "region": row["region"],
                    "event_flag": int(row["location_flag"]),
                    "item_lot_id": int(row["item_lot_id"]),
                    "item_category": int(row["item_category"]),
                    "item_id": int(row["item_id"]),
                    "classification": row["classification"],
                    "source_kind": row["source_kind"],
                    "source_ref": row["source_ref"],
                    "vanilla_award_suppressed": row["vanilla_award_suppressed"] == "True",
                }
                for row in build_rows(ROOT)
            ],
        )
        selected_flags = {row.event_flag for row in FIXED_LOCATIONS}
        self.assertTrue(selected_flags.isdisjoint(REPLACEMENT_FLAGS))
        # Every replacement collapses onto a row that is either shipped here or
        # deliberately excluded (52400480 ships from data.py under its own key).
        self.assertTrue(set(REPLACEMENT_FLAGS.values()) <= selected_flags | set(EXCLUDED_FLAGS))

    def test_every_selected_location_has_a_stable_id_and_wire_binding(self):
        from worlds.bloodborne import NETWORK_LOCATIONS
        slot_data = build_runtime_slot_data()
        wire = slot_data["runtime_locations"]
        seeded = {location.key for location in NETWORK_LOCATIONS}
        ids = []
        for location in FIXED_LOCATIONS:
            ap_id = LOCATION_ID_BY_KEY[location.key]
            ids.append(ap_id)
            # Rows the bounded slice does not seed (today: the clinic
            # back-yard pair, #124) keep their permanent id but get no wire
            # binding — the client only tracks flags for checks in the seed.
            if location.key not in seeded:
                continue
            self.assertEqual(location.event_flag, wire[str(ap_id)]["event_flag"])
            self.assertEqual(
                location.vanilla_award_suppressed,
                wire[str(ap_id)]["vanilla_award_suppressed"],
            )
            self.assertEqual(location.region, wire[str(ap_id)]["region"])
        self.assertEqual(len(ids), len(set(ids)))

    def test_every_wire_location_names_an_active_logic_region(self):
        from worlds.bloodborne.data import ALTERNATE_GAOL_REGIONS, SLICE_REGIONS
        regions = set(SLICE_REGIONS) | set(ALTERNATE_GAOL_REGIONS)
        wire = build_runtime_slot_data()["runtime_locations"]
        self.assertTrue(wire)
        for raw_id, row in wire.items():
            self.assertIn(row["region"], regions, raw_id)

    def test_selected_location_names_and_flags_are_unique(self):
        self.assertEqual(len(FIXED_LOCATIONS), len({row.name for row in FIXED_LOCATIONS}))
        self.assertEqual(len(FIXED_LOCATIONS), len({row.event_flag for row in FIXED_LOCATIONS}))

    def test_no_two_seeded_fixed_locations_share_one_corpse(self):
        """Review finding W5: 16 NG+ replacement lots were seeded checks.

        Each of them sat at the exact MSB coordinates of a first-cycle row that
        the slice also seeds. In a first playthrough the corpse fires the
        first-cycle lot, so the replacement flag never sets and its check can
        never be sent -- and Archipelago is free to put another player's
        progression item there, because the row carries no access rule. A
        seeded corpse must therefore back exactly one seeded check.
        """
        from worlds.bloodborne.data import SLICE_LOCATION_KEYS

        catalog = rows(ROOT / "research" / "catalog" / "fixed_location_catalog.tsv")
        place_by_flag = {
            int(row["location_flag"]): (row["canonical_map"], row["coordinates"])
            for row in catalog
        }
        seeded_by_place: dict[tuple[str, str], list[str]] = {}
        for location in FIXED_LOCATIONS:
            if location.key not in SLICE_LOCATION_KEYS:
                continue
            place = place_by_flag.get(location.event_flag)
            if place is None or not place[1]:
                continue
            seeded_by_place.setdefault(place, []).append(location.key)
        self.assertGreater(len(seeded_by_place), 400)
        for place, keys in sorted(seeded_by_place.items()):
            if frozenset(keys) in KNOWN_SHARED_CORPSES:
                continue
            self.assertEqual(
                1, len(keys),
                f"{place[0]} {place[1]} backs more than one seeded check: {sorted(keys)}")

    def test_every_catalog_replacement_lot_is_kept_out_of_the_seeded_manifest(self):
        """Review finding W5: the collapse rule must cover all 26 replacement rows.

        The catalog marks an NG-cycle replacement lot by suffixing its event
        name with the Japanese for "for replacement". The builder's
        REPLACEMENT_FLAGS table listed 9 of the 26; the rest are excluded by
        data.SLICE_EXCLUDED_FIXED_KEYS. Either route is fine, but no such row
        may end up as a seeded check.
        """
        from worlds.bloodborne.data import SLICE_LOCATION_KEYS

        catalog = rows(ROOT / "research" / "catalog" / "fixed_location_catalog.tsv")
        replacements = [
            int(row["location_flag"]) for row in catalog
            if "差し替え" in (row["event_names"] or "")
        ]
        self.assertEqual(26, len(replacements))
        seeded_flags = {
            location.event_flag for location in FIXED_LOCATIONS
            if location.key in SLICE_LOCATION_KEYS
        }
        for flag in sorted(replacements):
            self.assertNotIn(
                flag, seeded_flags,
                f"replacement lot {flag} is seeded as an ordinary check")

    def test_suppression_claim_has_a_seed_owned_install_witness_contract(self):
        slot_data = build_runtime_slot_data()
        requirement = slot_data["suppression"]
        self.assertEqual(requirement["manifest_format"], SUPPRESSION_MANIFEST_FORMAT)
        self.assertEqual(requirement["plan_sha256"], SUPPRESSION_PLAN_SHA256)
        self.assertRegex(requirement["plan_sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(
            requirement["required"],
            any(
                row["vanilla_award_suppressed"]
                for row in slot_data["runtime_locations"].values()
            ),
        )


if __name__ == "__main__":
    unittest.main()
