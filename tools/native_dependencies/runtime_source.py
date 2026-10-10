"""Inspect runtime source archives against exact Git trees without extracting files."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import stat
import subprocess
import tempfile
import zipfile

RUNTIME_REVISION = '3879076d9a06ce098d37c3882fb1845a6627335b'
RUNTIME_TREE = '7aeff854692459fcaf7c6fa30391c9c342873d76'


def object_hash(kind, data):
    return hashlib.sha1(kind.encode() + b' ' + str(len(data)).encode() + b'\0' + data).hexdigest()


def tree_hash(files):
    root = {}
    for relative, record in files.items():
        parts = PurePosixPath(relative).parts
        directory = root
        for part in parts[:-1]:
            directory = directory.setdefault(part, {})
            if not isinstance(directory, dict):
                raise ValueError('Source file/directory collision')
        if parts[-1] in directory:
            raise ValueError('Duplicate source tree entry')
        directory[parts[-1]] = (record['mode'], record['blob'])

    def digest(directory):
        chunks = []
        for name, value in sorted(directory.items(), key=lambda item:
                                  (item[0] + ('/' if isinstance(item[1], dict) else '')).encode('utf-8')):
            mode, sha = ('40000', digest(value)) if isinstance(value, dict) else value
            chunks.append(mode.encode() + b' ' + name.encode('utf-8') + b'\0' + bytes.fromhex(sha))
        return object_hash('tree', b''.join(chunks))
    return digest(root)


def inspect(archive_path, prefix=None, expected_tree=None):
    files = {}
    prefix = prefix or 'runtime-' + RUNTIME_REVISION
    expected_tree = expected_tree or RUNTIME_TREE
    with zipfile.ZipFile(archive_path) as archive:
        for entry in archive.infolist():
            path = PurePosixPath(entry.filename)
            if (path.is_absolute() or '..' in path.parts or '\\' in entry.filename
                    or not path.parts or path.parts[0] != prefix):
                raise ValueError('Unexpected source archive path: ' + entry.filename)
            if entry.is_dir():
                continue
            relative = '/'.join(path.parts[1:])
            if not relative or relative in files:
                raise ValueError('Duplicate or empty source path')
            mode = entry.external_attr >> 16
            if stat.S_ISLNK(mode):
                git_mode = '120000'
            elif stat.S_ISREG(mode) or (entry.create_system == 0 and mode == 0):
                git_mode = '100755' if mode & 0o111 else '100644'
            else:
                raise ValueError('Unsupported source archive mode: ' + relative)
            data = archive.read(entry)
            files[relative] = {'mode': git_mode, 'blob': object_hash('blob', data),
                               'sha256': hashlib.sha256(data).hexdigest(), 'size': len(data)}
    actual = tree_hash(files)
    if actual != expected_tree:
        raise ValueError('Runtime archive does not reproduce the pinned Git tree: ' + actual)
    return {'format': 'bb-runtime-source-inventory-v1', 'revision': RUNTIME_REVISION,
            'git_tree': actual, 'files': files}


def prepare(download, output):
    """Restore Git blob bytes after GitHub archive EOL conversion."""
    pin = json.loads(Path(__file__).with_name('runtime-source-pin.json').read_text(encoding='utf-8'))
    if output.exists():
        raise ValueError('Exact runtime source output must be new')
    if hashlib.file_digest(download.open('rb'), 'sha256').hexdigest() != pin['download_sha256']:
        raise ValueError('Runtime download differs from reviewed archive')
    inventory = inspect(download, expected_tree=pin['download_tree'])['files']
    restore = set(pin['restore_lf'])
    if not restore <= inventory.keys():
        raise ValueError('Runtime archive lacks expected transformed files')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='runtime-source-', dir=output.parent) as temp:
        candidate = Path(temp)/'source.zip'
        with zipfile.ZipFile(download) as archive, zipfile.ZipFile(candidate, 'w', zipfile.ZIP_DEFLATED) as target:
            for entry in archive.infolist():
                if entry.is_dir():
                    continue
                relative = entry.filename.split('/', 1)[1]
                data = archive.read(entry)
                if relative in restore:
                    data = data.replace(b'\r\n', b'\n')
                info = zipfile.ZipInfo('runtime/'+relative, (1980, 1, 1, 0, 0, 0))
                info.create_system = 3
                info.external_attr = int(inventory[relative]['mode'], 8) << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                target.writestr(info, data)
        result = inspect(candidate, prefix='runtime')
        checksum = hashlib.file_digest(candidate.open('rb'), 'sha256').hexdigest()
        if checksum != pin['exact_source_sha256']:
            raise ValueError('Exact runtime source archive differs from reviewed output')
        candidate.rename(output)
    return {'revision': RUNTIME_REVISION, 'git_tree': result['git_tree'],
            'files': len(result['files']), 'sha256': checksum}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--download', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(prepare(args.download, args.output), indent=2))
