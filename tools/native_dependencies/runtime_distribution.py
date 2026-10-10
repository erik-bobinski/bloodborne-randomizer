"""Include the pinned runtime source archive in an unpublished source snapshot."""
import argparse
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import urllib.request

from collect_sources import digest
from runtime_source import prepare


def include(source, downloads):
    source, downloads = source.resolve(), downloads.resolve()
    spec = importlib.util.spec_from_file_location('native_source', source/'packaging/native_source.py')
    native = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(native)
    manifest = native.verify(source)
    if manifest['binaries'] or (source/'runtime-source').exists():
        raise ValueError('Runtime sources must be included before recording binaries')
    pin_path = Path(__file__).with_name('runtime-source-pin.json')
    pin = json.loads(pin_path.read_text(encoding='utf-8'))
    downloads.mkdir(parents=True, exist_ok=True)
    download = downloads/('runtime-'+pin['revision']+'.zip')
    if not download.exists():
        with tempfile.TemporaryDirectory(prefix='runtime-download-', dir=downloads) as tmp:
            candidate = Path(tmp)/'download.zip'
            url = 'https://codeload.github.com/dotnet/runtime/zip/'+pin['revision']
            with urllib.request.urlopen(urllib.request.Request(url, headers={
                    'User-Agent': 'BB-runtime-source-build'}), timeout=60) as response, candidate.open('wb') as output:
                shutil.copyfileobj(response, output)
            if digest(candidate) != pin['download_sha256']:
                raise ValueError('Runtime download differs from reviewed pin')
            candidate.rename(download)
    if download.is_symlink() or digest(download) != pin['download_sha256']:
        raise ValueError('Cached runtime download differs from reviewed pin')
    with tempfile.TemporaryDirectory(prefix='runtime-distribution-', dir=downloads) as tmp:
        stage = Path(tmp)
        archive = stage/'dotnet-runtime-9.0.20-source.zip'
        record = prepare(download, archive)
        shutil.copyfile(pin_path, stage/'runtime-source-pin.json')
        (stage/'README.txt').write_text(
            'Exact .NET runtime source identified by the shipped NuGet package.\n'
            'The archive preserves all upstream source, notices and build scripts.\n'
            'Run runtime/build.cmd from the extracted source; see upstream docs/workflow.\n'
            'Source identity verification does not establish a successful runtime rebuild.\n'
            'See tools/native_dependencies/runtime_source.py for the archive preparation recipe.\n', encoding='utf-8')
        (stage/'provenance.json').write_text(json.dumps(record, indent=2)+'\n', encoding='utf-8')
        shutil.copytree(stage, source/'runtime-source')
    recipes = source/'tools/native_dependencies'
    recipes.mkdir(parents=True, exist_ok=True)
    for name in ('runtime_source.py', 'runtime-source-pin.json', 'runtime_distribution.py', 'collect_sources.py'):
        shutil.copyfile(Path(__file__).with_name(name), recipes/name)
    manifest['source_files'] = {p.relative_to(source).as_posix(): digest(p)
                               for p in native.files(source) if p.name != 'source-manifest.json'}
    manifest['runtime_source'] = {'package': pin['package'], 'version': pin['version'],
                                'revision': pin['revision'], 'archive_sha256': record['sha256']}
    (source/'source-manifest.json').write_text(json.dumps(manifest, indent=2)+'\n', encoding='utf-8')
    native.verify(source)
    return record


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True, type=Path)
    parser.add_argument('--downloads', required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(include(args.source, args.downloads), indent=2))
