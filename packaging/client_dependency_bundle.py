"""Collect verified registry sources/notices for an observed client build.

This is a dependency material collector, not a release approval. Workspace/Git
sources and compiler/runtime provenance need separate verification.
"""
import argparse
import importlib.util
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import tarfile
import tomllib

MATERIALS = Path(__file__).with_name('client_dependency_materials')


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def member_relative(name, prefix):
    path = PurePosixPath(name)
    if (path.is_absolute() or '..' in path.parts or '\\' in name or ':' in name
            or not path.parts or path.parts[0] != prefix or len(path.parts) < 2):
        raise ValueError('Unsafe registry source member: ' + name)
    return '/'.join(path.parts[1:])


def notice_name(name):
    name = PurePosixPath(name).name.lower()
    return (any(word in name for word in ('license', 'licence', 'copying', 'notice', 'copyright'))
            or name in ('ofl.txt', 'ufl.txt', 'hack-regular.txt'))


def verify(output, binary):
    output, binary = output.resolve(), binary.resolve()
    record = json.loads((output/'provenance.json').read_text(encoding='utf-8'))
    if record.get('format') != 'bb-client-dependency-materials-v2':
        raise ValueError('Unsupported client dependency bundle format')
    if digest(binary) != record['binary_sha256']:
        raise ValueError('Client binary differs from dependency build receipt')
    for name, expected in record['files'].items():
        path = output/name
        if (not path.resolve().is_relative_to(output) or path.is_symlink()
                or not path.is_file() or digest(path) != expected):
            raise ValueError('Client dependency material changed: '+name)
    actual = set()
    for path in output.rglob('*'):
        if path.is_symlink():
            raise ValueError('Client dependency material contains a symlink')
        if path.is_file():
            actual.add(path.relative_to(output).as_posix())
    if actual != set(record['files']) | {'provenance.json'}:
        raise ValueError('Client dependency material inventory changed')
    return record


