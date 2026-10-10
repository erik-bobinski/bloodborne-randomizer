"""Package pinned upstream dependency sources without modifying source bytes.

This supplies source material, not proof that upstream binaries were built from
it. Native compiler provenance and source-only dependency rebuilds remain gates.
Downloads are explicit build inputs; this module never fetches mutable URLs.
"""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import stat
import tempfile
import urllib.request
import zipfile

PINS = {
    'ZstdNet-1.4.5': {
        'repository': 'skbkontur/ZstdNet',
        'revision': 'c90152918f633e945f163652e6368001556784e7',
        'archive_sha256': 'f252c317b7edabe63742d002e69c07cb162a08fbb573f73875704103389f6a6e',
        'files_manifest_sha256': '9269468f5bf2973185219ddfdfd8c92e3a560a1ccc410df92f11d70b5ab919aa',
        'root': 'ZstdNet-c90152918f633e945f163652e6368001556784e7',
        'omit_prefixes': ['ZstdNet/build/x64/', 'ZstdNet/build/x86/'],
        'required': ['LICENSE', 'ZstdNet/build/LICENSE', 'ZstdNet/ZstdNet.csproj',
                     'ZstdNet/build/ZstdNet.targets', 'ZstdNet/ExternMethods.cs'],
        'basis': 'Release tag v1.4.5.0; its two native DLLs byte-match NuGet 1.4.5.',
    },
    'zstd-1.4.5': {
        'repository': 'facebook/zstd',
        'revision': 'b706286adbba780006a47ef92df0ad7a785666b6',
        'archive_sha256': 'fb16b6e6bf5ccb7f2a62743fb105640cd6c3b12829c0f98e57652987c064976a',
        'files_manifest_sha256': '53657fc14a1d0717661ca7993df2b78b726f9c2e9ac54289e6c9e3a10a6d4935',
        'root': 'zstd-b706286adbba780006a47ef92df0ad7a785666b6',
        'omit_prefixes': [],
        'required': ['LICENSE', 'COPYING', 'build/LICENSE', 'lib/zstd.h',
                     'build/cmake/CMakeLists.txt', 'build/cmake/lib/CMakeLists.txt'],
        'basis': 'Release tag v1.4.5, the version named by ZstdNet release notes; binary correspondence unverified.',
    },
}


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def fetch(downloads):
    """Fetch only immutable reviewed revisions; never expose an unchecked download."""
    downloads.mkdir(parents=True, exist_ok=True)
    for name, pin in PINS.items():
        target = downloads / (name + '.zip')
        if target.exists():
            if target.is_symlink() or digest(target) != pin['archive_sha256']:
                raise ValueError('Existing source archive differs from reviewed pin: ' + name)
            continue
        url = 'https://codeload.github.com/{}/zip/{}'.format(pin['repository'], pin['revision'])
        with tempfile.TemporaryDirectory(prefix='source-download-', dir=downloads) as temp:
            candidate = Path(temp) / 'source.zip'
            request = urllib.request.Request(url, headers={'User-Agent': 'BB-native-source-build'})
            with urllib.request.urlopen(request, timeout=60) as response, candidate.open('wb') as out:
                shutil.copyfileobj(response, out)
            if digest(candidate) != pin['archive_sha256']:
                raise ValueError('Downloaded source archive differs from reviewed pin: ' + name)
            candidate.rename(target)


