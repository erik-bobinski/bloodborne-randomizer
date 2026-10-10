from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import json

from bb_launcher.core import (
    CATHEDRAL_EVENT_PATH,
    COMMON_EVENT_PATH,
    HEMWICK_EVENT_PATH,
    SUPPRESSION_CHECK_PLAN,
    SUPPRESSION_CHECK_SOURCE,
    SUPPRESSION_OVERRIDE_KNOB,
    GameInstall,
    ValidationError,
)
from bb_launcher.workflow import (
    LEGACY_REQUEST_FORMAT,
    REQUEST_FORMAT,
    _request_identity,
    _source_hashes,
    _validate_suppression,
    enemy_map_sources,
)

from test_launcher_doctor import PLAN_HASH, DoctorFixture


class LauncherWorkflowTests(unittest.TestCase):
    def test_source_hash_mismatch_names_the_installed_path(self):
        # bb-archipelago#104: the opaque "does not match the installed game"
        # cost a full build cycle; the error must name the file it hashed.
        with tempfile.TemporaryDirectory() as tmp:
            fixture = DoctorFixture(Path(tmp))
            fixture.gameparam.write_bytes(b"modified after the binder was built")
            install = GameInstall.from_root(fixture.root / "game")
            with self.assertRaises(ValidationError) as raised:
                _validate_suppression(
                    install, fixture.binder, fixture.manifest_path, PLAN_HASH
                )
            message = str(raised.exception)
            self.assertIn(str(fixture.gameparam), message)
            self.assertIn("clear both parameter override fields", message)


class EnemyMapSourceTests(unittest.TestCase):
    def test_patch_map_wins_while_base_only_maps_remain_available(self):
        with tempfile.TemporaryDirectory() as tmp:
            install = GameInstall.from_root(DoctorFixture(Path(tmp)).root / "game")
            base = install.base / "dvdroot_ps4/map/MapStudio"
            patch = install.patch / "dvdroot_ps4/map/MapStudio"
            base.mkdir(parents=True, exist_ok=True)
            patch.mkdir(parents=True, exist_ok=True)
            (base / "m24_01_00_00.msb.dcx").write_bytes(b"base cleric")
            (base / "m35_00_00_00.msb.dcx").write_bytes(b"base maria")
            (patch / "m24_01_00_00.msb.dcx").write_bytes(b"patch cleric")
            sources = enemy_map_sources(install, None)
            self.assertTrue({"m24_01_00_00.msb.dcx", "m35_00_00_00.msb.dcx"}.issubset(sources))
            self.assertEqual(b"patch cleric", sources["m24_01_00_00.msb.dcx"].read_bytes())
            self.assertEqual(b"base maria", sources["m35_00_00_00.msb.dcx"].read_bytes())


