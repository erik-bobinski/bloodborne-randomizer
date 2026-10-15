"""CLI acceptance controls: missing/empty/skipped input must never look validated."""
import importlib.util
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]
PROBES = ROOT / 'tools' / 'cleanroom'


def load(kind):
    spec = importlib.util.spec_from_file_location('acceptance_' + kind, PROBES / kind / (kind + '_probe.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ProbePopulationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bnd = load('bnd4')
        msbb, emevd, fmg, lua = (load(k) for k in ('msbb', 'emevd', 'fmg', 'luainfo'))
        cls.samples = {
            'msbb': ('sample.msb.dcx', cls.dcx(msbb.build(
                bytes.fromhex('4d5342200100000010000000000001ff'),
                [(3, name, []) for name in msbb.TABLE_ORDER]))),
            'bnd4': ('sample.parambnd.dcx', cls.bundle('sample.bin', b'synthetic')),
            'emevd': ('sample.emevd.dcx', cls.dcx(emevd.build(b'\0\xff\0\0', 0xcc, [], [], b''))),
            'fmg': ('sample.msgbnd.dcx', cls.bundle('sample.fmg', fmg.build([(1, 'control')]))),
            'luainfo': ('sample.luabnd.dcx', cls.bundle('sample.luagnl', lua.build_gnl(['control']))),
        }

    @staticmethod
    def dcx(body):
        stream = zlib.compress(body, 9)
        head = bytes.fromhex('44435800000100000000001800000024000000440000004c44435300')
        tail = bytes.fromhex('4443500044464c540000002009000000000000000000000000000000000101004443410000000008')
        return head + struct.pack('>II', len(body), len(stream)) + tail + stream

    @classmethod
    def bundle(cls, name, data):
        return cls.dcx(cls.bnd.build(b'07D7R6\0\0', 0x74,
                                   [dict(flags=0x40, id=0, name=name, data=data)]))

    def run_probe(self, kind, root, *args):
        return subprocess.run([sys.executable, '-I', str(PROBES / kind / (kind + '_probe.py')),
                               '--dir', str(root), *args], capture_output=True, text=True, timeout=15)

    def test_nonexistent_and_empty_directories_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            for kind in self.samples:
                for root in (Path(tmp), Path(tmp) / 'missing'):
                    with self.subTest(kind=kind, root=root.name):
                        result = self.run_probe(kind, root)
                        self.assertNotEqual(result.returncode, 0, result.stdout)

    def test_valid_population_passes(self):
        for kind, (name, data) in self.samples.items():
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                Path(tmp, name).write_bytes(data)
                result = self.run_probe(kind, tmp)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_unsupported_matching_file_fails_even_beside_valid_file(self):
        for kind, (name, data) in self.samples.items():
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                Path(tmp, name).write_bytes(data)
                Path(tmp, 'unsupported-' + name).write_bytes(b'unsupported format')
                result = self.run_probe(kind, tmp)
                self.assertNotEqual(result.returncode, 0, result.stdout)

    def test_bundles_without_target_members_do_not_count_as_validation(self):
        for kind, name in [('fmg', 'empty.msgbnd.dcx'), ('luainfo', 'empty.luabnd.dcx')]:
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                Path(tmp, name).write_bytes(self.bundle('unrelated.bin', b'not target data'))
                result = self.run_probe(kind, tmp)
                self.assertNotEqual(result.returncode, 0, result.stdout)

    def test_empty_kind_selection_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            name, data = self.samples['bnd4']
            Path(tmp, name).write_bytes(data)
            result = self.run_probe('bnd4', tmp, '--kinds', 'luabnd')
            self.assertNotEqual(result.returncode, 0, result.stdout)


if __name__ == '__main__':
    unittest.main()