def inventory_digest(files):
    return hashlib.sha256(json.dumps(files, sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()


def snapshot(archive_path, output, pin):
    if digest(archive_path) != pin['archive_sha256']:
        raise ValueError('Upstream source archive differs from reviewed pin: ' + archive_path.name)
    files, omitted, seen = {}, {}, set()
    with zipfile.ZipFile(archive_path) as archive, zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as target:
        for entry in sorted(archive.infolist(), key=lambda item: item.filename):
            path = PurePosixPath(entry.filename)
            if (path.is_absolute() or '..' in path.parts or ':' in entry.filename
                    or '\\' in entry.filename or not path.parts or path.parts[0] != pin['root']
                    or stat.S_ISLNK(entry.external_attr >> 16)):
                raise ValueError('Unsafe upstream archive member: ' + entry.filename)
            if entry.is_dir():
                continue
            relative = '/'.join(path.parts[1:])
            if not relative or relative in seen:
                raise ValueError('Duplicate or empty upstream member: ' + entry.filename)
            seen.add(relative)
            # Record omitted bytes as well, so the transformation is inspectable.
            data = archive.read(entry)
            checksum = hashlib.sha256(data).hexdigest()
            if any(relative.startswith(prefix) for prefix in pin['omit_prefixes']):
                omitted[relative] = checksum
                continue
            info = zipfile.ZipInfo(relative, (1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | (entry.external_attr >> 16 & 0o777 or 0o644)) << 16
            target.writestr(info, data)
            files[relative] = checksum
    if not set(pin['required']) <= files.keys():
        raise ValueError('Pinned source is missing build inputs or notices')
    if inventory_digest(files) != pin['files_manifest_sha256']:
        raise ValueError('Source transformation differs from reviewed content pin')
    return {'upstream': pin, 'source_zip_sha256': digest(output),
            'files': files, 'omitted_files': omitted}


def collect(downloads, output):
    if output.exists():
        raise ValueError('Dependency source output already exists; use a new directory')
    # All inputs must pass before a partially assembled source bundle is visible.
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='dependency-sources-', dir=output.parent) as tmp:
        stage = Path(tmp)
        records = {}
        for name, pin in PINS.items():
            records[name] = snapshot(downloads/(name+'.zip'), stage/(name+'.zip'), pin)
        (stage/'provenance.json').write_text(json.dumps({
            'format': 'bb-native-dependency-sources-v1', 'packages': records,
            'scope': 'Pinned upstream sources. Not a claim of source-to-binary reproducibility.',
            'omissions': 'ZstdNet precompiled native DLLs only. '
                         'Source bytes and notices are unchanged. ZstdNet native DLLs must be rebuilt '
                         'from zstd sources before a complete source-only dependency build can pass.',
        }, indent=2)+'\n', encoding='utf-8')
        verify(stage)
        shutil.copytree(stage, output)
    return records


def verify(output):
    record = json.loads((output/'provenance.json').read_text(encoding='utf-8'))
    if record.get('format') != 'bb-native-dependency-sources-v1' or set(record['packages']) != set(PINS):
        raise ValueError('Unreviewed dependency source set')
    expected_files = {'provenance.json'} | {name+'.zip' for name in PINS}
    if {p.name for p in output.iterdir()} != expected_files or any(p.is_symlink() for p in output.iterdir()):
        raise ValueError('Dependency source bundle has unexpected files')
    for name, pin in PINS.items():
        package = record['packages'][name]
        if package['upstream'] != pin or digest(output/(name+'.zip')) != package['source_zip_sha256']:
            raise ValueError('Dependency source pin or snapshot changed: ' + name)
        with zipfile.ZipFile(output/(name+'.zip')) as archive:
            files = package['files']
            if inventory_digest(files) != pin['files_manifest_sha256']:
                raise ValueError('Dependency source content differs from reviewed pin: ' + name)
            if len(archive.namelist()) != len(files) or set(archive.namelist()) != set(files):
                raise ValueError('Dependency source inventory changed: ' + name)
            if not set(pin['required']) <= files.keys():
                raise ValueError('Dependency source is missing build inputs or notices: ' + name)
            for relative, expected in files.items():
                if hashlib.sha256(archive.read(relative)).hexdigest() != expected:
                    raise ValueError('Dependency source file changed: ' + name + '/' + relative)
    return record


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--downloads', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--fetch', action='store_true', help='Fetch missing archives by pinned revision and SHA-256')
    args = parser.parse_args()
    if args.fetch:
        fetch(args.downloads)
    collect(args.downloads, args.output)
    print('Pinned dependency source snapshots prepared; binary correspondence remains under review.')
