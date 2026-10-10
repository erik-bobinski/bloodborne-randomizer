"""Finish source materials and inventory an unpublished Linux candidate."""
import hashlib
import json
from pathlib import Path
import shutil
import sys

ROOT=Path(__file__).resolve().parents[1]
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()


def prepare(package, dockerfile):
    app=package/'source-app'
    for p in (package/'_internal').rglob('*'):
        rel=p.relative_to(package/'_internal')
        if p.is_file() and rel.parts[0] in ('tools','research','worlds'):
            dst=app/rel;dst.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,dst)
    for folder in ('licenses','docs'):
        if folder=='licenses': shutil.copytree(ROOT/folder,app/folder,dirs_exist_ok=True)
        else:
            (app/folder).mkdir(exist_ok=True)
            shutil.copy2(ROOT/'docs/STANDALONE-CHANGELOG.md',app/'docs/STANDALONE-CHANGELOG.md')
    for p in (ROOT/'packaging').glob('*'):
        if p.suffix in ('.py','.txt'):shutil.copy2(p,app/'packaging'/p.name)
    for name in ('LICENSE','LICENSING.md'):shutil.copy2(ROOT/name,app/name)
    shutil.copy2(dockerfile,app/'Dockerfile')
    (package/'README-Linux.txt').write_text('''Bloodborne Standalone Randomizer 1.0.1-rc.1 — experimental Linux x86_64

Built on Ubuntu 24.04. Requires glibc 2.39 or newer, OpenSSL 3, ICU,
zlib, and an X11 display (XWayland works on Wayland desktops).
Python and .NET do not need to be installed. Linux gameplay is unverified.

Extract the entire tar.gz archive, preserving executable permissions:
  tar -xzf BloodborneStandaloneRandomizer-1.0.1-rc.1-linux-x64.tar.gz
  cd BloodborneStandaloneRandomizer
  ./BloodborneRandomizerGUI

The CLI is ./BloodborneRandomizer build|export|verify --help.
Select your own unpacked game and update. Original game files and decompiled
event scripts are not included. Keep tools and _internal beside the programs.
Settings use ${XDG_DATA_HOME:-$HOME/.local/share}/BloodborneRandomizer.
BBLauncher and shadPS4 are separate. See README.txt for randomizer usage.

The app is MIT; the two linked SoulsFormatsNEXT native writers are GPLv3.
Their corresponding source is tools/source-native. Dependency/runtime sources
and original notices accompany the package. No GitHub availability is required.
The prior experimental archive remains withdrawn.
''',encoding='utf-8')
    (app/'BUILD-LINUX.txt').write_text('''Build from the delivered source on an x86_64 Linux Docker host:
  docker build -t bb-standalone-build .
  docker run --rm -v "$PWD:/app" -v "$PWD/../tools/source-native:/native:ro" \\
    -v "$PWD/../rebuild:/out" -w /app bb-standalone-build \\
    python packaging/build_standalone_linux.py --native-source /native --output /out/candidate

The output directory must be new. The recipe builds libzstd and both native
writers from source, then freezes the Python app. Building requires network
access for the SDK/container and NuGet restore. linux_runtime_materials.py
collects source archives and notices from the actual build environment before
prepare_linux_candidate.py inventories a candidate. Run the distribution audit
and smoke_standalone_package.py before creating a release archive.
''',encoding='utf-8')
    native=package/'tools/source-native'
    runtime_package=native/'linux-dependency-packages/microsoft.netcore.app.runtime.linux-x64.9.0.20.nupkg'
    pin_path=native/'runtime-source/runtime-source-pin.json'
    pin=json.loads(pin_path.read_text())
    pin['package']='Microsoft.NETCore.App.Runtime.linux-x64'
    pin['package_sha256']=sha(runtime_package)
    pin['scope']='Exact source revision matches the shipped Linux runtime package; runtime itself was not rebuilt.'
    for path in (pin_path,native/'tools/native_dependencies/runtime-source-pin.json'):
        path.write_text(json.dumps(pin,indent=2)+'\n')
    (native/'runtime-source/README.txt').write_text(
        'Exact .NET 9.0.20 runtime source identified by the Linux runtime NuGet package.\n'
        'Original source, notices and build scripts are preserved in the source ZIP.\n'
        'For a runtime rebuild on Linux, start with build.sh and upstream docs/workflow.\n'
        'This release verifies source identity; it does not claim a runtime rebuild.\n')
    (native/'BUILD.txt').write_text('See ../../source-app/BUILD-LINUX.txt and the included Linux build recipe.\n'
        'LINUX-BUILD-RECEIPT.json beside this directory records the actual Linux source and binaries.\n')
    for legacy in ('dependency-builds',):
        if (native/legacy).exists():raise ValueError('Unexpected old build receipts')
    receipt_path=package/'tools/LINUX-BUILD-RECEIPT.json'
    receipt=json.loads(receipt_path.read_text())
    for name,digest in receipt['binaries'].items():
        if sha(package/'tools'/name)!=digest:raise ValueError('Native binary changed: '+name)
    receipt['source_files']={p.relative_to(native).as_posix():sha(p) for p in native.rglob('*') if p.is_file()}
    receipt_path.write_text(json.dumps(receipt,indent=2)+'\n')
    for name in ('BloodborneRandomizer','BloodborneRandomizerGUI','tools/BBStandaloneItemWriter','tools/BBStandaloneEnemyWriter'):
        p=package/name
        if p.read_bytes()[:4]!=b'\x7fELF':raise ValueError('Not a Linux executable: '+name)
        p.chmod(0o755)
    manifest={'format':'bb-standalone-package-v1','platform':'linux-x64','product_version':'1.0.1-rc.1',
              'includes_archipelago_runtime':False,'includes_pinned_research_bundle':False,
              'includes_raw_game_data':False,'includes_player_game_files':False,'gameplay_tested':False,
              'files':[{'path':p.relative_to(package).as_posix(),'size':p.stat().st_size,'sha256':sha(p)}
                       for p in sorted(package.rglob('*')) if p.is_file() and p.name!='package-manifest.json']}
    (package/'package-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')


if __name__=='__main__':prepare(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())