def collect(repository, metadata, build_messages, build_receipt, output):
    repository, output = repository.resolve(), output.resolve()
    if output.exists():
        raise ValueError('Dependency material output must be new')
    messages = [json.loads(line) for line in build_messages.read_text(encoding='utf-8-sig').splitlines()
                if line.startswith('{')]
    finished = [m for m in messages if m.get('reason') == 'build-finished']
    if not finished or not finished[-1]['success']:
        raise ValueError('Successful Cargo build evidence is required')
    artifacts = [m for m in messages if m.get('reason') == 'compiler-artifact']
    ids = {m['package_id'] for m in artifacts}
    data = json.loads(metadata.read_text(encoding='utf-8-sig'))
    selected = [p for p in data['packages'] if p['id'] in ids]
    if {p['id'] for p in selected} != ids:
        raise ValueError('Build and metadata package identities differ')
    lock = tomllib.loads((repository/'Cargo.lock').read_text(encoding='utf-8'))['package']
    git = ['git', '-C', str(repository)]
    revision = subprocess.check_output(git+['rev-parse', 'HEAD'], text=True).strip()
    subprocess.run(git+['diff', '--exit-code', 'HEAD', '--'], check=True, capture_output=True)
    receipt = json.loads(build_receipt.read_text(encoding='utf-8'))
    if receipt['client_revision'] != revision or set(receipt['compiled_package_ids']) != ids:
        raise ValueError('Client receipt differs from source or compiled package identities')
    binary = Path(receipt['binary'])
    executables = [Path(item['executable']).resolve() for item in artifacts
                   if item.get('executable') and item.get('target', {}).get('name') == 'bb-ap-client']
    if executables != [binary.resolve()]:
        raise ValueError('Client receipt does not identify the executable reported by Cargo')
    if digest(binary) != receipt['sha256']:
        raise ValueError('Client binary differs from build receipt')
    output.mkdir(parents=True)
    rows = []
    for package in selected:
        row = {key: package[key] for key in ('id', 'name', 'version', 'source', 'license')}
        if not (package['source'] or '').startswith('registry+'):
            row['status'] = 'separate-source-review-required'
            rows.append(row)
            continue
        directory = Path(package['manifest_path']).parent
        prefix = package['name']+'-'+package['version']
        archive = directory.parents[2]/'cache'/directory.parent.name/(prefix+'.crate')
        entries = [p for p in lock if (p['name'], p['version'], p.get('source')) ==
                   (package['name'], package['version'], package['source'])]
        if len(entries) != 1 or digest(archive) != entries[0]['checksum']:
            raise ValueError('Registry archive differs from Cargo.lock: '+prefix)
        seen, notices = set(), []
        with tarfile.open(archive, 'r:gz') as contents:
            for entry in contents:
                if entry.isdir():
                    continue
                if not entry.isfile():
                    raise ValueError('Registry archive contains a special member: '+entry.name)
                relative = member_relative(entry.name, prefix)
                if relative in seen:
                    raise ValueError('Duplicate registry archive member: '+entry.name)
                seen.add(relative)
                payload = contents.extractfile(entry).read()
                checksum = hashlib.sha256(payload).hexdigest()
                cached = directory/relative
                if (not cached.resolve().is_relative_to(directory.resolve())
                        or not cached.is_file() or digest(cached) != checksum):
                    raise ValueError('Extracted build input differs: '+prefix+'/'+relative)
                if notice_name(relative):
                    target = output/'notices'/prefix/relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(payload)
                    notices.append(target.relative_to(output).as_posix())
        target = output/'sources/registry'/archive.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(archive, target)
        if digest(target) != entries[0]['checksum']:
            raise ValueError('Source copy changed: '+prefix)
        row.update(archive=target.relative_to(output).as_posix(), sha256=entries[0]['checksum'],
                   source_files=len(seen), notices=notices, status='registry-source-bytes-verified')
        rows.append(row)
    rust_materials = MATERIALS/'rust-standard-library/provenance.json'
    if rust_materials.is_file():
        rust_record = json.loads(rust_materials.read_text(encoding='utf-8'))
        if receipt.get('rustc_verbose') != rust_record['rustc_verbose']:
            raise ValueError('Client compiler differs from Rust standard-library notices')
        for name, expected in rust_record['notice_files'].items():
            notice = rust_materials.parent/name
            if (not notice.resolve().is_relative_to(rust_materials.parent.resolve())
                    or not notice.is_file() or digest(notice) != expected):
                raise ValueError('Rust standard-library notice changed: '+name)
    shutil.copytree(MATERIALS, output/'supplemental')
    script = Path(__file__).with_name('client_workspace_source.py')
    spec = importlib.util.spec_from_file_location('client_workspace_source', script)
    workspace_source = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(workspace_source)
    members = [Path(p['manifest_path']).parent.resolve().relative_to(repository).as_posix()
               for p in selected if p['source'] is None]
    if members:
        workspace_profile = workspace_source.prepare(repository, revision, members, output/'sources/workspace')
    else:
        workspace_profile = None
    shutil.copyfile(script, output/'client_workspace_source.py')
    shutil.copyfile(repository/'Cargo.lock', output/'Cargo.lock')
    shutil.copyfile(build_receipt, output/'client-build-receipt.json')
    record = {'format': 'bb-client-dependency-materials-v2', 'client_revision': revision,
              'binary_sha256': receipt['sha256'],
              'workspace_profile': workspace_profile,
              'build_messages_sha256': digest(build_messages), 'metadata_sha256': digest(metadata),
              'packages': rows,
              'scope': 'Verified registry source bytes and discovered notices. Supplemental coverage, '
                       'Git/workspace sources, vendored notices, compiler/runtime and final binary '
                       'distribution remain separate requirements.',
              'files': {p.relative_to(output).as_posix(): digest(p)
                        for p in sorted(output.rglob('*')) if p.is_file()}}
    (output/'provenance.json').write_text(json.dumps(record, indent=2)+'\n', encoding='utf-8')
    verify(output, binary)
    return record


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify', type=Path, help='Verify an existing material bundle')
    parser.add_argument('--binary', type=Path)
    parser.add_argument('--revision', help='Require this source revision when verifying')
    for name in ('repository', 'metadata', 'build-messages', 'build-receipt', 'output'):
        parser.add_argument('--'+name, type=Path)
    args = parser.parse_args()
    if args.verify:
        if not args.binary:
            parser.error('--verify requires --binary')
        result = verify(args.verify, args.binary)
        if args.revision and result['client_revision'] != args.revision:
            raise ValueError('Client revision differs from package revision')
        print('Verified', len(result['files']), 'client material files')
    else:
        if not all((args.repository, args.metadata, args.build_messages, args.build_receipt, args.output)):
            parser.error('Collection requires repository, metadata, build messages, receipt and output')
        result = collect(args.repository, args.metadata, args.build_messages, args.build_receipt, args.output)
        print('Collected dependency materials for', len(result['packages']), 'compiled packages')
