"""Build the experimental Linux standalone in the recorded Ubuntu container.

Requires a fresh output directory and the reviewed native source snapshot.
This builds a candidate; publication requires separate package/runtime checks.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def run(*args, **kwargs):
    subprocess.run([str(a) for a in args], check=True, **kwargs)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(native_input, output, version):
    if sys.platform != 'linux' or output.exists():
        raise ValueError('Build on Linux into a new output directory')
    output.mkdir(parents=True)
    native = output / 'native-source'
    shutil.copytree(native_input, native)
    # Keep the reviewed library sources; remove Windows-specific build outputs
    # and receipts. The Linux build creates fresh receipts below.
    for name in ('source-manifest.json', 'dependency-builds'):
        p = native / name
        if p.is_dir(): shutil.rmtree(p)
        elif p.exists(): p.unlink()
    for p in list(native.rglob('*')):
        if p.is_file() and p.suffix.lower() in ('.dll', '.exe', '.pdb'):
            p.unlink()
    project = native/'dependencies/ZstdNet/ZstdNet/ZstdNet.csproj'
    tree = ET.parse(project)
    for group in tree.getroot().findall('ItemGroup'):
        for child in list(group):
            if child.tag == 'None' and 'build' in child.get('Include', ''):
                group.remove(child)
    tree.write(project, encoding='utf-8')
    (native/'LINUX-PROFILE.txt').write_text(
        'Modified 2026-10-10: removed Windows binary-copy rules from ZstdNet.\n'
        'Unchanged ZstdNet C# sources dynamically load the bundled source-built libzstd.so.\n'
        'Native tools target linux-x64 with .NET runtime 9.0.20.\n'
        'Windows build provenance is historical; LINUX-BUILD-RECEIPT.json describes this package.\n')
    zstdzip = native/'dependency-sources/zstd-1.4.5.zip'
    with zipfile.ZipFile(zstdzip) as z:
        z.extractall(output/'zstd')
    zstd = output/'zstd/lib'
    if not zstd.is_dir():
        zstd = next((output/'zstd').glob('*/lib'))
    sources = sorted(p for group in ('common','compress','decompress','deprecated','dictBuilder')
                     for p in (zstd/group).glob('*.c'))
    zstdout = output/'libzstd.so'
    zstd_command = ['gcc','-shared','-fPIC','-O2','-pthread','-DZSTD_MULTITHREAD',
                    '-I'+str(zstd), '-I'+str(zstd/'common'), *map(str,sources), '-o',str(zstdout)]
    run(*zstd_command)
    # Runtime source remains the exact shared revision used by runtime 9.0.20.
    commands = []
    for folder, name, delivered in (
        ('bb_suppression_writer','BBSuppressionWriter','BBStandaloneItemWriter'),
        ('bb_enemizer_writer','BBEnemizerWriter','BBStandaloneEnemyWriter')):
        target = output/'published'/delivered
        command = ['dotnet','publish',str(native/f'tools/{folder}/{name}.csproj'),
                   '-c','Release','-r','linux-x64','--self-contained','true',
                   '-p:RuntimeFrameworkVersion=9.0.20','-p:PublishSingleFile=true',
                   '-p:IncludeNativeLibrariesForSelfExtract=true','-p:DebugType=None',
                   '-p:DebugSymbols=false','-p:SoulsFormatsNextRoot='+str(native/'SoulsFormatsNEXT'),
                   '-o',str(target),'-v:minimal']
        run(*command)
        commands.append(command)
    data = [(ROOT/'tools/bb_standalone/award_targets.json','tools/bb_standalone')]
    data += [(p,'worlds/bloodborne') for p in (ROOT/'worlds/bloodborne').iterdir()
             if p.suffix in ('.json','.tsv')]
    data += [(p,'tools/bb_enemizer') for p in (ROOT/'tools/bb_enemizer').glob('*.json')
             if p.name != 'native_event_catalog.json']
    data += [(ROOT/f'research/enemizer/{name}.json','research/enemizer')
             for name in ('enemy_tags','slot_policy','release_contracts','release_spawns',
                          'release_chara','release_wakeup','release_scripted')]
    run(sys.executable, ROOT/'packaging/standalone_version.py', '--release-version',version,
        '--output',output/'version')
    data.append((output/'version/standalone-version.json','.'))
    command = [sys.executable,'-m','PyInstaller', '--noconfirm','--clean',
               '--console','--onedir','--name','BloodborneRandomizer','--paths',str(ROOT),
               '--collect-submodules','tools.bb_enemizer','--hidden-import','tools.bbhost_compat',
               '--distpath',str(output/'dist'),'--workpath',str(output/'pyi-work'),
               '--specpath',str(output/'spec')]
    for name in ('BaseClasses','Options','worlds.AutoWorld','worlds.Files','worlds.LauncherComponents',
                 'worlds.bloodborne.client','bb_launcher','CommonClient','MultiServer','NetUtils'):
        command += ['--exclude-module',name]
    for src,dest in data: command += ['--add-data',str(src)+':'+dest]
    command.append(str(ROOT/'packaging/standalone_entry.py'))
    run(*command)
    package = output/'BloodborneStandaloneRandomizer'
    shutil.copytree(output/'dist/BloodborneRandomizer',package,symlinks=False)
    shutil.copy2(package/'BloodborneRandomizer',package/'BloodborneRandomizerGUI')
    tools = package/'tools'; tools.mkdir()
    for name, delivered in (('BBSuppressionWriter','BBStandaloneItemWriter'),
                            ('BBEnemizerWriter','BBStandaloneEnemyWriter')):
        shutil.copy2(output/'published'/delivered/name,tools/delivered)
    shutil.copy2(zstdout,tools/'libzstd.so')
    for p in list(native.rglob('*')):
        if p.is_dir() and p.name in ('bin','obj'):
            shutil.rmtree(p)
    shutil.copytree(native,tools/'source-native')
    shutil.copytree(ROOT/'licenses',package/'licenses')
    for src,dest in [('LICENSE','LICENSE.txt'),('LICENSING.md','LICENSING.md'),
                     ('docs/STANDALONE-CHANGELOG.md','CHANGELOG.md'),
                     ('packaging/STANDALONE-README.txt','README.txt')]:
        shutil.copy2(ROOT/src,package/dest)
    # The build recipe and editable application sources accompany the native source.
    appsrc = package/'source-app'
    for folder in ('tools','worlds','packaging'):
        for p in (ROOT/folder).rglob('*.py'):
            if '__pycache__' in p.parts: continue
            dest = appsrc/p.relative_to(ROOT); dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(p,dest)
    shutil.copy2(ROOT/'LICENSE',appsrc/'LICENSE')
    receipt = {'format':'bb-linux-native-build-v1','version':version,'commands':commands,
               'zstd_command':zstd_command,'runtime_version':'9.0.20',
               'source_files':{p.relative_to(tools/'source-native').as_posix():digest(p)
                               for p in (tools/'source-native').rglob('*') if p.is_file()},
               'binaries':{p.name:digest(p) for p in tools.iterdir() if p.is_file()}}
    (tools/'LINUX-BUILD-RECEIPT.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(package)


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native-source',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--version',default='1.0.1-rc.1')
    args=parser.parse_args()
    build(args.native_source.resolve(),args.output.resolve(),args.version)
