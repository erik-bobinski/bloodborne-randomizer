"""Check the proposed Git source tree for known game payloads.

Reads index blobs, not working files: an ignored local research copy does not
publish, and overwriting a staged payload locally cannot disguise its contents.
This supplements provenance review; it is not a complete copyright scanner.
"""
from __future__ import annotations

import argparse
import io
from pathlib import Path
import subprocess

from distribution_audit import inspect_payload

MAX_BLOB = 256 * 1024 * 1024


def violations(repository: Path) -> list[str]:
    repository = Path(repository).resolve()
    entries = subprocess.check_output(
        ['git', '-C', str(repository), 'ls-files', '--stage', '-z'])
    problems, budget = [], [0]
    with subprocess.Popen(['git', '-C', str(repository), 'cat-file', '--batch'],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as blobs:
        try:
            for entry in entries.split(b'\0'):
                if not entry:
                    continue
                metadata, raw_path = entry.split(b'\t', 1)
                mode, oid, stage = metadata.split()
                path = raw_path.decode('utf-8', errors='surrogateescape')
                if stage != b'0':
                    problems.append(f'{path}: unresolved index conflict')
                    continue
                if mode == b'160000':
                    problems.append(f'{path}: submodule requires a separate source audit')
                    continue
                if mode == b'120000':
                    problems.append(f'{path}: symbolic link requires review')
                    continue
                blobs.stdin.write(oid + b'\n')
                blobs.stdin.flush()
                header = blobs.stdout.readline().split()
                if len(header) != 3 or header[1] != b'blob':
                    raise ValueError(f'Cannot inspect index blob for {path}')
                size = int(header[2])
                if size > MAX_BLOB:
                    raise ValueError(f'{path}: source blob exceeds inspection limit')
                raw = blobs.stdout.read(size)
                if len(raw) != size or blobs.stdout.read(1) != b'\n':
                    raise ValueError(f'Incomplete index blob for {path}')
                inspect_payload(path, io.BytesIO(raw), problems, budget)
        finally:
            blobs.stdin.close()
            # Terminate on an early inspection error rather than waiting on a
            # writer whose pipe may still contain an oversized blob.
            if blobs.poll() is None:
                blobs.terminate()
            blobs.wait()
    return problems


def require_clean(repository: Path) -> None:
    problems = violations(repository)
    if problems:
        raise ValueError('Source contains unreviewed payloads:\n' + '\n'.join(problems))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('repository', nargs='?', type=Path, default=Path.cwd())
    args = parser.parse_args()
    require_clean(args.repository)
    print('Known extracted-game payload checks passed for the Git index.')


if __name__ == '__main__':
    main()
