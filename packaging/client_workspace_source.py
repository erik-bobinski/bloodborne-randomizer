"""Prepare a minimal, source-preserving Cargo workspace from a pinned revision."""
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import tomllib
import zipfile


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare(repository, revision, members, output):
    repository, output = repository.resolve(), output.resolve()
    if output.exists() or output.is_relative_to(repository):
        raise ValueError('Workspace snapshot must be a new directory outside the repository')
    git = ['git', '-C', str(repository)]
    if subprocess.check_output(git+['rev-parse', 'HEAD'], text=True).strip() != revision:
        raise ValueError('Workspace source revision differs from build receipt')
    subprocess.run(git+['diff', '--exit-code', revision, '--'], check=True, capture_output=True)
    members = sorted(set(members))
    if not members:
        raise ValueError('No compiled workspace members')
    for member in members:
        path = PurePosixPath(member)
        if (len(path.parts) != 2 or path.parts[0] != 'crates' or '..' in path.parts
                or '\\' in member or ':' in member):
            raise ValueError('Unexpected workspace member: '+member)
    paths = ['Cargo.toml', 'Cargo.lock', 'rust-toolchain.toml', 'MIT-LICENSE', *members]
    raw = subprocess.check_output(git+['archive', '--format=zip', revision, *paths])
    output.mkdir(parents=True)
    original_hashes = {}
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        for entry in archive.infolist():
            if entry.is_dir():
                continue
            path = output/entry.filename
            if not path.resolve().is_relative_to(output) or (entry.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError('Unsafe workspace source archive member')
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(archive.read(entry))
            original_hashes[entry.filename] = digest(path)
    original = (output/'Cargo.toml').read_bytes()
    text = original.decode('utf-8')
    pattern = r'members = \[.*?\]'
    if len(re.findall(pattern, text, re.S)) != 1:
        raise ValueError('Workspace membership syntax changed; profile needs review')
    profile = re.sub(pattern, 'members = [\n'+''.join('    "'+p+'",\n' for p in members)+']', text, flags=re.S)
    (output/'original-Cargo.toml').write_bytes(original)
    (output/'Cargo.toml').write_bytes(profile.encode('utf-8'))
    (output/'original-Cargo.lock').write_bytes((output/'Cargo.lock').read_bytes())
    with (output/'source-preparation.log').open('w', encoding='utf-8') as log:
        subprocess.run(['cargo', 'metadata', '--offline', '--format-version', '1',
                        '--filter-platform', 'x86_64-pc-windows-msvc'], cwd=output,
                       stdout=subprocess.DEVNULL, stderr=log, check=True)
    key = lambda p: (p['name'], p['version'], p.get('source'))
    before = {key(p): p for p in tomllib.loads((output/'original-Cargo.lock').read_text())['package']}
    after = {key(p): p for p in tomllib.loads((output/'Cargo.lock').read_text())['package']}
    if after.keys() - before.keys() or any(after[k].get('checksum') != before[k].get('checksum') for k in after):
        raise ValueError('Workspace pruning changed locked dependency identities or source checksums')
    for name, checksum in original_hashes.items():
        if name not in ('Cargo.toml', 'Cargo.lock') and digest(output/name) != checksum:
            raise ValueError('Workspace source changed during preparation: '+name)
    record = {'format': 'bb-client-workspace-profile-v1', 'revision': revision, 'members': members,
              'original_archive_sha256': hashlib.sha256(raw).hexdigest(),
              'original_files': original_hashes, 'removed_unused_lock_identities': len(before.keys()-after.keys()),
              'changes': ['Limit workspace membership to compiled client crates; prune unused locked packages.',
                          'Preserve original manifest and lockfile alongside the build profile.'],
              'scope': 'Source preparation only; compiled feature graph and runtime acceptance are separate checks.',
              'files': {p.relative_to(output).as_posix(): digest(p) for p in output.rglob('*') if p.is_file()}}
    (output/'source-profile.json').write_text(json.dumps(record, indent=2)+'\n', encoding='utf-8')
    return record
