"""The standalone package's slim enemy tables stay equivalent to the bundle."""
from __future__ import annotations

from tools.test_tiers import private_inputs
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from tools.bb_enemizer.cli import main as enemizer_main
from tools.bb_enemizer.inventory import load_slots
from tools.bb_enemizer.scaling import load_params, load_scaling_params
from tools.bb_inputs import DEFAULT_BUNDLE, read_blob
from tools.build_standalone_enemy_data import (
    INVENTORY_OUTPUT,
    SCALING_OUTPUT,
    main as data_main,
    outputs,
)
from tools.build_standalone_randomizer import DEFAULT_ENEMY_INVENTORY, SCALING_PARAMS

ROOT = Path(__file__).resolve().parents[1]
ENEMIZER = ROOT / "research/enemizer"


@private_inputs
class StandaloneEnemyDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.full_inventory = Path(cls._tmp.name) / "msb_enemies.tsv"
        cls.full_inventory.write_bytes(read_blob(DEFAULT_BUNDLE, "mined/msb_enemies.tsv"))

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_committed_tables_regenerate_exactly_from_the_bundle(self):
        self.assertEqual(DEFAULT_ENEMY_INVENTORY, INVENTORY_OUTPUT)
        self.assertEqual(SCALING_PARAMS, SCALING_OUTPUT)
        for path, data in outputs(DEFAULT_BUNDLE).items():
            with self.subTest(path=path.name):
                self.assertEqual(data, path.read_bytes(), "run tools/build_standalone_enemy_data.py")
        self.assertEqual(0, data_main(["--check"]))

    def test_slim_inventory_yields_the_planner_slots_of_the_full_inventory(self):
        self.assertEqual(load_slots(self.full_inventory), load_slots(INVENTORY_OUTPUT))
        self.assertEqual(load_slots(INVENTORY_OUTPUT),
                         load_slots(INVENTORY_OUTPUT, fixed_maps_only=False))

    def test_slim_scaling_rows_match_bundle_cells(self):
        npcs, effects = load_params(DEFAULT_BUNDLE)
        slim_npcs, slim_effects = load_scaling_params(SCALING_OUTPUT)
        self.assertEqual(set(range(7401, 7414)), set(slim_effects))
        for table, slim in ((npcs, slim_npcs), (effects, slim_effects)):
            for row_id, row in slim.items():
                self.assertEqual({key: table[row_id][key] for key in row}, row)

    def test_scaling_parameter_table_refuses_another_format(self):
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "params.json"
            path.write_text(json.dumps({"format": "other"}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unsupported scaling parameter table"):
                load_scaling_params(path)

    def _plan(self, output: Path, inventory: Path, *extra: str) -> bytes:
        arguments = [
            "--seed", "slim-equivalence", "--inventory", str(inventory),
            "--tags", str(ENEMIZER / "enemy_tags.json"),
            "--slot-policy", str(ENEMIZER / "slot_policy.json"),
            "--facts", str(ENEMIZER / "archetype_facts.json"),
            "--output", str(output), "--allow-tier-mixing", *extra,
        ]
        with redirect_stdout(StringIO()):
            self.assertEqual(0, enemizer_main(arguments))
        return output.read_bytes()

    def test_scaled_plans_are_byte_identical_to_bundle_plans(self):
        expanded = [argument
                    for tranche in ("contracts", "spawns", "chara", "wakeup")
                    for argument in ("--release-file", str(ENEMIZER / f"release_{tranche}.json"))]
        work = Path(self._tmp.name)
        for name, release in (("default", []), ("expanded", expanded)):
            with self.subTest(pool=name):
                before = self._plan(work / f"{name}-bundle.json", self.full_inventory,
                                    *release, "--normalize-scaling",
                                    "--bundle", str(DEFAULT_BUNDLE))
                after = self._plan(work / f"{name}-slim.json", INVENTORY_OUTPUT,
                                   *release, "--normalize-scaling",
                                   "--scaling-params", str(SCALING_OUTPUT))
                self.assertEqual(before, after)
                self.assertGreater(json.loads(after)["scaling"]["change_count"], 0)


if __name__ == "__main__":
    unittest.main()
