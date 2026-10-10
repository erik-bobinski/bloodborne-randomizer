"""Bundle reviewed Qt source, original notices and deployed-file provenance."""
import argparse
import hashlib
import json
import re
import shutil
import zipfile
from pathlib import Path, PurePosixPath


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def collect(sdk, archives, package):
    sdk, archives, package = map(Path, (sdk, archives, package))
    lock_path = Path(__file__).with_name('qt-source-lock.json')
    lock = json.loads(lock_path.read_text())
    for entry in lock['archives']:
        sbom = sdk / 'sbom' / (entry['module'] + '-6.10.0.spdx.json')
        if sbom.is_file():
            packages = json.loads(sbom.read_text())['packages']
            module = next(p for p in packages if p['name'] == entry['module'])
            location = module.get('downloadLocation', '')
            if '@' in location and location.rsplit('@', 1)[1] != entry['revision']:
                raise ValueError(f"Qt SDK/source revision mismatch: {entry['module']}")
    output = package / 'source-qt'
    output.mkdir(exist_ok=False)
    notices = package / 'licenses' / 'qt-source-notices'
    notice_records = []
    for entry in lock['archives']:
        archive = archives / entry['name']
        if sha(archive) != entry['sha256'] or archive.stat().st_size != entry['bytes']:
            raise ValueError(f'Qt source archive mismatch: {archive}')
        shutil.copyfile(archive, output / entry['name'])
        with zipfile.ZipFile(archive) as source:
            for item in source.infolist():
                path = PurePosixPath(item.filename)
                if item.is_dir():
                    continue
                # Official module ZIPs are already rooted at the module. The
                # exact QML snapshot is a Git archive with an explicit prefix.
                relative = (PurePosixPath(*path.parts[1:]) if entry['module'] == 'qtdeclarative' else path)
                if '..' in relative.parts or relative.is_absolute() or ':' in str(relative):
                    raise ValueError('Unsafe Qt source member')
                if not (re.search(r'(license|licence|copying|copyright|notice|authors|ftl|readme|credits)', path.name, re.I)
                        or path.name == 'qt_attribution.json' or 'LICENSES' in path.parts):
                    continue
                # QDoc attribution files allow multiline strings that strict
                # JSON rejects. Preserve their exact bytes as readable notices.
                if path.name == 'qt_attribution.json':
                    relative = relative.with_suffix('.json.txt')
                dest = notices / entry['module'] / str(relative)
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(source.read(item))
                notice_records.append({'path': dest.relative_to(package).as_posix(), 'sha256': sha(dest)})
    shutil.copyfile(lock_path, output / lock_path.name)
    for relative in ['mkspecs/qconfig.pri', 'mkspecs/qmodule.pri',
                     'include/QtCore/qconfig.h', 'include/QtCore/qtcore-config.h',
                     'include/QtGui/qtgui-config.h']:
        original = sdk / relative
        if original.is_file():
            dest = output / 'sdk-build-config' / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(original, dest)
    sbom_output = package / 'licenses' / 'qt-sbom'
    sbom_output.mkdir(parents=True, exist_ok=True)
    for path in (sdk / 'sbom').glob('*'):
        if path.is_file():
            shutil.copyfile(path, sbom_output / path.name)
    binaries = []
    for path in package.rglob('*.dll'):
        rel = path.relative_to(package)
        if rel.parts[0] == 'ap_backend' or path.name.lower().startswith(('vcruntime', 'msvcp', 'concrt')):
            continue
        if path.name.lower().startswith(('avcodec', 'avformat', 'avutil', 'swresample', 'swscale', 'opengl32sw', 'd3dcompiler', 'dxcompiler', 'dxil')):
            raise ValueError(f'Unaudited optional runtime in fork package: {rel}')
        digest = sha(path)
        candidates = [sdk / rel, sdk / 'plugins' / rel, sdk / 'bin' / path.name]
        original = next((p for p in candidates if p.is_file() and sha(p) == digest), None)
        if original is None:
            raise ValueError(f'Qt runtime does not match the installed SDK: {rel}')
        binaries.append({'path': rel.as_posix(), 'sdk_path': original.relative_to(sdk).as_posix(), 'sha256': digest})
    if not binaries:
        raise ValueError('No deployed Qt binaries found')
    (package / 'licenses' / 'QT-CREDITS.txt').write_text(
        'This application uses Qt 6.10.0 dynamically. Qt components are used under their open-source GPL/LGPL options; original module and third-party terms remain in force.\n'
        'Matching Qt source archives and build configuration are in source-qt. Original license texts and copyright notices are in qt-source-notices; Qt attribution inventories are in qt-sbom.\n'
        'This software uses FreeType under the FreeType License (FTL). Portions are copyright (c) The FreeType Project (www.freetype.org). All rights reserved. The original FTL and individual notices are included.\n'
        'Windows supplies Direct3D and the installed WebView2 runtime. No Windows runtime installer, Mesa software OpenGL driver, or FFmpeg runtime is redistributed here.\n', encoding='utf-8')
    records = {'format': 'bb-qt-materials-v1', 'version': lock['version'], 'sources': lock['archives'],
               'runtime_files': binaries, 'original_notices': notice_records}
    (output / 'QT-MATERIALS.json').write_text(json.dumps(records, indent=2) + '\n', encoding='utf-8')
    return records


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--sdk', type=Path, required=True)
    p.add_argument('--archives', type=Path, required=True)
    p.add_argument('--package', type=Path, required=True)
    args = p.parse_args()
    result = collect(args.sdk, args.archives, args.package)
    print(f"Verified {len(result['runtime_files'])} Qt binaries; copied {len(result['original_notices'])} original notices and {len(result['sources'])} source archives.")