class SuppressionMismatchOverrideTests(unittest.TestCase):
    """bb-archipelago#183: the operator escape hatch over binder hash skew.

    The default half of each pair is the control: without the knob the refusal
    must be exactly the one this code has always raised.
    """

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.fixture = DoctorFixture(Path(self.temporary.name))
        self.install = GameInstall.from_root(self.fixture.root / "game")

    def tearDown(self):
        self.temporary.cleanup()

    def validate(self, plan_hash: str = PLAN_HASH, **kwargs):
        lines: list[str] = []
        result = _validate_suppression(
            self.install,
            self.fixture.binder,
            self.fixture.manifest_path,
            plan_hash,
            progress=lines.append,
            **kwargs,
        )
        return result, lines

    def skew_the_plan(self) -> str:
        wrong = "b" * 64
        self.assertNotEqual(wrong, PLAN_HASH)
        return wrong

    def test_plan_hash_skew_still_refuses_without_the_knob(self):
        with self.assertRaises(ValidationError) as raised:
            self.validate(self.skew_the_plan())
        self.assertEqual(
            "suppression build plan hash does not match the AP seed",
            str(raised.exception),
        )

    def test_plan_hash_skew_passes_under_the_knob_with_one_loud_line(self):
        result, lines = self.validate(self.skew_the_plan(), allow_mismatch=True)
        self.assertEqual((SUPPRESSION_CHECK_PLAN,), result.bypassed)
        self.assertEqual(1, len(lines))
        self.assertIn(SUPPRESSION_OVERRIDE_KNOB, lines[0])
        self.assertIn(SUPPRESSION_CHECK_PLAN, lines[0])
        self.assertIn("BYPASSED", lines[0])
        # expected-vs-found, both named, both truncated the same way
        self.assertIn(f"expected {'b' * 12}...", lines[0])
        self.assertIn(f"found {PLAN_HASH[:12]}...", lines[0])
        self.assertEqual(lines[0], lines[0].encode("ascii").decode("ascii"))

    def test_source_hash_skew_still_refuses_without_the_knob(self):
        self.fixture.gameparam.write_bytes(b"an install one re-copy behind")
        with self.assertRaises(ValidationError) as raised:
            self.validate()
        self.assertIn("does not match the installed game", str(raised.exception))

    def test_source_hash_skew_passes_under_the_knob_naming_the_installed_file(self):
        self.fixture.gameparam.write_bytes(b"an install one re-copy behind")
        result, lines = self.validate(allow_mismatch=True)
        self.assertEqual((SUPPRESSION_CHECK_SOURCE,), result.bypassed)
        self.assertEqual(1, len(lines))
        self.assertIn(SUPPRESSION_CHECK_SOURCE, lines[0])
        self.assertIn(str(self.fixture.gameparam), lines[0])

    def test_both_skews_at_once_emit_one_line_each(self):
        self.fixture.gameparam.write_bytes(b"an install one re-copy behind")
        result, lines = self.validate(self.skew_the_plan(), allow_mismatch=True)
        self.assertEqual(
            (SUPPRESSION_CHECK_PLAN, SUPPRESSION_CHECK_SOURCE), result.bypassed
        )
        self.assertEqual(2, len(lines))
        self.assertIn(SUPPRESSION_CHECK_PLAN, lines[0])
        self.assertIn(SUPPRESSION_CHECK_SOURCE, lines[1])

    def test_a_matching_chain_under_the_knob_adds_no_noise(self):
        result, lines = self.validate(allow_mismatch=True)
        self.assertEqual(
            {"bypassed": (), "lines": [], "plan": PLAN_HASH},
            {
                "bypassed": result.bypassed,
                "lines": lines,
                "plan": result.manifest["plan_sha256"],
            },
        )

    def test_the_knob_never_covers_a_corrupt_binder(self):
        # Skew is bypassable; a binder that disagrees with its own manifest is
        # corruption, and the override must not touch it.
        self.fixture.binder.write_bytes(b"not what the manifest describes")
        with self.assertRaises(ValidationError) as raised:
            self.validate(allow_mismatch=True)
        self.assertEqual(
            "suppression binder hash does not match its build manifest",
            str(raised.exception),
        )


def _request_payload(fmt: str) -> dict:
    return {
        "format": fmt,
        "player": 1,
        "player_name": "Tester",
        "runtime_build": "bb-0.1.0-r7",
        "world_version": "0.1.0",
        "enemizer_seed": "AP_1:1",
        "suppression": {"plan_sha256": "0" * 64},
    }


