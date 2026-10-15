"""Synthetic MSBB controls; no game files or SoulsFormats source required."""
import collections
import importlib.util
from pathlib import Path
import struct

import unittest


MODULE = Path(__file__).resolve().parents[1] / "tools/cleanroom/msbb/msbb_probe.py"
spec = importlib.util.spec_from_file_location("msbb_probe_test", MODULE)
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


def part(typ, ordinal=0, target=None):
    blob = bytearray(0xE8)
    struct.pack_into("<Q", blob, 0, 0xD0)
    struct.pack_into("<iii", blob, 0x14, typ, ordinal, -1)
    if target is not None:
        struct.pack_into("<Q", blob, 0xB8, 0xD8)
        struct.pack_into("<i", blob, 0xD8, target)
    return bytes(blob)


def body(collisions, target):
    # A map piece makes full-table and collision-sublist indices differ.
    parts = [part(0)] + [part(5, k) for k in range(collisions)] + [part(11, target=target)]
    tabs = [(3, name, parts if name == "PARTS_PARAM_ST" else []) for name in probe.TABLE_ORDER]
    return probe.build(bytes.fromhex("4d5342200100000010000000000001ff"), tabs)


class ConnectCollisionTests(unittest.TestCase):
    def test_connect_collision_uses_collision_sublist_range(self):
        for target, valid in [(-2, False), (-1, True), (0, True), (1, True), (2, False), (3, False)]:
            with self.subTest(target=target, valid=valid):
                counts = collections.Counter()
                probe.check(body(2, target), counts)
                label = "connect collision -> collision sublist"
                self.assertEqual(counts[("ok " if valid else "FAIL ") + label], 1)
                self.assertEqual(counts[("FAIL " if valid else "ok ") + label], 0)

    def test_stale_in_range_reference_requires_identity_control(self):
        # Before insertion b is 1; after insertion it is 2. Both 1 and 2 are in range.
        # Thus a probe pass alone cannot prove the writer preserved target identity.
        for target in (1, 2):
            with self.subTest(target=target):
                counts = collections.Counter()
                probe.check(body(3, target), counts)
                self.assertEqual(counts["ok connect collision -> collision sublist"], 1)
                self.assertGreater(len(counts), 0)
                for label in counts:
                    self.assertFalse(label.startswith("FAIL"), label)


if __name__ == "__main__":
    unittest.main()
