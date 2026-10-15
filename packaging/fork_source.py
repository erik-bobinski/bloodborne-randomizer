"""Export pinned BBLauncher and recursive dependency source with binary receipts.

The vendored static Qt SDK and unused WebView2 SDK are not source inputs to our
dynamic Qt build. Qt's matching original source archives are supplied separately.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import shutil
import subprocess
import tarfile
import zipfile
import stat
from pathlib import Path, PurePosixPath


def git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args])


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def snapshot_lock():
    lock = json.loads(Path(__file__).with_name('bblauncher-source-lock.json').read_text())
    pin = Path(__file__).with_name('bblauncher-ref.txt').read_text().strip()
    if lock['revision'] != pin:
        raise ValueError('Reviewed source snapshot does not match the launcher pin')
    return lock


def verify_snapshot(root: Path, archive_path: Path):
    """Check an unpacked, content-addressed source snapshot without inventing Git history."""
    root, archive_path = Path(root).resolve(), Path(archive_path)
    lock = snapshot_lock()
    if sha(archive_path) != lock['sha256'] or archive_path.stat().st_size != lock['bytes']:
        raise ValueError('Reviewed fork source archive hash/size mismatch')
    expected = set()
    with zipfile.ZipFile(archive_path) as archive:
        for member in archive.infolist():
            name = PurePosixPath(member.filename)
            if name.is_absolute() or '..' in name.parts or ':' in member.filename:
                raise ValueError('Unsafe fork source path')
            expected.add(member.filename)
            target = root.joinpath(*name.parts)
            raw = archive.read(member)
            if stat.S_ISLNK(member.external_attr >> 16):
                referent = (target.parent / raw.decode()).resolve()
                if not referent.is_relative_to(root) or not referent.is_file():
                    raise ValueError(f'Unsafe or unsupported source link: {name}')
                raw = referent.read_bytes()
            if not target.is_file() or target.read_bytes() != raw:
                raise ValueError(f'Fork snapshot source changed: {name}')
    actual = {path.relative_to(root).as_posix() for path in root.rglob('*') if path.is_file()}
    if actual != expected:
        raise ValueError(f'Fork snapshot has unexpected source files: {sorted(actual - expected)[:10]}')
    return lock


def record_snapshot_build(root: Path, archive: Path, binary: Path):
    lock = verify_snapshot(root, archive)
    receipt = {'format': 'bb-fork-snapshot-build-v1', 'revision': lock['revision'],
               'source_archive_sha256': lock['sha256'], 'binary_sha256': sha(binary)}
    (binary.parent / 'fork-source-build.json').write_text(json.dumps(receipt, indent=2) + '\n')
    return receipt


def export_snapshot(root: Path, archive_path: Path, binary: Path, output: Path):
    lock = verify_snapshot(root, archive_path)
    built = json.loads((binary.parent / 'fork-source-build.json').read_text())
    if (built['revision'] != lock['revision'] or built['source_archive_sha256'] != lock['sha256']
            or built['binary_sha256'] != sha(binary)):
        raise ValueError('Fork snapshot binary/build receipt mismatch')
    output.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(archive_path, output / 'bblauncher-source.zip')
    entries = []
    with zipfile.ZipFile(archive_path) as archive:
        for member in archive.infolist():
            entries.append({'path': member.filename,
                            'sha256': hashlib.sha256(archive.read(member)).hexdigest(),
                            'mode': oct(member.external_attr >> 16)})
    helpers = ['unpack_fork_source.py', 'build_fork_snapshot.ps1', 'README.txt']
    for name in helpers:
        original = 'FORK-SOURCE-README.txt' if name == 'README.txt' else name
        shutil.copyfile(Path(__file__).with_name(original), output / name)
    shutil.copyfile(binary.parent / 'fork-source-build.json', output / 'BUILD-RECEIPT.json')
    receipt = {'format': 'bb-fork-source-v1', 'revision': lock['revision'],
               'source_origin': 'reviewed-source-snapshot',
               'binary_sha256': sha(binary), 'source_archive_sha256': lock['sha256'],
               'repositories': lock['repositories'],
               'omitted': ['qtstatic (unused prebuilt static SDK)', 'WebView2SDK (unused by this dynamic build)'],
               'files': entries, 'helpers': {name: sha(output / name) for name in helpers}}
    (output / 'SOURCE-RECEIPT.json').write_text(json.dumps(receipt, indent=2) + '\n')
    verify(output, binary)
    return receipt


def export(root: Path, binary: Path, output: Path):
    root = root.resolve()
    pin = Path(__file__).with_name('bblauncher-ref.txt').read_text().strip()
    revision = git(root, 'rev-parse', 'HEAD').decode().strip()
    if revision != pin:
        raise ValueError('Fork source does not match the reviewed pin')
    if git(root, 'status', '--porcelain', '--untracked-files=no').strip():
        raise ValueError('Fork source or submodules are modified')
    submodules = git(root, 'submodule', 'status', '--recursive').decode().splitlines()
    if any(line[0] != ' ' for line in submodules):
        raise ValueError('A recursive submodule is missing or at the wrong revision')
    repos = [('', revision)] + [(line.split()[1], line.split()[0]) for line in submodules]
    output.mkdir(parents=True, exist_ok=False)
    archive_path = output / 'bblauncher-source.zip'
    entries = []
    with zipfile.ZipFile(archive_path, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as target:
        for prefix, commit in repos:
            repo = root / prefix
            args = ['archive', '--format=tar', commit]
            if not prefix:
                args += ['--', '.', ':(exclude)qtstatic', ':(exclude)WebView2SDK']
            raw = git(repo, *args)
            with tarfile.open(fileobj=io.BytesIO(raw)) as source:
                for member in source:
                    if member.isdir():
                        continue
                    name = PurePosixPath(prefix, member.name).as_posix()
                    if PurePosixPath(name).is_absolute() or '..' in PurePosixPath(name).parts:
                        raise ValueError(f'Unsafe source path: {name}')
                    if member.issym():
                        # Preserve upstream source links in ZIP metadata; the
                        # unpack helper validates their target before restoring.
                        content = member.linkname.encode()
                        mode = 0o120777
                    elif member.isfile():
                        content = source.extractfile(member).read()
                        mode = 0o100000 | member.mode
                    else:
                        raise ValueError(f'Unsupported source entry: {name}')
                    info = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
                    info.create_system = 3
                    info.external_attr = mode << 16
                    info.compress_type = zipfile.ZIP_DEFLATED
                    target.writestr(info, content)
                    entries.append({'path': name, 'sha256': hashlib.sha256(content).hexdigest(), 'mode': oct(mode)})
    shutil.copyfile(Path(__file__).with_name('unpack_fork_source.py'), output / 'unpack_fork_source.py')
    shutil.copyfile(Path(__file__).with_name('build_fork_snapshot.ps1'), output / 'build_fork_snapshot.ps1')
    shutil.copyfile(Path(__file__).with_name('FORK-SOURCE-README.txt'), output / 'README.txt')
    receipt = {'format': 'bb-fork-source-v1', 'revision': revision,
               'binary_sha256': sha(binary), 'source_archive_sha256': sha(archive_path),
               'repositories': [{'path': path, 'revision': commit} for path, commit in repos],
               'omitted': ['qtstatic (unused prebuilt static SDK)', 'WebView2SDK (unused by this dynamic build)'],
               'files': entries,
               'helpers': {name: sha(output / name) for name in ['unpack_fork_source.py', 'build_fork_snapshot.ps1', 'README.txt']}}
    (output / 'SOURCE-RECEIPT.json').write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
    verify(output, binary)
    return receipt


def verify(source: Path, binary: Path):
    receipt = json.loads((source / 'SOURCE-RECEIPT.json').read_text(encoding='utf-8'))
    if sha(binary) != receipt['binary_sha256'] or sha(source / 'bblauncher-source.zip') != receipt['source_archive_sha256']:
        raise ValueError('Fork binary/source mismatch')
    for name, digest in receipt['helpers'].items():
        if name not in {'unpack_fork_source.py', 'build_fork_snapshot.ps1', 'README.txt'} or sha(source / name) != digest:
            raise ValueError('Source build helper changed')
    with zipfile.ZipFile(source / 'bblauncher-source.zip') as archive:
        expected = {row['path']: row for row in receipt['files']}
        if len(expected) != len(receipt['files']) or len(archive.namelist()) != len(expected) or set(archive.namelist()) != set(expected):
            raise ValueError('Source file inventory mismatch')
        for member in archive.infolist():
            row = expected[member.filename]
            if hashlib.sha256(archive.read(member)).hexdigest() != row['sha256'] or oct(member.external_attr >> 16) != row['mode']:
                raise ValueError(f'Source changed: {member.filename}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=['export', 'verify', 'check-snapshot', 'record-snapshot-build'])
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--binary', type=Path)
    parser.add_argument('--snapshot', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.operation == 'check-snapshot':
        if args.snapshot is None:
            parser.error('--snapshot is required')
        print(json.dumps(verify_snapshot(args.source, args.snapshot)))
    elif args.operation == 'record-snapshot-build':
        if args.snapshot is None or args.binary is None:
            parser.error('--snapshot and --binary are required')
        print(json.dumps(record_snapshot_build(args.source, args.snapshot, args.binary)))
    elif args.operation == 'export':
        if args.output is None:
            parser.error('--output is required for export')
        if args.binary is None:
            parser.error('--binary is required for export')
        result = (export_snapshot(args.source, args.snapshot, args.binary, args.output)
                  if args.snapshot else export(args.source, args.binary, args.output))
        print(f"Exported {len(result['files'])} source files at {result['revision']}")
    else:
        verify(args.source, args.binary)
        print('Fork source/binary receipt verified.')


if __name__ == '__main__':
    main()