class RequestIdentityFormatTests(unittest.TestCase):
    """bb-archipelago#149: the request file is the seed's identity document.

    It is emitted for every slot regardless of the enemizer option, under the
    seed-request format name; seeds generated before the rename still carry
    the enemizer-request name and must keep working.
    """

    def _identity_for(self, payload: dict) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "request.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            return _request_identity(path)

    def test_seed_request_format_is_accepted(self):
        identity = self._identity_for(_request_payload(REQUEST_FORMAT))
        self.assertEqual(identity["slot"], "Tester")
        self.assertEqual(identity["enemizer_seed"], "AP_1:1")
        self.assertEqual(identity["suppression_plan_sha256"], "0" * 64)

    def test_legacy_enemizer_request_format_is_accepted(self):
        legacy = self._identity_for(_request_payload(LEGACY_REQUEST_FORMAT))
        current = self._identity_for(_request_payload(REQUEST_FORMAT))
        legacy["request"].pop("format"); current["request"].pop("format")
        # Both were written to their own tmpdir, so the resolved source
        # differs by construction; the identity either side of it must not.
        for identity in (legacy, current):
            identity.pop("source"); identity.pop("path")
        self.assertEqual(legacy, current)

    def test_unknown_format_is_refused_naming_both_accepted_formats(self):
        with self.assertRaises(ValidationError) as raised:
            self._identity_for(_request_payload("bb-enemizer-request-v0"))
        message = str(raised.exception)
        self.assertIn(REQUEST_FORMAT, message)
        self.assertIn(LEGACY_REQUEST_FORMAT, message)

    def test_hemwick_gate_contract_joins_seed_identity(self):
        payload = _request_payload(REQUEST_FORMAT)
        payload["hemwick_gate"] = {
            "enabled": True,
            "access_flag": 12201898,
            "cathedral_object": 2401995,
            "cathedral_sfx": 2403995,
            "hemwick_object": 2201999,
            "hemwick_sfx": 2203999,
        }
        payload["runtime_items"] = {"12255783": {
            "normalized_item_id": 12201898,
            "raw_descriptor": 12201898,
            "item_category": 255,
            "descriptor_evidence": "event_flag_effect",
        }}
        identity = self._identity_for(payload)
        self.assertEqual(payload["hemwick_gate"], identity["hemwick_gate"])

    def test_malformed_hemwick_gate_contract_is_refused(self):
        payload = _request_payload(REQUEST_FORMAT)
        payload["hemwick_gate"] = {
            "enabled": True,
            "access_flag": 12201899,
            "cathedral_object": 2401995,
            "cathedral_sfx": 2403995,
            "hemwick_object": 2201999,
            "hemwick_sfx": 2203999,
        }
        with self.assertRaisesRegex(ValidationError, "unsupported Hemwick"):
            self._identity_for(payload)

    def test_hemwick_gate_requires_matching_runtime_binding(self):
        payload = _request_payload(REQUEST_FORMAT)
        payload["hemwick_gate"] = {
            "enabled": True,
            "access_flag": 12201898,
            "cathedral_object": 2401995,
            "cathedral_sfx": 2403995,
            "hemwick_object": 2201999,
            "hemwick_sfx": 2203999,
        }
        with self.assertRaisesRegex(ValidationError, "Hemwick Access runtime binding"):
            self._identity_for(payload)


    def test_starting_weapon_choices_join_seed_identity(self):
        payload = _request_payload(REQUEST_FORMAT)
        payload.update({
            "randomize_starting_weapons": True,
            "starting_weapons": {
                "right_hand": [9000000, 5100000, 2000000],
                "left_hand": [6000000, 14000000],
            },
        })
        identity = self._identity_for(payload)
        self.assertEqual(payload["starting_weapons"], identity["starting_weapons"])

    def test_malformed_starting_weapon_choices_are_refused(self):
        payload = _request_payload(REQUEST_FORMAT)
        payload.update({
            "randomize_starting_weapons": True,
            "starting_weapons": {"right_hand": [7000000] * 3, "left_hand": [6000000]},
        })
        with self.assertRaisesRegex(ValidationError, "right_hand"):
            self._identity_for(payload)

    def test_weapon_requirement_families_join_seed_identity(self):
        payload = _request_payload(REQUEST_FORMAT)
        payload.update({
            "remove_weapon_requirements": True,
            "weapon_requirement_families": [2000000, 2010000, 2020000],
        })
        identity = self._identity_for(payload)
        self.assertEqual(payload["weapon_requirement_families"],
                         identity["weapon_requirement_families"])

    def test_duplicate_requirement_family_is_refused(self):
        payload = _request_payload(REQUEST_FORMAT)
        payload.update({
            "remove_weapon_requirements": True,
            "weapon_requirement_families": [2000000, 2000000],
        })
        with self.assertRaisesRegex(ValidationError, "requirement families"):
            self._identity_for(payload)

    def test_shop_gate_permutation_joins_seed_identity(self):
        payload = _request_payload(REQUEST_FORMAT)
        gates = list(range(12101000, 12101010))
        payload.update({
            "randomize_shops": True,
            "shop_gate_permutation": {
                str(stock): unlock for stock, unlock in zip(gates, reversed(gates))
            },
        })
        identity = self._identity_for(payload)
        self.assertEqual(payload["shop_gate_permutation"],
                         identity["shop_gate_permutation"])

    def test_category8_ack_flags_stay_in_the_owned_124009xx_window(self):
        row = {
            "item_key": "category8_test",
            "token_goods_id": 9800,
            "item_lot_id": 98000000,
            "gemgen_id": 102901,
            "ack_flag": 12400900,
            "source_lot_id": 2400640,
        }
        for flag in (12400900, 12400999):
            with self.subTest(flag=flag):
                payload = _request_payload(REQUEST_FORMAT)
                payload["category8_awards"] = {
                    "12255623": dict(row, ack_flag=flag),
                }
                self.assertEqual(
                    flag,
                    self._identity_for(payload)["category8_awards"][0]["ack_flag"],
                )
        # 12401000 is referenced by vanilla events 12405263 and 13401000.
        payload = _request_payload(REQUEST_FORMAT)
        payload["category8_awards"] = {
            "12255623": dict(row, ack_flag=12401000),
        }
        with self.assertRaisesRegex(ValidationError, "12400900..12400999"):
            self._identity_for(payload)

    def test_non_bijective_shop_gate_permutation_is_refused(self):
        payload = _request_payload(REQUEST_FORMAT)
        payload.update({
            "randomize_shops": True,
            "shop_gate_permutation": {
                str(stock): 12101000 for stock in range(12101000, 12101010)
            },
        })
        with self.assertRaisesRegex(ValidationError, "shop gate permutation"):
            self._identity_for(payload)

    def test_enemy_drop_assignments_join_seed_identity(self):
        payload = _request_payload(REQUEST_FORMAT)
        payload.update({
            "randomize_enemy_drops": True,
            "enemy_drop_assignments": [{
                "npc_param_id": 140000,
                "drop_field": "itemLotId_1",
                "source_lot_id": 14003200,
                "target_lot_id": 14003210,
            }],
        })
        identity = self._identity_for(payload)
        self.assertEqual(payload["enemy_drop_assignments"],
                         identity["enemy_drop_assignments"])

    def test_dropsanity_mode_joins_seed_identity(self):
        payload = _request_payload(REQUEST_FORMAT)
        payload.update({
            "randomize_enemy_drops": True,
            "enemy_drop_mode": "dropsanity",
            "enemy_drop_assignments": [{
                "npc_param_id": 140000,
                "drop_field": "itemLotId_1",
                "source_lot_id": 14003200,
                "target_lot_id": 14003210,
            }],
        })
        identity = self._identity_for(payload)
        self.assertEqual("dropsanity", identity["enemy_drop_mode"])

    def test_disabled_enemy_drops_reject_a_mode(self):
        payload = _request_payload(REQUEST_FORMAT)
        payload["enemy_drop_mode"] = "dropsanity"
        with self.assertRaisesRegex(ValidationError, "still supplies a plan"):
            self._identity_for(payload)

    def test_enemy_drop_assignment_cannot_repeat_an_npc_field(self):
        payload = _request_payload(REQUEST_FORMAT)
        assignment = {
            "npc_param_id": 140000,
            "drop_field": "itemLotId_1",
            "source_lot_id": 14003200,
            "target_lot_id": 14003210,
        }
        payload.update({
            "randomize_enemy_drops": True,
            "enemy_drop_assignments": [assignment, dict(assignment)],
        })
        with self.assertRaisesRegex(ValidationError, "enemy drop assignment"):
            self._identity_for(payload)


