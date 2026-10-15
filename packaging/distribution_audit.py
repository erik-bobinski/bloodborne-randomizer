"""Reject known extracted-game payloads before a public archive is created.

This is a packaging regression check, not a legal determination or a complete
binary-content scanner. Native resources must also have a reviewed source build.
"""
from __future__ import annotations
import argparse
import hashlib
import io
import json
import re
import stat
import zipfile
from pathlib import Path, PurePosixPath

GAME_SUFFIXES = ('.dcx', '.emevd', '.msb', '.parambnd', '.paramdefbnd', '.luabnd',
                 '.talkesdbnd', '.esdbnd', '.esd', '.msgbnd', '.fmg', '.bhd', '.bdt',
                 '.tpf', '.flver', '.hkx', '.ffx', '.ffxbnd', '.chrbnd', '.anibnd',
                 '.objbnd', '.partsbnd', '.param', '.paramdef', '.sl2', '.emevd.dcx.js')
EXTRACTED_TABLES = {'standalone_enemy_inventory.tsv', 'standalone_scaling_params.json',
                    'archetype_facts.json', 'boss-event-recipe.json'}
MAX_TEXT_BYTES = 64 * 1024 * 1024
MAX_NESTED_ARCHIVE_BYTES = 256 * 1024 * 1024
MAX_ARCHIVE_BYTES = 2 * 1024 * 1024 * 1024
MAX_ARCHIVE_DEPTH = 4
# Exact reviewed upstream source archives may contain test databases or links.
# This exception is content-addressed; a filename alone never grants it.
REVIEWED_SOURCE_ARCHIVES = {
    'dotnet-runtime-9.0.20-source.zip': 'ef4246dc385daa9efad38f07736afeeed930c0746d68c83db44a1e7da8a1b717',
    # Pinned fork + recursive upstream source: reviewed JSONC/Hugo templates
    # and two relative zstd CLI-test symlinks, not extracted game payloads.
    # Fork 124d59d0: seven first-party source/test files differ from the
    # shipped 1.0.0 snapshot; all 9,208 paths, dependencies and link modes
    # were compared, with no additions or removals.
    'bblauncher-source.zip': 'f31953a2862cda097cfb99038dd461af5bc003ac66a8630fdbf4737bf90e1f36',
}
# Official Qt source archives contain upstream databases, parser fixtures and
# links. Only the individually reviewed, content-addressed source lock qualifies.
_qt_source_lock = Path(__file__).with_name('qt-source-lock.json')
if _qt_source_lock.is_file():
    for _archive in json.loads(_qt_source_lock.read_text(encoding='utf-8'))['archives']:
        REVIEWED_SOURCE_ARCHIVES[_archive['name'].lower()] = _archive['sha256']


def inspect_payload(label, stream, problems, budget, depth=0):
    name = PurePosixPath(label.replace('\\', '/')).name.lower()
    if name in REVIEWED_SOURCE_ARCHIVES:
        checksum = hashlib.file_digest(stream, 'sha256').hexdigest()
        if checksum != REVIEWED_SOURCE_ARCHIVES[name]:
            problems.append(f'{label}: reviewed source archive bytes changed')
        return
    reason = None
    if name.endswith(GAME_SUFFIXES):
        reason = 'game archive or extracted script'
    elif name in EXTRACTED_TABLES or (name.startswith('bb_inputs') and not name.endswith('.py')):
        reason = 'pre-extracted game input'
    elif name.startswith('msb_') and name.endswith('.tsv'):
        reason = 'pre-extracted map table'
    head = stream.read(16)
    if head == b'SQLite format 3\x00':
        reason = 'SQLite payload requires removal or an explicit content review'
    if name.endswith(('.json', '.js')):
        raw = head + stream.read(MAX_TEXT_BYTES + 1)
        if len(raw) > MAX_TEXT_BYTES:
            reason = 'text payload exceeds inspection limit; review required'
        else:
            try:
                text = raw.decode('utf-8-sig')
                data = json.loads(text) if name.endswith('.json') else None
            except (ValueError, UnicodeError):
                reason = 'unreadable text payload'
            else:
                if isinstance(data, dict) and data.get('format') == 'bb-native-event-catalog-v1':
                    reason = 'legacy native catalog contains original event bodies'
                if re.search(r'\$Event\s*\(\s*\d+\s*,', text) or '"arg_data"' in text:
                    reason = 'event source or complete instruction records'
    if reason:
        problems.append(f'{label}: {reason}')
    if head.startswith((b'PK\x03\x04', b'PK\x05\x06')) or name.endswith(('.zip', '.apworld', '.whl')):
        if depth >= MAX_ARCHIVE_DEPTH:
            problems.append(f'{label}: archive nesting exceeds inspection limit')
            return
        stream.seek(0)
        raw = stream.read(MAX_NESTED_ARCHIVE_BYTES + 1)
        if len(raw) > MAX_NESTED_ARCHIVE_BYTES:
            problems.append(f'{label}: nested archive exceeds inspection limit; unpack for review')
            return
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                for member in archive.infolist():
                    child = f'{label}!/{member.filename}'
                    parts = PurePosixPath(member.filename.replace('\\', '/'))
                    if parts.is_absolute() or '..' in parts.parts or ':' in member.filename:
                        problems.append(f'{child}: unsafe archive path')
                        continue
                    if stat.S_ISLNK(member.external_attr >> 16):
                        problems.append(f'{child}: symbolic link')
                        continue
                    if member.is_dir():
                        continue
                    budget[0] += member.file_size
                    if budget[0] > MAX_ARCHIVE_BYTES:
                        problems.append(f'{label}: archive inspection size budget exceeded')
                        return
                    with archive.open(member) as entry:
                        inspect_payload(child, entry, problems, budget, depth + 1)
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError, EOFError) as error:
            problems.append(f'{label}: unreadable archive: {error}')


def violations(root: Path) -> list[str]:
    root = Path(root)
    if not root.is_dir():
        raise ValueError(f'Package directory does not exist: {root}')
    problems = []
    budget = [0]
    for path in sorted(root.rglob('*')):
        if path.is_symlink():
            problems.append(f'{path.relative_to(root)}: symbolic link')
            continue
        if not path.is_file():
            continue
        with path.open('rb') as stream:
            inspect_payload(path.relative_to(root).as_posix(), stream, problems, budget)
    return problems


def require_clean(root: Path) -> None:
    found = violations(root)
    if found:
        raise ValueError('Distribution contains unreviewed game inputs:\n' + '\n'.join(found))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package', type=Path)
    args = parser.parse_args()
    if not args.package.is_dir():
        parser.error('package must be an existing directory')
    require_clean(args.package)
    print('Known extracted-game payload checks passed.')


if __name__ == '__main__':
    main()
