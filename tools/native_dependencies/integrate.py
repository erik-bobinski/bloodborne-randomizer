"""Build pinned compression dependencies into an existing native source snapshot.

Run before publishing; this updates the source manifest and refuses snapshots
which already record binaries. Runtime source completeness is a separate audit.
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import xml.etree.ElementTree as ET

from build_zstd import build as build_native
from build_zstdnet import build as build_managed
from collect_sources import verify, digest


def integrate(source, snapshots, work, visual_studio, windows_sdk):
    source, snapshots, work = source.resolve(), snapshots.resolve(), work.resolve()
    spec = importlib.util.spec_from_file_location('native_source', source/'packaging/native_source.py')
    native_source = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(native_source)
    manifest = native_source.verify(source)
    if manifest['binaries'] or (source/'dependencies').exists() or work.exists():
        raise ValueError('Requires an unpublished source snapshot and a fresh build directory')
    if work.is_relative_to(source) or source.is_relative_to(work):
        raise ValueError('Dependency build directory must be outside the source snapshot')
    sources = verify(snapshots)
    work.mkdir(parents=True)
    native = work/'native'
    managed = work/'managed'
    build_native(snapshots, native, visual_studio, windows_sdk)
    build_managed(snapshots, native, managed)
    runtime = work/'vc-runtime'
    environment = {k: v for k, v in os.environ.items() if k.upper() != 'PSMODULEPATH'}
    powershell = Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    subprocess.run([str(powershell), '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
                    str(Path(__file__).with_name('copy_vc_runtime.ps1')),
                    '-VisualStudioRoot', str(visual_studio), '-Output', str(runtime)],
                   env=environment, check=True)
    target = source/'dependencies/ZstdNet'
    for relative in sources['packages']['ZstdNet-1.4.5']['files']:
        path = target/relative
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(managed/'source'/relative, path)
    project = target/'ZstdNet/ZstdNet.csproj'
    tree = ET.parse(project)
    # The acceptance build's lockfile has no runtime identifier. Publishing a
    # writer would rewrite it after the source snapshot was hashed. This target
    # has no package dependencies; retain the acceptance receipt separately.
    properties = tree.getroot().find('PropertyGroup')
    properties.remove(properties.find('RestorePackagesWithLockFile'))
    native_items = tree.getroot().findall("ItemGroup/None[@Include='build\\x64\\libzstd.dll']")
    if len(native_items) != 1:
        raise ValueError('Expected one native zstd copy rule')
    # The single-file native resolver searches its extraction root. ZstdNet's
    # assembly-location-based x64 search cannot run inside a single-file bundle.
    native_items[0].find('Link').text = 'libzstd.dll'
    ET.SubElement(native_items[0], 'CopyToPublishDirectory').text = 'PreserveNewest'
    group = ET.SubElement(tree.getroot(), 'ItemGroup')
    item = ET.SubElement(group, 'None', {'Include': 'build/x64/vcruntime140.dll'})
    ET.SubElement(item, 'Link').text = 'vcruntime140.dll'
    ET.SubElement(item, 'CopyToOutputDirectory').text = 'PreserveNewest'
    ET.SubElement(item, 'CopyToPublishDirectory').text = 'PreserveNewest'
    tree.write(project, encoding='utf-8')
    payload = project.parent/'build/x64'
    payload.mkdir(parents=True)
    shutil.copyfile(native/'libzstd.dll', payload/'libzstd.dll')
    shutil.copyfile(runtime/'vcruntime140.dll', payload/'vcruntime140.dll')
    library = source/'SoulsFormatsNEXT/SoulsFormats/SoulsFormats.csproj'
    tree = ET.parse(library)
    replaced = 0
    for group in tree.getroot().findall('ItemGroup'):
        for item in list(group):
            if item.tag == 'PackageReference' and item.get('Include') == 'ZstdNet':
                if item.get('Version') != '1.4.5':
                    raise ValueError('Unreviewed ZstdNet package version')
                group.remove(item)
                ET.SubElement(group, 'ProjectReference', {
                    'Include': '../../dependencies/ZstdNet/ZstdNet/ZstdNet.csproj'})
                replaced += 1
    if replaced != 1:
        raise ValueError('Expected exactly one ZstdNet package reference')
    tree.write(library, encoding='utf-8')
    shutil.copytree(snapshots, source/'dependency-sources')
    recipes = source/'tools/native_dependencies'
    shutil.copytree(Path(__file__).parent, recipes, ignore=shutil.ignore_patterns('__pycache__'))
    shutil.copytree(native/'licenses', source/'licenses/zstd-source-build')
    shutil.copyfile(target/'LICENSE', source/'licenses/ZstdNet-LICENSE')
    terms = Path(__file__).resolve().parents[2]/'licenses/microsoft-vc-runtime'
    if digest(terms/'LICENSE.docx') != 'f1e3d56ceb2ad68aae0711b910375009e651ac5530fa0760f0dea6e81e54fae1':
        raise ValueError('Microsoft runtime terms changed')
    shutil.copytree(terms, source/'licenses/microsoft-vc-runtime')
    receipts = source/'dependency-builds'
    receipts.mkdir()
    for name, path in [('zstd', native/'build-record.json'),
                       ('ZstdNet', managed/'build-record.json'),
                       ('vc-runtime', runtime/'provenance.json')]:
        shutil.copyfile(path, receipts/(name+'.json'))
    changes = source/'DEPENDENCY-CHANGES.txt'
    changes.write_text(changes.read_text(encoding='utf-8') +
        '\nZstdNet now builds from the pinned source in dependencies/ZstdNet.\n'
        'Native zstd is source-built using the included dependency-sources archives\n'
        'and tools/native_dependencies recipes. x64 includes the signed VC runtime.\n'
        'Build receipts describe dependency acceptance builds before final linking.\n', encoding='utf-8')
    manifest['source_files'] = {p.relative_to(source).as_posix(): digest(p)
                                for p in native_source.files(source) if p.name != 'source-manifest.json'}
    (source/'source-manifest.json').write_text(json.dumps(manifest, indent=2)+'\n', encoding='utf-8')
    native_source.verify(source)
    return {'native_sha256': digest(payload/'libzstd.dll'), 'source_files': len(manifest['source_files'])}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('source', 'sources', 'work', 'visual-studio', 'windows-sdk'):
        parser.add_argument('--'+name, required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(integrate(args.source, args.sources, args.work, args.visual_studio, args.windows_sdk)))
