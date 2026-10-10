"""Exercise the source-built compression dependency with release publish flags."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import xml.etree.ElementTree as ET

from collect_sources import digest


def check(source, work):
    source, work = source.resolve(), work.resolve()
    if work.exists():
        raise ValueError('Use a fresh acceptance directory')
    work.mkdir(parents=True)
    shutil.copyfile(Path(__file__).with_name('ZstdSmoke.cs.txt'), work/'Program.cs')
    root = ET.Element('Project', {'Sdk': 'Microsoft.NET.Sdk'})
    props = ET.SubElement(root, 'PropertyGroup')
    for key, value in [('OutputType', 'Exe'), ('TargetFramework', 'net9.0'), ('ImplicitUsings', 'enable')]:
        ET.SubElement(props, key).text = value
    group = ET.SubElement(root, 'ItemGroup')
    ET.SubElement(group, 'ProjectReference', {
        'Include': str(source/'SoulsFormatsNEXT/SoulsFormats/SoulsFormats.csproj')})
    project = work/'CompressionSmoke.csproj'
    ET.ElementTree(root).write(project, encoding='utf-8')
    expected = digest(source/'dependencies/ZstdNet/ZstdNet/build/x64/libzstd.dll')
    results = []
    for single in (False, True):
        name = 'single-file' if single else 'apphost'
        output = work/name/'publish'
        command = ['dotnet', 'publish', str(project), '-c', 'Release', '-r', 'win-x64',
                   '--self-contained', 'true', '-p:PublishSingleFile='+str(single).lower(),
                   '-p:IncludeNativeLibrariesForSelfExtract=true', '-p:DebugType=None',
                   '-p:DebugSymbols=false', '-o', str(output), '-v:quiet']
        output.parent.mkdir()
        with (output.parent/'build.log').open('w', encoding='utf-8') as log:
            subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=True)
        stage = output.parent/'isolated'
        if single:
            if {p.name for p in output.iterdir()} != {'CompressionSmoke.exe'}:
                raise ValueError('Standalone release would omit required companion files')
            stage.mkdir()
            shutil.copyfile(output/'CompressionSmoke.exe', stage/'CompressionSmoke.exe')
        else:
            shutil.copytree(output, stage)
        environment = dict(os.environ)
        environment['PATH'] = str(Path(os.environ['SystemRoot'])/'System32')
        environment['DOTNET_BUNDLE_EXTRACT_BASE_DIR'] = str(output.parent/'extract')
        result = subprocess.run([str(stage/'CompressionSmoke.exe'), expected],
                                cwd=stage, env=environment, capture_output=True, text=True)
        (output.parent/'smoke.log').write_text(result.stdout+result.stderr, encoding='utf-8')
        result.check_returncode()
        results.append({'mode': name, 'command': command, 'smoke': result.stdout.strip(),
                        'executable_sha256': digest(stage/'CompressionSmoke.exe')})
    record = {'format': 'bb-compression-publish-acceptance-v1', 'native_sha256': expected,
              'results': results, 'scope': 'Synthetic compression only; not gameplay or complete release acceptance'}
    (work/'verification.json').write_text(json.dumps(record, indent=2)+'\n', encoding='utf-8')
    return record


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True, type=Path)
    parser.add_argument('--work', required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(check(args.source, args.work), indent=2))
