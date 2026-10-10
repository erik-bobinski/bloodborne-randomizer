"""Build the pinned Windows client and collect its observed dependency materials."""
import argparse
import json
import os
from pathlib import Path
import subprocess

from client_dependency_bundle import collect, digest

PACKAGING = Path(__file__).resolve().parent


def build(repository, work, output, toolchain):
    repository, work, output = repository.resolve(), work.resolve(), output.resolve()
    if work.exists() or output.exists():
        raise ValueError('Client evidence and materials outputs must be new directories')
    revision = subprocess.check_output(['git', '-C', str(repository), 'rev-parse', 'HEAD'], text=True).strip()
    historical_pin = (PACKAGING/'client-ref.txt').read_text().strip()
    source_map = json.loads((PACKAGING/'client-public-source.json').read_text())
    if source_map['historical_client_revision'] != historical_pin:
        raise ValueError('Public client source mapping differs from reviewed historical pin')
    if revision not in {historical_pin, source_map['public_source_revision']}:
        raise ValueError('Client revision differs from reviewed historical or public source revision')
    subprocess.run(['git', '-C', str(repository), 'diff', '--exit-code', 'HEAD', '--'], check=True)
    rust_record = json.loads((PACKAGING/'client_dependency_materials/rust-standard-library/provenance.json').read_text())
    env = os.environ.copy()
    env['RUSTUP_TOOLCHAIN'] = toolchain
    env['BB_BUILD_SHA'] = revision
    env['CARGO_TARGET_DIR'] = str(repository/'target')
    rustc = subprocess.check_output(['rustc', '--version', '--verbose'], env=env, text=True)
    if rustc != rust_record['rustc_verbose']:
        raise ValueError('Installed compiler differs from reviewed Rust distribution')
    work.mkdir(parents=True)
    metadata, messages, receipt_path = (work/name for name in ('metadata.json', 'build.jsonl', 'build-receipt.json'))
    with metadata.open('wb') as stream:
        subprocess.run(['cargo', 'metadata', '--locked', '--format-version', '1',
                        '--filter-platform', 'x86_64-pc-windows-msvc'], cwd=repository,
                       env=env, stdout=stream, check=True)
    command = ['cargo', 'build', '--locked', '--release', '-p', 'bb-archipelago',
               '--message-format=json-render-diagnostics']
    with messages.open('wb') as stream, (work/'build.log').open('wb') as log:
        subprocess.run(command, cwd=repository, env=env, stdout=stream, stderr=log, check=True)
    events = [json.loads(line) for line in messages.read_text(encoding='utf-8').splitlines() if line.startswith('{')]
    artifacts = [e for e in events if e.get('reason') == 'compiler-artifact']
    executables = [e['executable'] for e in artifacts
                   if e.get('executable') and e.get('target', {}).get('name') == 'bb-ap-client']
    if len(executables) != 1:
        raise ValueError('Cargo did not identify exactly one client executable')
    binary = Path(executables[0])
    version = subprocess.check_output([str(binary), '--version'], text=True).strip()
    if revision[:12] not in version:
        raise ValueError('Client version is missing the source revision stamp')
    receipt = {'format': 'bb-client-build-receipt-v1', 'client_revision': revision,
               'binary': str(binary), 'sha256': digest(binary), 'version': version,
               'compiled_package_ids': sorted({a['package_id'] for a in artifacts}),
               'rustc_verbose': rustc, 'toolchain': toolchain, 'command': command}
    receipt_path.write_bytes((json.dumps(receipt, indent=2)+'\n').encode())
    # The workspace source preparer invokes Cargo as well. Keep the same compiler.
    previous = os.environ.get('RUSTUP_TOOLCHAIN')
    os.environ['RUSTUP_TOOLCHAIN'] = toolchain
    try:
        result = collect(repository, metadata, messages, receipt_path, output)
    finally:
        if previous is None:
            os.environ.pop('RUSTUP_TOOLCHAIN', None)
        else:
            os.environ['RUSTUP_TOOLCHAIN'] = previous
    print(json.dumps({'binary': str(binary), 'materials': str(output), 'files': len(result['files'])}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repository', required=True, type=Path)
    parser.add_argument('--work', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--toolchain', default='nightly-2026-09-30-x86_64-pc-windows-msvc')
    args = parser.parse_args()
    build(args.repository, args.work, args.output, args.toolchain)
