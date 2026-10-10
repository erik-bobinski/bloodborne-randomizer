"""Build unchanged ZstdNet C# sources against the recorded source-built zstd DLL."""
import argparse
import ctypes
import json
from pathlib import Path
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
import zipfile

try:
    from .collect_sources import verify, digest
except ImportError:
    from collect_sources import verify, digest


def build(sources, native, work):
    sources, native, work = sources.resolve(), native.resolve(), work.resolve()
    upstream = verify(sources)['packages']['ZstdNet-1.4.5']
    native_record = json.loads((native/'build-record.json').read_text(encoding='utf-8'))
    binary = native/'libzstd.dll'
    if (native_record.get('format') != 'bb-zstd-source-build-v1'
            or native_record['binary_sha256'] != digest(binary)
            or native_record['source_zip_sha256'] != digest(sources/'zstd-1.4.5.zip')):
        raise ValueError('Native build record does not match the supplied sources and binary')
    if work.exists():
        raise ValueError('Managed dependency work directory must be new')
    work.mkdir(parents=True)
    shutil.copyfile(Path(__file__).parent/'global.json', work/'global.json')
    source = work/'source'
    with zipfile.ZipFile(sources/'ZstdNet-1.4.5.zip') as archive:
        archive.extractall(source)
    project = source/'ZstdNet/ZstdNet.csproj'
    original_project = project.read_bytes()
    tree = ET.parse(project)
    frameworks = tree.getroot().find('PropertyGroup/TargetFrameworks')
    if frameworks is None or frameworks.text != 'net45;netstandard2.0;netstandard2.1':
        raise ValueError('Reviewed ZstdNet build profile changed')
    frameworks.tag, frameworks.text = 'TargetFramework', 'netstandard2.1'
    ET.SubElement(tree.getroot().find('PropertyGroup'), 'RestorePackagesWithLockFile').text = 'true'
    removed = 0
    for group in tree.getroot().findall('ItemGroup'):
        for item in list(group):
            if item.get('Include') == 'build\\x86\\libzstd.dll':
                group.remove(item); removed += 1
    if removed != 1:
        raise ValueError('Expected exactly one unneeded x86 binary copy rule')
    ET.indent(tree, space='  ')
    tree.write(project, encoding='utf-8', xml_declaration=False)
    (work/'original-ZstdNet.csproj').write_bytes(original_project)
    target = source/'ZstdNet/build/x64/libzstd.dll'
    target.parent.mkdir(parents=True)
    shutil.copyfile(binary, target)
    # Confirm every native entry point declared by the unchanged wrapper exists.
    declarations = (source/'ZstdNet/ExternMethods.cs').read_text(encoding='utf-8-sig')
    exports = sorted(set(re.findall(r'public static extern \w+ (Z\w+)\(', declarations)))
    dll = ctypes.CDLL(str(binary))
    if len(exports) < 30 or any(not hasattr(dll, name) for name in exports):
        raise ValueError('Source-built native DLL lacks managed wrapper entry points')
    smoke = work/'smoke'; smoke.mkdir()
    shutil.copyfile(Path(__file__).parent/'ZstdSmoke.cs.txt', smoke/'Program.cs')
    (smoke/'ZstdSmoke.csproj').write_text('''<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup><OutputType>Exe</OutputType><TargetFramework>net10.0</TargetFramework>
    <ImplicitUsings>enable</ImplicitUsings><RestorePackagesWithLockFile>true</RestorePackagesWithLockFile>
  </PropertyGroup>
  <ItemGroup><ProjectReference Include="../source/ZstdNet/ZstdNet.csproj" /></ItemGroup>
</Project>
''', encoding='utf-8')
    commands = [
        ['dotnet', 'restore', str(smoke/'ZstdSmoke.csproj'), '--use-lock-file'],
        ['dotnet', 'restore', str(smoke/'ZstdSmoke.csproj'), '--locked-mode'],
        ['dotnet', 'build', str(smoke/'ZstdSmoke.csproj'), '-c', 'Release', '--no-restore'],
    ]
    with (work/'build.log').open('w', encoding='utf-8') as log:
        for command in commands:
            subprocess.run(command, cwd=work, stdout=log, stderr=subprocess.STDOUT, check=True)
    result = subprocess.run(['dotnet', str(smoke/'bin/Release/net10.0/ZstdSmoke.dll'), digest(binary)],
                            cwd=work, capture_output=True, text=True)
    (work/'smoke.log').write_text(result.stdout+result.stderr, encoding='utf-8')
    result.check_returncode()
    for relative, expected in upstream['files'].items():
        if relative != 'ZstdNet/ZstdNet.csproj' and digest(source/relative) != expected:
            raise ValueError('Managed dependency source changed: ' + relative)
    deps = json.loads((smoke/'bin/Release/net10.0/ZstdSmoke.deps.json').read_text())
    if set(deps['libraries']) != {'ZstdSmoke/1.0.0', 'ZstdNet/1.4.5'}:
        raise ValueError('Unexpected binary dependency in source-built wrapper smoke')
    managed = source/'ZstdNet/bin/Release/netstandard2.1/ZstdNet.dll'
    record = {'format': 'bb-zstdnet-source-build-v1', 'status': 'development',
              'source_pin': upstream['upstream'], 'source_zip_sha256': digest(sources/'ZstdNet-1.4.5.zip'),
              'changes': ['Target netstandard2.1 only; generate a restore lockfile.',
                          'Remove x86 copy rule; supply source-built x64 libzstd.dll. C# source bytes unchanged.'],
              'project_sha256': digest(project), 'lockfile_sha256': digest(project.parent/'packages.lock.json'),
              'managed_binary_sha256': digest(managed), 'native_binary_sha256': digest(binary),
              'native_build_record_sha256': digest(native/'build-record.json'),
              'sdk_version': subprocess.check_output(['dotnet', '--version'], cwd=work, text=True).strip(),
              'commands': commands, 'native_exports_checked': exports, 'smoke': result.stdout.strip(),
              'remaining': ['Runtime redistribution review', 'Helper integration and single-file smoke']}
    (work/'build-record.json').write_text(json.dumps(record, indent=2)+'\n', encoding='utf-8')
    return record


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sources', required=True, type=Path)
    parser.add_argument('--native-build', required=True, type=Path)
    parser.add_argument('--work', required=True, type=Path)
    args = parser.parse_args()
    print(build(args.sources, args.native_build, args.work)['smoke'])
