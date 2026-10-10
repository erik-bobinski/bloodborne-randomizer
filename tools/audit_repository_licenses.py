"""Inventory local Git repositories for a distribution/license review.

This produces evidence and review queues, never a compliance certification.
It reads tracked HEAD paths plus current contents, without changing repositories.
Release binaries, remote-only repositories, history, and untracked files require
separate inspection. Pass checkout paths, not a directory to crawl recursively.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit, urlunsplit

GAME_SUFFIXES = ('.dcx', '.emevd', '.bhd', '.bdt', '.tpf', '.flver', '.hkx',
                 '.parambnd', '.paramdefbnd', '.msgbnd', '.fmg', '.bnd', '.rom',
                 '.nsp', '.iso', '.wbfs', '.z64', '.n64')
MANIFEST_NAMES = {'package.json', 'package-lock.json', 'pyproject.toml',
                  'requirements.txt', 'requirements-dev.txt', 'Cargo.toml',
                  'Cargo.lock', 'go.mod', 'go.sum', 'CMakeLists.txt', '.gitmodules',
                  'vcpkg.json', 'packages.lock.json', 'NuGet.Config', 'nuget.config'}


def git(root, *args, binary=False):
    result = subprocess.run(['git', '-C', str(root), *args], capture_output=True)
    if result.returncode:
        raise ValueError(result.stderr.decode(errors='replace').strip())
    return result.stdout if binary else result.stdout.decode('utf-8').strip()


def safe_origin(origin):
    if '://' in origin:
        url = urlsplit(origin)
        return urlunsplit((url.scheme, url.hostname or '', url.path, '', ''))
    return origin


def inspect(root):
    root = Path(root).resolve()
    record = {'audit_checkout': str(root), 'status': 'review-required',
              'scope': 'HEAD paths; current contents if present, otherwise HEAD blob',
              'license_evidence': [], 'dependency_manifests': [],
              'tracked_payload_review': [], 'submodules': []}
    try:
        record['common_git_dir'] = git(root, 'rev-parse', '--path-format=absolute', '--git-common-dir')
        try:
            record['origin'] = safe_origin(git(root, 'remote', 'get-url', 'origin'))
        except ValueError:
            record['origin'] = None
        record['head'] = git(root, 'rev-parse', '--verify', 'HEAD')
        record['tracked_changes'] = git(root, 'status', '--porcelain', '--untracked-files=no').splitlines()
        entries = git(root, 'ls-tree', '-r', '-z', '--full-tree', 'HEAD', binary=True).split(b'\0')
        record['tracked_entry_count'] = len([entry for entry in entries if entry])
        for entry in entries:
            if not entry:
                continue
            metadata, name = entry.split(b'\t', 1)
            mode, kind, oid = metadata.decode().split()
            name = name.decode('utf-8')
            path = root / name
            if kind == 'commit':
                record['submodules'].append({'path': name, 'commit': oid})
                continue
            if kind != 'blob':
                continue
            def contents():
                # Never follow a tracked or local symlink into another directory.
                if mode != '120000' and path.is_file() and not path.is_symlink():
                    return path.read_bytes(), 'checkout'
                return git(root, 'cat-file', 'blob', oid, binary=True), 'HEAD'
            lower, base = name.lower(), path.name.lower()
            reasons = []
            if lower.endswith(GAME_SUFFIXES):
                reasons.append('game-format-extension-review')
            if lower.endswith(('.dll', '.exe', '.so', '.dylib', '.jar')):
                reasons.append('redistributed-binary-review')
            if lower.endswith(('.db', '.sqlite', '.sqlite3')):
                reasons.append('database-content-review')
            if lower.endswith(('.js', '.json')) and mode != '120000':
                size = path.stat().st_size if path.is_file() and not path.is_symlink() else int(git(root, 'cat-file', '-s', oid))
                if size < 40_000_000:
                    raw, _ = contents()
                    if re.search(rb'\$Event\s*\(\s*\d+\s*,', raw):
                        reasons.append('event-source-review')
                    if b'bb-native-event-catalog-v1' in raw:
                        reasons.append('original-native-catalog-review')
            if reasons:
                record['tracked_payload_review'].append({'path': name, 'reasons': reasons, 'head_blob': oid})
            if path.name in MANIFEST_NAMES or lower.endswith(('.csproj', '.fsproj', '.vcxproj')):
                record['dependency_manifests'].append(name)
            if base.startswith(('license', 'copying', 'notice', 'licensing')):
                raw, source = contents()
                record['license_evidence'].append({'path': name, 'sha256': hashlib.sha256(raw).hexdigest(), 'content_source': source})
        record['root_license_present'] = any('/' not in entry['path'] for entry in record['license_evidence'])
    except (ValueError, OSError, UnicodeError) as error:
        record['status'] = 'inspection-incomplete'
        record['error'] = str(error)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--checkout', action='append', type=Path, default=[])
    parser.add_argument('--inventory', type=Path, help='Earlier inventory with repositories/checkouts or audit_checkout entries')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    paths = args.checkout
    if args.inventory:
        for record in json.loads(args.inventory.read_text())['repositories']:
            primary = Path(record.get('primary_root', record.get('audit_checkout', '')))
            paths.append(primary if (primary / '.git').exists() else Path(record['checkouts'][0]))
    if not paths:
        parser.error('pass at least one checkout or an inventory')
    records = [inspect(path) for path in dict.fromkeys(paths)]
    report = {'format': 'repository-license-audit-inventory-v2',
              'status': 'inventory-only-not-compliance-verification', 'repositories': records}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    for record in records:
        print(json.dumps({key: record.get(key) for key in ('audit_checkout', 'status', 'tracked_entry_count', 'root_license_present')}))


if __name__ == '__main__':
    main()
