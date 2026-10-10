"""Verify and archive an explicitly unsigned BBLauncher remediation candidate.

The normal signed release pipeline retains its separate signature requirement.
"""
import argparse
import hashlib
import json
import zipfile
from pathlib import Path, PurePosixPath

from distribution_audit import require_clean
from fork_source import verify as verify_fork_source


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def finalize(package, output, unsigned=False):
    package, output = Path(package), Path(output)
    if not unsigned:
        raise ValueError('This finalizer requires explicit --unsigned; use the signed finalizer otherwise')
    manifest_path = package / 'candidate-manifest.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8-sig'))
    if manifest['format'] != 'bb-ap-fork-candidate-v1' or not manifest.get('release_version'):
        raise ValueError('A release-labeled fork candidate is required')
    if manifest.get('fork_dirty'):
        raise ValueError('Fork executable must come from the clean pinned source')
    expected = {row['path'].replace('\\', '/'): row for row in manifest['files']}
    actual = {p.relative_to(package).as_posix(): p for p in package.rglob('*') if p.is_file() and p != manifest_path}
    if set(expected) != set(actual):
        raise ValueError(f'Package files changed: added={set(actual)-set(expected)}, removed={set(expected)-set(actual)}')
    for relative, path in actual.items():
        if path.is_symlink() or path.stat().st_size != expected[relative]['size'] or sha(path) != expected[relative]['sha256']:
            raise ValueError(f'Package changed after validation: {relative}')
    verify_fork_source(package / 'source-fork', package / 'BBLauncher-AP.exe')
    qt = json.loads((package / 'source-qt/QT-MATERIALS.json').read_text())
    for row in qt['sources']:
        if sha(package / 'source-qt' / row['name']) != row['sha256']:
            raise ValueError('Qt source changed')
    for row in qt['runtime_files'] + qt['original_notices']:
        if sha(package / row['path']) != row['sha256']:
            raise ValueError('Qt runtime or notice changed')
    require_clean(package)
    manifest['signed'] = False
    manifest['game_tested'] = False
    manifest_path.write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    version = manifest['version']['product_version']
    output.mkdir(parents=True, exist_ok=True)
    archive = output / f'BBLauncher-AP-{version}-win-x64.zip'
    if archive.exists():
        raise ValueError('Do not overwrite an existing release archive')
    files = sorted(p for p in package.rglob('*') if p.is_file())
    with zipfile.ZipFile(archive, 'x', zipfile.ZIP_DEFLATED, compresslevel=6) as target:
        for path in files:
            target.write(path, (PurePosixPath('BBLauncher-AP') / path.relative_to(package).as_posix()).as_posix())
    with zipfile.ZipFile(archive) as target:
        if len(target.namelist()) != len(files) or target.testzip() is not None:
            raise ValueError('Release ZIP integrity failed')
        for path in files:
            relative = 'BBLauncher-AP/' + path.relative_to(package).as_posix()
            with target.open(relative) as entry:
                if hashlib.file_digest(entry, 'sha256').hexdigest() != sha(path):
                    raise ValueError(f'Release archive differs: {relative}')
    digest = sha(archive)
    archive.with_suffix('.zip.sha256').write_text(f'{digest}  {archive.name}\n', encoding='utf-8')
    return {'archive': str(archive.resolve()), 'sha256': digest, 'bytes': archive.stat().st_size,
            'files': len(files), 'signed': False, 'game_tested': False}


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--package', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--unsigned', action='store_true')
    args = p.parse_args()
    print(json.dumps(finalize(args.package, args.output, args.unsigned), indent=2))
