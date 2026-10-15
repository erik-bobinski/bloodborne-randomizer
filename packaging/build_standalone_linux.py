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


def build(native_input, output, version, revision=None):
    if sys.platform != 'linux' or output.exists():
        raise ValueError('Build on Linux into a new output directory')
    output.mkdir(parents=True)
    native = output / 'native-source'
    native.mkdir()
    for folder in ('bb_formats', 'bb_suppression_writer', 'bb_enemizer_writer', 'bb_event_writer'):
        shutil.copytree(ROOT/'tools'/folder, native/'tools'/folder,
                        ignore=shutil.ignore_patterns('bin', 'obj'))
    shutil.copy2(ROOT/'LICENSE', native/'LICENSE')
    (native/'docs').mkdir()
    for spec in (ROOT/'docs').glob('SPEC-cleanroom-*.md'):
        shutil.copy2(spec, native/'docs'/spec.name)
    # Preserve the exact runtime source/notices from the reviewed prior source
    # materials. No old game-format library or binary is used by this build.
    for folder in ('runtime-source',):
        if (native_input/folder).is_dir():
            shutil.copytree(native_input/folder, native/folder)
    commands = []
    for folder, name, delivered in (
        ('bb_suppression_writer','BBSuppressionWriter','BBStandaloneItemWriter'),
        ('bb_enemizer_writer','BBEnemizerWriter','BBStandaloneEnemyWriter')):
        target = output/'published'/delivered
        command = ['dotnet','publish',str(native/f'tools/{folder}/{name}.csproj'),
                   '-c','Release','-r','linux-x64','--self-contained','true',
                   '-p:RuntimeFrameworkVersion=9.0.20','-p:PublishSingleFile=true',
                   '-p:IncludeNativeLibrariesForSelfExtract=true','-p:DebugType=None',
                   '-p:DebugSymbols=false','-o',str(target),'-v:minimal']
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
               'format_library':'MIT BBFormats','runtime_version':'9.0.20',
               'revision':revision or subprocess.check_output(['git','-C',str(ROOT),'rev-parse','HEAD'],text=True).strip(),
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
    parser.add_argument('--revision',help='Immutable source revision when building an exported source tree')
    args=parser.parse_args()
    if args.revision:
        import re
        if not re.fullmatch(r'[0-9a-f]{40}',args.revision):parser.error('--revision must be a full Git SHA')
    build(args.native_source.resolve(),args.output.resolve(),args.version,args.revision)