class HemwickSourceIdentityTests(unittest.TestCase):
    def test_new_gate_hashes_hemwick_source_while_legacy_does_not_require_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = DoctorFixture(Path(tmp))
            install = GameInstall.from_root(fixture.root / "game")
            for relative, payload in (
                (CATHEDRAL_EVENT_PATH, b"cathedral"),
                (COMMON_EVENT_PATH, b"common"),
            ):
                path = install.patch.joinpath(*relative.split("/"))
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(payload)

            legacy = _source_hashes(install, None, cathedral=True)
            self.assertNotIn(HEMWICK_EVENT_PATH, legacy)
            with self.assertRaisesRegex(ValidationError, "m22_00_00_00"):
                _source_hashes(install, None, cathedral=True, hemwick=True)

            hemwick = install.patch.joinpath(*HEMWICK_EVENT_PATH.split("/"))
            hemwick.write_bytes(b"hemwick-v1")
            first = _source_hashes(install, None, cathedral=True, hemwick=True)
            hemwick.write_bytes(b"hemwick-v2")
            second = _source_hashes(install, None, cathedral=True, hemwick=True)
            self.assertNotEqual(first[HEMWICK_EVENT_PATH], second[HEMWICK_EVENT_PATH])


if __name__ == "__main__":
    unittest.main()
