"""Restore reviewed research fixtures from an owner's local private backup."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def restore(repository: Path, source: Path, manifest: Path) -> int:
    repository, source = Path(repository).resolve(), Path(source).resolve()
    data = json.loads(Path(manifest).read_text(encoding='utf-8'))
    if data.get('format') != 'bb-private-research-inputs-v1' or not data.get('files'):
        raise ValueError('unsupported or empty private input manifest')
    pending, seen = [], set()
    for record in data['files']:
        relative = PurePosixPath(record['path'])
        if (relative.is_absolute() or '..' in relative.parts or ':' in str(relative)
                or '\\' in str(relative) or str(relative) in seen):
            raise ValueError('unsafe or duplicate private input path')
        seen.add(str(relative))
        original, target = source / relative, repository / relative
        if (not original.resolve().is_relative_to(source)
                or not target.resolve().is_relative_to(repository)
                or original.is_symlink() or target.is_symlink()):
            raise ValueError('private input path escapes its root')
        tracked = subprocess.run(['git', '-C', str(repository), 'ls-files', '--error-unmatch',
                                  '--', str(relative)], capture_output=True)
        ignored = subprocess.run(['git', '-C', str(repository), 'check-ignore', '--quiet',
                                  '--', str(relative)])
        if tracked.returncode != 1 or ignored.returncode != 0:
            raise ValueError(f'{relative}: target must be untracked and ignored')
        raw = original.read_bytes()
        if len(raw) != record['size'] or hashlib.sha256(raw).hexdigest() != record['sha256']:
            raise ValueError(f'{relative}: private backup differs from reviewed digest')
        if target.exists():
            if target.read_bytes() != raw:
                raise ValueError(f'{relative}: existing local input differs; refusing overwrite')
        else:
            pending.append((target, raw))
    # Validate the complete set before writing any missing files.
    for target, raw in pending:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('xb') as output:
            output.write(raw)
    return len(pending)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    args = parser.parse_args()
    count = restore(ROOT, args.source, ROOT / 'research/private-inputs-manifest.json')
    print(f'Verified private inputs; restored {count} missing local files. Nothing added to Git.')


if __name__ == '__main__':
    main()
