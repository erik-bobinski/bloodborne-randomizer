"""Archive a hash-checked Linux candidate, preserving executable permissions."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import tarfile

from distribution_audit import require_clean
from smoke_standalone_package import check_manifest


def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()


def finalize(package, output):
    version=json.loads((package/'package-manifest.json').read_text())['product_version']
    manifest=check_manifest(package,version)
    if manifest.get('platform')!='linux-x64':raise ValueError('Not a Linux candidate')
    require_clean(package)
    receipt=json.loads((package/'tools/LINUX-BUILD-RECEIPT.json').read_text())
    source=package/'tools/source-native'
    actual={p.relative_to(source).as_posix():digest(p) for p in source.rglob('*') if p.is_file()}
    if actual!=receipt['source_files']:raise ValueError('Native source receipt mismatch')
    for name,expected in receipt['binaries'].items():
        if digest(package/'tools'/name)!=expected:raise ValueError('Native binary receipt mismatch')
    if output.exists():raise ValueError('Archive destination already exists')
    output.parent.mkdir(parents=True,exist_ok=True)
    with tarfile.open(output,'w:gz',compresslevel=6) as archive:
        archive.add(package,arcname=package.name)
    expected={p.relative_to(package).as_posix():digest(p) for p in package.rglob('*') if p.is_file()}
    seen={}
    with tarfile.open(output,'r:gz') as archive:
        for member in archive:
            name=PurePosixPath(member.name)
            if name.is_absolute() or '..' in name.parts or name.parts[0]!=package.name:
                raise ValueError('Unsafe archive path')
            if member.isdir():continue
            if not member.isfile():raise ValueError('Unexpected link or special archive entry')
            relative=str(PurePosixPath(*name.parts[1:]))
            if relative in seen:raise ValueError('Duplicate archive member')
            stream=archive.extractfile(member); h=hashlib.sha256()
            for chunk in iter(lambda:stream.read(1024*1024),b''):h.update(chunk)
            seen[relative]=h.hexdigest()
            if relative in ('BloodborneRandomizer','BloodborneRandomizerGUI','tools/BBStandaloneItemWriter','tools/BBStandaloneEnemyWriter') and not member.mode & 0o111:
                raise ValueError('Executable permission lost')
    if seen!=expected:raise ValueError('Archive member hashes differ from verified package')
    sha=digest(output)
    output.with_name(output.name+'.sha256').write_text(sha+'  '+output.name+'\n')
    return {'archive':output.name,'sha256':sha,'bytes':output.stat().st_size,'files':len(seen),
            'all_archive_members_verified':True,'executable_modes_verified':True}


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('package',type=Path);p.add_argument('output',type=Path)
    args=p.parse_args();print(json.dumps(finalize(args.package.resolve(),args.output.resolve()),indent=2))
