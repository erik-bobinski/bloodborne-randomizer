"""Snapshot native build inputs and retain source/binary integrity evidence.

This does not certify licensing of every transitive dependency or game asset.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[1]
EXCLUDED = {'.git', 'bin', 'obj', '__pycache__'}
ZSTD_NOTICES = {
    'DIVSUFSORT-NOTICE.txt': 'ac2eeb74eb9433f1be1d19e7da49b7c0778ead3d760d5aa7aba980647316e9c5',
    'SOURCE.json': '290f0d05e8ee8aacca6442ad243220b94026b126db7b7b08d275e8e926d8488e',
}


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def files(root):
    return sorted(p for p in root.rglob('*') if p.is_file()
                  and not EXCLUDED.intersection(p.relative_to(root).parts))


def git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args], text=True).strip()


def restrict_souls_texture_dependencies(project):
    """Omit unused texture conversion and unused BouncyCastle dependency.

    None of our native tools use TPF conversion. Exclude those classes and
    remove the fork's unused SRP namespace import, documenting both changes.
    """
    project = Path(project)
    tree = ET.parse(project)
    root = tree.getroot()
    removed = []
    for group in root.findall('ItemGroup'):
        for package in list(group.findall('PackageReference')):
            if package.get('Include') in ('DrSwizzler', 'BouncyCastle.Cryptography'):
                removed.append(package.attrib.copy())
                group.remove(package)
    if not removed:
        return None
    unused_imports = []
    if any(item['Include'] == 'BouncyCastle.Cryptography' for item in removed):
        header = project.parent/'Formats/Morpheme/MorphemeBundle/MorphemeFileHeader.cs'
        text = header.read_text(encoding='utf-8-sig')
        using = 'using Org.BouncyCastle.Crypto.Agreement.Srp;\n'
        if text.count(using) != 1:
            raise ValueError('BouncyCastle source import changed; dependency removal requires review')
        header.write_text('// Modified 2026-10-10: removed unused BouncyCastle import; no behavior changes.\n'
                          + text.replace(using, ''), encoding='utf-8')
        unused_imports.append(header.relative_to(project.parent).as_posix())
    root.insert(0, ET.Comment(' Modified 2026-10-10: omit unused TPF conversion, DrSwizzler and BouncyCastle. '))
    group = ET.SubElement(root, 'ItemGroup')
    ET.SubElement(group, 'Compile', {'Remove': 'Formats/TPF/**/*.cs'})
    ET.indent(tree, space='  ')
    tree.write(project, encoding='utf-8', xml_declaration=False)
    return {'name': 'bb-native-no-texture-conversion-v1', 'removed_packages': removed,
            'removed_unused_imports': unused_imports,
            'excluded_compile_globs': ['Formats/TPF/**/*.cs']}



def prepare_upstream(souls, output):
    script = Path(__file__).with_name('prepare_souls_upstream.py')
    spec = importlib.util.spec_from_file_location('bb_prepare_souls_upstream', script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with tempfile.TemporaryDirectory(prefix='bb-upstream-profile-') as temporary:
        prepared = Path(temporary)/'prepared'
        module.prepare(souls, prepared)
        profile = json.loads((prepared/'PROFILE.json').read_text(encoding='utf-8'))
        shutil.copytree(prepared/'SoulsFormatsNEXT', output/'SoulsFormatsNEXT')
        shutil.copyfile(prepared/'PROFILE.json', output/'SoulsFormats-PROFILE.json')
    return {key: value for key, value in profile.items() if key != 'files'}


def snapshot(repo, souls, output):
    repo, souls, output = map(lambda p: Path(p).resolve(), (repo, souls, output))
    if output.exists():
        raise ValueError(f'Source snapshot already exists: {output}')
    if not (souls / 'SoulsFormats/SoulsFormats.csproj').is_file():
        raise ValueError('SoulsFormatsNEXT project is missing')
    if output.is_relative_to(souls) or output.is_relative_to(repo / 'tools'):
        raise ValueError('Snapshot must be outside its source inputs')
    output.mkdir(parents=True)

    def copy(src, relative):
        dest = output / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)

    # Preserve sibling Compile includes, embedded resources and future build inputs.
    for project in sorted((repo / 'tools').glob('*/*.csproj')):
        for path in files(project.parent):
            copy(path, path.relative_to(repo))
    profile = prepare_upstream(souls, output)
    (output/'DEPENDENCY-CHANGES.txt').write_text(
        'Modified GPLv3 SoulsFormatsNEXT upstream profile.\n'
        'See SoulsFormats-PROFILE.json for revision, modifications and file hashes.\n'
        'PC texture operations only; console texture conversion is excluded.\n'
        'The zero-row PARAM reader guard preserves empty-table validation.\n'
        'Dependency source/runtime completeness remains a separate release check.\n', encoding='utf-8')
    for name in ('LICENSE', 'LICENSING.md', 'licenses/GPL-3.0.txt',
                 'licenses/SoulsFormatsNEXT-NOTICE.txt', 'packaging/native_source.py',
                 'packaging/prepare_souls_upstream.py'):
        copy(repo / name, Path(name))
    for name, expected in ZSTD_NOTICES.items():
        relative = Path('licenses/zstd-1.4.5')/name
        if digest(repo/relative) != expected:
            raise ValueError('Supplemental zstd notice changed: ' + name)
        copy(repo/relative, relative)
    for name in ('global.json', 'NuGet.Config', 'nuget.config',
                 'Directory.Build.props', 'Directory.Build.targets', 'Directory.Packages.props'):
        if (repo / name).is_file():
            copy(repo / name, Path(name))
    (output / 'BUILD.txt').write_text(
        'Native tools linked with SoulsFormatsNEXT are distributed as combined works under GPLv3.\n'
        'Original bb-archipelago source retains its MIT grant; preserve both notices.\n'
        'There is no warranty. See licenses/GPL-3.0.txt and LICENSING.md.\n\n'
        'Install the .NET SDK (net9.0 target) and allow NuGet restore. From this directory,\n'
        'in PowerShell, build any included tools/*/*.csproj, for example:\n'
        'dotnet publish tools/bb_enemizer_writer/BBEnemizerWriter.csproj -c Release '
        '-r win-x64 --self-contained true -p:PublishSingleFile=true '
        '-p:IncludeNativeLibrariesForSelfExtract=true '
        '"-p:SoulsFormatsNextRoot=$PWD/SoulsFormatsNEXT" -o ./publish\n\n'
        'The receipt records source and output hashes. Signing and version metadata may\n'
        'change executable bytes. Original publish commands are recorded in the receipt.\n'
        'NuGet dependency source/notice completeness requires a separate audit; this\n'
        'snapshot alone is not a certification of all release obligations.\n', encoding='utf-8')
    provenance = {
        'format': 'bb-native-source-v1',
        'repository_revision': git(repo, 'rev-parse', 'HEAD'),
        'souls_revision': git(souls, 'rev-parse', 'HEAD'),
        'souls_worktree_dirty': bool(git(souls, 'status', '--porcelain')),
        'souls_build_profile': profile,
        'source_files': {p.relative_to(output).as_posix(): digest(p) for p in files(output)},
        'binaries': {},
    }
    (output / 'source-manifest.json').write_text(json.dumps(provenance, indent=2) + '\n', encoding='utf-8')


def verify(source, binaries=()):
    source = Path(source)
    manifest = json.loads((source / 'source-manifest.json').read_text(encoding='utf-8'))
    for name, expected in manifest['source_files'].items():
        path = source / name
        if not path.resolve().is_relative_to(source.resolve()) or digest(path) != expected:
            raise ValueError(f'Source snapshot changed: {name}')
    actual = {p.relative_to(source).as_posix() for p in files(source)} - {'source-manifest.json'}
    if actual != set(manifest['source_files']):
        raise ValueError('Source snapshot has added or missing files')
    for binary in map(Path, binaries):
        entry = manifest['binaries'].get(binary.name, {})
        if entry.get('sha256') != digest(binary):
            raise ValueError(f'Binary is not recorded with this source snapshot: {binary}')
        for name, expected in entry.get('companion_files', {}).items():
            path = binary.parent / name
            if not path.resolve().is_relative_to(binary.parent.resolve()) or digest(path) != expected:
                raise ValueError(f'Native companion changed: {name}')
    return manifest


def verify_runtime_assets(package, archive):
    """Check the extracted runtime inputs against the already pinned nupkg."""
    expected = {}
    with zipfile.ZipFile(archive) as contents:
        for entry in contents.infolist():
            name = entry.filename
            if entry.is_dir() or not (name.startswith('runtimes/') or name == 'data/RuntimeList.xml'):
                continue
            parts = PurePosixPath(name)
            path = package/name
            if (parts.is_absolute() or '..' in parts.parts or '\\' in name or ':' in name
                    or name in expected or not path.resolve().is_relative_to(package.resolve())):
                raise ValueError('Unsafe or duplicate runtime package input: ' + name)
            expected[name] = hashlib.sha256(contents.read(entry)).hexdigest()
            if not path.is_file() or digest(path) != expected[name]:
                raise ValueError('Extracted runtime input differs from pinned package: ' + name)
    if not any(name.startswith('runtimes/') for name in expected):
        raise ValueError('Runtime package contains no runtime assets')
    actual = {p.relative_to(package).as_posix() for p in (package/'runtimes').rglob('*') if p.is_file()}
    if actual != {name for name in expected if name.startswith('runtimes/')}:
        raise ValueError('Extracted runtime input inventory differs from pinned package')
    return expected


def record(source, binary, command):
    source, binary = Path(source), Path(binary)
    manifest = verify(source)
    # Capture notices from the packages actually restored by this build, rather
    # than assuming a particular SDK/runtime patch version or NuGet cache path.
    packages = {}
    caches = set()
    for assets in source.glob('**/obj/project.assets.json'):
        data = json.loads(assets.read_text(encoding='utf-8'))
        caches.update(map(Path, data['packageFolders']))
        for name, info in data['libraries'].items():
            if info['type'] == 'package':
                packages[name] = info['path']
    for deps in source.glob('**/bin/**/*.deps.json'):
        data = json.loads(deps.read_text(encoding='utf-8'))
        for name in data.get('libraries', {}):
            if name.startswith('runtimepack.'):
                packages[name] = name.removeprefix('runtimepack.').lower()
    inventory = []
    if 'runtime_source' in manifest:
        pin = json.loads((source/'runtime-source/runtime-source-pin.json').read_text(encoding='utf-8'))
        expected_runtime = 'runtimepack.' + pin['package'] + '/' + pin['version']
        observed_runtimes = {name for name in packages if name.startswith('runtimepack.')}
        if not observed_runtimes:
            raise ValueError('Runtime dependency metadata is missing for included runtime source')
        if observed_runtimes != {expected_runtime}:
            raise ValueError('Published runtime differs from included runtime source: ' + ', '.join(sorted(observed_runtimes)))
    for name, relative in sorted(packages.items()):
        runtime_assets = None
        if name.lower().startswith('zstdnet/') and name != 'ZstdNet/1.4.5':
            raise ValueError('Changed ZstdNet version requires supplemental notice review: ' + name)
        package = next((cache / relative for cache in sorted(caches) if (cache / relative).is_dir()), None)
        if package is None:
            raise ValueError(f'Restored package missing when collecting notices: {name}')
        if name.startswith('runtimepack.') and 'runtime_source' in manifest:
            archive = package/(pin['package'].lower()+'.'+pin['version']+'.nupkg')
            if digest(archive) != pin['package_sha256']:
                raise ValueError('Runtime package bytes differ from reviewed source identity')
            runtime_assets = verify_runtime_assets(package, archive)
        notices = []
        for path in files(package):
            if path.suffix == '.nuspec' or any(word in path.name.lower() for word in ('license', 'copying', 'notice')):
                dest = source / 'licenses/nuget' / relative / path.relative_to(package)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, dest)
                notices.append(dest.relative_to(source).as_posix())
        entry = {'package': name, 'notice_files': notices,
                 'has_license_text': any(not n.endswith('.nuspec') for n in notices)}
        if runtime_assets is not None:
            entry['verified_runtime_assets'] = runtime_assets
        if name == 'ZstdNet/1.4.5':
            supplemental = {}
            for filename, expected in ZSTD_NOTICES.items():
                notice = source/'licenses/zstd-1.4.5'/filename
                if digest(notice) != expected:
                    raise ValueError('Supplemental zstd notice changed: ' + filename)
                supplemental[notice.relative_to(source).as_posix()] = expected
            entry['supplemental_source_notices'] = supplemental
        inventory.append(entry)
    manifest['nuget_notice_inventory'] = inventory
    manifest['source_files'] = {p.relative_to(source).as_posix(): digest(p)
                                for p in files(source) if p.name != 'source-manifest.json'}
    # Single-file executables can still load external native dependencies.
    # Include the native package layouts as well as apphost/managed companions.
    companion_paths = [p for p in binary.parent.iterdir()
                       if p.is_file() and p.suffix.lower() in {'.dll', '.json'}]
    for directory in ('x64', 'x86', 'native', 'runtimes'):
        root = binary.parent / directory
        if root.is_dir():
            companion_paths.extend(p for p in root.rglob('*') if p.is_file())
    companions = {p.relative_to(binary.parent).as_posix(): digest(p)
                  for p in sorted(companion_paths)}
    manifest['binaries'][binary.name] = {
        'sha256': digest(binary), 'publish_command': command, 'companion_files': companions,
        'hash_stage': 'build output, before Authenticode signing',
    }
    (source / 'source-manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')


def export(source, output):
    source, output = Path(source), Path(output)
    verify(source)
    if output.exists():
        raise ValueError(f'Export already exists: {output}')
    if output.resolve().is_relative_to(source.resolve()):
        raise ValueError('Export must be outside the snapshot')
    for path in files(source):
        dest = output / path.relative_to(source)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest)
    verify(output)


def publish_smoke(souls, output):
    """Build the two smoke compilers together with their actual source inputs."""
    output = Path(output).resolve()
    if output.exists():
        raise ValueError('Choose a fresh native output directory')
    with tempfile.TemporaryDirectory(prefix='bb-native-source-') as temporary:
        source = Path(temporary) / 'source-native'
        snapshot(ROOT, souls, source)
        for folder, name in [('bb_enemizer_writer', 'BBEnemizerWriter'),
                             ('bb_event_writer', 'BBEventWriter')]:
            command = ['dotnet', 'publish', str(source / f'tools/{folder}/{name}.csproj'),
                       '-c', 'Release', '-r', 'win-x64', '--self-contained', 'true',
                       f'-p:SoulsFormatsNextRoot={source / "SoulsFormatsNEXT"}',
                       '-o', str(output), '-v:minimal']
            subprocess.run(command, check=True)
            record(source, output / (name + '.exe'), command)
        export(source, output / 'source-native')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    p = commands.add_parser('snapshot')
    p.add_argument('--souls-root', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p = commands.add_parser('publish-smoke')
    p.add_argument('--souls-root', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p = commands.add_parser('record')
    p.add_argument('--source', type=Path, required=True)
    p.add_argument('--binary', type=Path, required=True)
    p.add_argument('--command', required=True)
    p = commands.add_parser('verify')
    p.add_argument('--source', type=Path, required=True)
    p.add_argument('--binary', type=Path, action='append', default=[])
    p = commands.add_parser('export')
    p.add_argument('--source', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.action == 'snapshot':
        snapshot(ROOT, args.souls_root, args.output)
    elif args.action == 'publish-smoke':
        publish_smoke(args.souls_root, args.output)
    elif args.action == 'record':
        record(args.source, args.binary, args.command)
    elif args.action == 'export':
        export(args.source, args.output)
    else:
        verify(args.source, args.binary)


if __name__ == '__main__':
    main()
