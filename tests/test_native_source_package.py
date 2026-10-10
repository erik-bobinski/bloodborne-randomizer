import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import unittest
import zipfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('native_source', ROOT / 'packaging/native_source.py')
native = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(native)


class NativeSourceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = self.root / 'repo'
        self.souls = self.root / 'souls'
        self.source = self.root / 'snapshot'
        for name in ('LICENSE', 'LICENSING.md', 'licenses/GPL-3.0.txt',
                     'licenses/SoulsFormatsNEXT-NOTICE.txt', 'packaging/native_source.py', 'packaging/prepare_souls_upstream.py',
                     'tools/writer/Writer.csproj', 'tools/writer/Program.cs',
                     'tools/writer/recipe.json', 'tools/events/Events.csproj',
                     'tools/events/NativeEvents.cs', 'tools/writer/obj/stale.dll'):
            self.put(self.repo / name, name)
        self.put(self.souls / 'SoulsFormats/SoulsFormats.csproj', '<Project />')
        self.put(self.souls / 'SoulsFormats/Formats/Reader.cs', 'reader')
        self.put(self.souls / 'SoulsFormats/obj/stale.dll', 'stale')
        self.put(self.repo / 'research/bb_inputs.db', 'must not be copied')
        shutil.copytree(ROOT/'licenses/zstd-1.4.5', self.repo/'licenses/zstd-1.4.5')
        def prepare_fixture(souls, output):
            shutil.copytree(souls, output/'SoulsFormatsNEXT', ignore=shutil.ignore_patterns('obj'))
            return {'format': 'synthetic-profile'}
        with patch.object(native, 'git', return_value='revision'), patch.object(native, 'prepare_upstream', side_effect=prepare_fixture):
            native.snapshot(self.repo, self.souls, self.source)

    def put(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def test_snapshot_preserves_sibling_source_and_resources_without_game_inputs(self):
        native.verify(self.source)
        self.assertTrue((self.source / 'tools/events/NativeEvents.cs').is_file())
        self.assertTrue((self.source / 'tools/writer/recipe.json').is_file())
        self.assertFalse((self.source / 'research').exists())
        self.assertFalse((self.source / 'tools/writer/obj').exists())

    def test_unused_texture_dependency_is_excluded_from_snapshot_build(self):
        project = self.root / 'subset.csproj'
        self.put(project, '<Project><ItemGroup><PackageReference Include="DrSwizzler" Version="1.0.7" />'
                          '<PackageReference Include="ZstdNet" Version="1.4.5" /></ItemGroup></Project>')
        profile = native.restrict_souls_texture_dependencies(project)
        parsed = native.ET.parse(project)
        packages = [p.get('Include') for p in parsed.findall('.//PackageReference')]
        self.assertEqual(['ZstdNet'], packages)
        self.assertEqual(['Formats/TPF/**/*.cs'], [p.get('Remove') for p in parsed.findall('.//Compile')])
        self.assertEqual('bb-native-no-texture-conversion-v1', profile['name'])
        self.assertIn('Modified 2026-10-10', project.read_text())

    def test_export_omits_build_outputs_and_still_verifies(self):
        self.put(self.source / 'tools/writer/obj/generated.cs', 'generated')
        target = self.root / 'export'
        native.export(self.source, target)
        native.verify(target)
        self.assertFalse((target / 'tools/writer/obj').exists())

    def test_changed_source_is_rejected(self):
        self.put(self.source / 'tools/writer/Program.cs', 'changed')
        with self.assertRaisesRegex(ValueError, 'Source snapshot changed'):
            native.verify(self.source)

    def test_added_source_is_rejected(self):
        self.put(self.source / 'tools/writer/Extra.cs', 'added')
        with self.assertRaisesRegex(ValueError, 'added or missing'):
            native.verify(self.source)

    def test_apphost_dll_mismatch_is_rejected(self):
        binary = self.root / 'publish/Writer.exe'
        self.put(binary, 'apphost')
        self.put(binary.with_suffix('.dll'), 'actual program')
        native.record(self.source, binary, ['dotnet', 'publish'])
        native.verify(self.source, [binary])
        self.put(binary.with_suffix('.dll'), 'different program')
        with self.assertRaisesRegex(ValueError, 'Native companion changed'):
            native.verify(self.source, [binary])

    def test_nested_native_dependency_changes_are_rejected_for_both_publish_modes(self):
        for apphost in (False, True):
            with self.subTest(apphost=apphost):
                binary = self.root / ('apphost' if apphost else 'single') / 'Writer.exe'
                self.put(binary, 'program')
                if apphost:
                    self.put(binary.with_suffix('.dll'), 'managed program')
                dependency = binary.parent / 'x64/libzstd.dll'
                self.put(dependency, 'compression library')
                native.record(self.source, binary, ['dotnet', 'publish'])
                result = native.verify(self.source, [binary])
                self.assertIn('x64/libzstd.dll', result['binaries']['Writer.exe']['companion_files'])
                self.put(dependency, 'changed compression library')
                with self.assertRaisesRegex(ValueError, 'Native companion changed'):
                    native.verify(self.source, [binary])

    def test_single_file_binary_mismatch_is_rejected(self):
        binary = self.root / 'Writer.exe'
        self.put(binary, 'program')
        native.record(self.source, binary, ['dotnet', 'publish'])
        self.put(binary, 'changed')
        with self.assertRaisesRegex(ValueError, 'Binary is not recorded'):
            native.verify(self.source, [binary])

    def test_zstd_record_keeps_source_notice_not_available_in_nuget(self):
        cache = self.root/'cache'
        self.put(cache/'zstdnet/1.4.5/build/LICENSE', 'synthetic package notice')
        self.put(self.source/'tools/writer/obj/project.assets.json', json.dumps({
            'packageFolders': {str(cache): {}},
            'libraries': {'ZstdNet/1.4.5': {'type': 'package', 'path': 'zstdnet/1.4.5'}}}))
        binary = self.root/'Writer.exe'; self.put(binary, 'synthetic binary')
        native.record(self.source, binary, ['synthetic build'])
        result = native.verify(self.source, [binary])
        notice = self.source/'licenses/zstd-1.4.5/DIVSUFSORT-NOTICE.txt'
        self.assertEqual(notice.read_bytes(), (ROOT/'licenses/zstd-1.4.5/DIVSUFSORT-NOTICE.txt').read_bytes())
        self.assertIn(notice.relative_to(self.source).as_posix(),
                      result['nuget_notice_inventory'][0]['supplemental_source_notices'])

    def test_changed_zstd_version_requires_notice_review(self):
        cache = self.root/'cache'
        self.put(self.source/'tools/writer/obj/project.assets.json', json.dumps({
            'packageFolders': {str(cache): {}},
            'libraries': {'ZstdNet/2.0.0': {'type': 'package', 'path': 'zstdnet/2.0.0'}}}))
        binary = self.root/'Writer.exe'; self.put(binary, 'synthetic binary')
        with self.assertRaisesRegex(ValueError, 'supplemental notice review'):
            native.record(self.source, binary, ['synthetic build'])

    def test_runtime_source_binding_rejects_version_and_package_drift(self):
        package = 'Microsoft.NETCore.App.Runtime.win-x64'
        relative = package.lower()+'/9.0.20'
        cache = self.root/'cache'
        archive = cache/relative/(package.lower()+'.9.0.20.nupkg')
        archive.parent.mkdir(parents=True)
        with zipfile.ZipFile(archive, 'w') as contents:
            contents.writestr('runtimes/win-x64/native/coreclr.dll', 'reviewed runtime')
        reviewed_package = archive.read_bytes()
        runtime_asset = archive.parent/'runtimes/win-x64/native/coreclr.dll'
        self.put(runtime_asset, 'reviewed runtime')
        pin = {'package': package, 'version': '9.0.20', 'package_sha256': native.digest(archive)}
        self.put(self.source/'runtime-source/runtime-source-pin.json', json.dumps(pin))
        manifest_path = self.source/'source-manifest.json'
        manifest = json.loads(manifest_path.read_text())
        manifest['runtime_source'] = pin
        manifest['source_files']['runtime-source/runtime-source-pin.json'] = native.digest(
            self.source/'runtime-source/runtime-source-pin.json')
        manifest_path.write_text(json.dumps(manifest))
        self.put(self.source/'tools/writer/obj/project.assets.json', json.dumps({
            'packageFolders': {str(cache): {}}, 'libraries': {}}))
        deps = self.source/'tools/writer/bin/Writer.deps.json'
        binary = self.root/'publish/Writer.exe'
        self.put(binary, 'program')
        with self.assertRaisesRegex(ValueError, 'Runtime dependency metadata is missing'):
            native.record(self.source, binary, ['synthetic build'])
        self.put(deps, json.dumps({'libraries': {'runtimepack.'+package+'/9.0.21': {}}}))
        with self.assertRaisesRegex(ValueError, 'runtime differs'):
            native.record(self.source, binary, ['synthetic build'])
        self.put(deps, json.dumps({'libraries': {'runtimepack.'+package+'/9.0.20': {}}}))
        self.put(archive, 'changed package bytes')
        with self.assertRaisesRegex(ValueError, 'Runtime package bytes differ'):
            native.record(self.source, binary, ['synthetic build'])
        archive.write_bytes(reviewed_package)
        self.put(runtime_asset, 'changed runtime')
        with self.assertRaisesRegex(ValueError, 'Extracted runtime input differs'):
            native.record(self.source, binary, ['synthetic build'])
        self.put(runtime_asset, 'reviewed runtime')
        extra = runtime_asset.with_name('extra.dll')
        self.put(extra, 'unreviewed runtime')
        with self.assertRaisesRegex(ValueError, 'runtime input inventory differs'):
            native.record(self.source, binary, ['synthetic build'])
        extra.unlink()
        native.record(self.source, binary, ['synthetic build'])
        native.verify(self.source, [binary])


if __name__ == '__main__':
    unittest.main()
