"""Acquire the exact reviewed source archives for the Qt 6.10.0 Windows SDK."""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path


def run(*args):
    subprocess.run(list(map(str, args)), check=True)


def prepare(output):
    output = Path(output).resolve()
    archives = output / 'archives'
    archives.mkdir(parents=True, exist_ok=True)
    lock = json.loads(Path(__file__).with_name('qt-source-lock.json').read_text())
    modules = [row['module'] for row in lock['archives']]
    run(sys.executable, '-m', 'aqt', 'install-src', 'windows', lock['version'],
        '-O', output / 'source', '--archives', *modules, '-k', '-d', archives)
    exact = next(row for row in lock['archives'] if row['module'] == 'qtdeclarative')
    repo = output / 'qtdeclarative-exact'
    if not (repo / '.git').exists():
        run('git', 'init', repo)
    run('git', '-C', repo, 'fetch', '--depth', '1', exact['repository'], exact['revision'])
    run('git', '-C', repo, 'archive', '--format=zip', '--prefix=qtdeclarative-7e0ab1d9/',
        '--output=' + str(archives / exact['name']), exact['revision'])
    for row in lock['archives']:
        path = archives / row['name']
        with path.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        if digest != row['sha256'] or path.stat().st_size != row['bytes']:
            raise ValueError(f"Qt archive needs a source review: {row['name']}")
    print(archives)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    prepare(parser.parse_args().output)
