"""Unpack the BBLauncher source snapshot without requiring GitHub or symlink privileges."""
import argparse
import hashlib
import json
import shutil
import stat
import zipfile
from pathlib import Path, PurePosixPath


def unpack(bundle, destination):
    bundle, destination = Path(bundle), Path(destination).resolve()
    receipt = json.loads((bundle / 'SOURCE-RECEIPT.json').read_text(encoding='utf-8'))
    archive = bundle / 'bblauncher-source.zip'
    with archive.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != receipt['source_archive_sha256']:
            raise ValueError('Source archive hash mismatch')
    if destination.exists():
        raise ValueError('Choose a new destination directory')
    links = []
    with zipfile.ZipFile(archive) as source:
        seen = set()
        for member in source.infolist():
            path = PurePosixPath(member.filename)
            if path.is_absolute() or '..' in path.parts or ':' in member.filename or '\\' in member.filename or member.filename in seen:
                raise ValueError(f'Unsafe/duplicate source member: {member.filename}')
            seen.add(member.filename)
            target = destination.joinpath(*path.parts)
            raw = source.read(member)
            target.parent.mkdir(parents=True, exist_ok=True)
            if stat.S_ISLNK(member.external_attr >> 16):
                referent = (target.parent / raw.decode()).resolve()
                if not referent.is_relative_to(destination):
                    raise ValueError(f'Unsafe source link: {member.filename}')
                links.append((target, referent))
            else:
                target.write_bytes(raw)
        while links:
            pending = []
            for target, referent in links:
                if referent.is_file():
                    shutil.copyfile(referent, target)
                elif referent.is_dir():
                    shutil.copytree(referent, target)
                else:
                    pending.append((target, referent))
            if len(pending) == len(links):
                raise ValueError(f'Unresolved source links: {pending}')
            links = pending
    return destination


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    print(unpack(Path(__file__).parent, args.destination))
